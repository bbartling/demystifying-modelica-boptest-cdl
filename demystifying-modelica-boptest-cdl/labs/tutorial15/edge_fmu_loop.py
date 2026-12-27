"""Edge CDL via FMI 2.0 co-simulation (Euler integrator, fine physics substeps)."""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from cdl_edge import CONTROL_DT_S, EdgeMemory, step
from export_edge_fmu import export_edge_fmu

DT = CONTROL_DT_S
Q_HEAT_ON_W = 500.0
Q_COOL_ON_W = -500.0
PHYSICS_STEP_S = float(os.environ.get("LESSON15_FMU_PHYSICS_STEP_S", "10"))


@dataclass(frozen=True)
class EdgeFmuRefs:
    hvac_mode: int
    t_room: int
    q_hvac: int
    t_air_start: int | None


def _hvac_mode(uh: bool, uc: bool) -> int:
    if uh and not uc:
        return 1
    if uc and not uh:
        return 2
    return 0


def _resolve_refs(variables) -> EdgeFmuRefs:
    def field(var, key):
        return var[key] if isinstance(var, dict) else getattr(var, key)

    def pick(suffixes: tuple[str, ...], causality: str, type_name: str) -> int:
        hits = []
        for var in variables:
            name = str(field(var, "name"))
            leaf = name.split(".")[-1]
            if leaf not in suffixes:
                continue
            if str(field(var, "causality")) != causality or str(field(var, "type")) != type_name:
                continue
            hits.append(var)
        if len(hits) != 1:
            raise RuntimeError(f"Expected one {causality} {type_name} {suffixes}, found {len(hits)}")
        return int(field(hits[0], "valueReference"))

    t_start = None
    for var in variables:
        if str(field(var, "causality")) != "parameter":
            continue
        if str(field(var, "name")).endswith("TAir_start"):
            t_start = int(field(var, "valueReference"))
            break
    return EdgeFmuRefs(
        hvac_mode=pick(("hvacMode",), "input", "Integer"),
        t_room=pick(("TRoomSensor",), "output", "Real"),
        q_hvac=pick(("QHvac",), "output", "Real"),
        t_air_start=t_start,
    )


def commands_from_qhvac(q_w: float) -> tuple[bool, bool]:
    if q_w > Q_HEAT_ON_W:
        return True, False
    if q_w < Q_COOL_ON_W:
        return False, True
    return False, False


def _physics_substeps() -> int:
    if PHYSICS_STEP_S <= 0 or PHYSICS_STEP_S >= DT:
        return 1
    n = int(round(DT / PHYSICS_STEP_S))
    if n < 1 or abs(n * PHYSICS_STEP_S - DT) > 0.01:
        raise RuntimeError(f"LESSON15_FMU_PHYSICS_STEP_S={PHYSICS_STEP_S} must divide CDL interval {DT}")
    return n


def _release_slave(slave, unzip: str) -> None:
    slave.terminate()
    slave.freeInstance()
    shutil.rmtree(unzip, ignore_errors=True)


def _open_slave(fmu_path: Path, *, stop_s: float, zone_start_k: float):
    from fmpy import extract, read_model_description
    from fmpy.fmi2 import FMU2Slave

    description = read_model_description(str(fmu_path))
    if description.fmiVersion != "2.0" or description.coSimulation is None:
        raise RuntimeError(f"{fmu_path} is not an FMI 2.0 co-simulation FMU")
    refs = _resolve_refs(description.modelVariables)
    unzip = extract(str(fmu_path))
    slave = FMU2Slave(
        guid=description.guid,
        unzipDirectory=unzip,
        modelIdentifier=description.coSimulation.modelIdentifier,
        instanceName="Stage06_EdgeFMU",
    )
    slave.instantiate()
    slave.setupExperiment(startTime=0.0, stopTime=stop_s)
    slave.enterInitializationMode()
    if refs.t_air_start is not None:
        slave.setReal([refs.t_air_start], [zone_start_k])
    slave.exitInitializationMode()
    return slave, refs, unzip


def _do_physics_step(
    slave,
    refs: EdgeFmuRefs,
    *,
    t: float,
    mode: int,
) -> tuple[float, float, float]:
    slave.setInteger([refs.hvac_mode], [mode])
    h = DT / _physics_substeps()
    pt = t
    zone_k = float(slave.getReal([refs.t_room])[0])
    q_w = 0.0
    for _ in range(_physics_substeps()):
        slave.doStep(currentCommunicationPoint=pt, communicationStepSize=h)
        pt += h
        zone_k = float(slave.getReal([refs.t_room])[0])
        q_w = float(slave.getReal([refs.q_hvac])[0])
        temp_c = zone_k - 273.15
        if not (-40.0 < temp_c < 55.0):
            raise RuntimeError(f"FMU zone temperature diverged: {temp_c:.2f} C at t={pt:.0f} s")
    return pt, zone_k, q_w


def assert_commands_reachable(*, zone_start_k: float, heat_sp_k: float, cool_sp_k: float) -> None:
    _ = heat_sp_k, cool_sp_k
    fmu_path = export_edge_fmu()
    slave, refs, unzip = _open_slave(fmu_path, stop_s=2 * DT, zone_start_k=zone_start_k)
    try:
        _, _, q_heat = _do_physics_step(slave, refs, t=0.0, mode=1)
        _, _, q_cool = _do_physics_step(slave, refs, t=DT, mode=2)
    finally:
        _release_slave(slave, unzip)
    if q_heat <= Q_HEAT_ON_W or q_cool >= Q_COOL_ON_W:
        raise RuntimeError(
            f"CDL FMU command regression failed: QHvac heat={q_heat:.0f} W cool={q_cool:.0f} W"
        )


def assert_fmu_teardown_clean(*, zone_start_k: float) -> None:
    """Instantiate and tear down without stepping (Windows CVODE heap regression guard)."""
    fmu_path = export_edge_fmu()
    slave, refs, unzip = _open_slave(fmu_path, stop_s=DT, zone_start_k=zone_start_k)
    _release_slave(slave, unzip)


def causal_edge_closed_loop(
    *,
    hours: float,
    zone_start_k: float,
    heat_sp_k: float,
    cool_sp_k: float,
    results_dir: Path,
) -> tuple[pd.DataFrame, dict]:
    n_steps = max(1, int(hours * 3600.0 / DT))
    stop_s = n_steps * DT
    fmu_path = export_edge_fmu()
    slave, refs, unzip = _open_slave(fmu_path, stop_s=stop_s, zone_start_k=zone_start_k)
    mem = EdgeMemory()
    issued: list[dict] = []
    applied: list[dict] = []
    hourly: list[dict] = []
    zone_k = zone_start_k
    t = 0.0
    try:
        for _ in range(n_steps):
            uh, uc = step(mem, heat_sp_k=heat_sp_k, cool_sp_k=cool_sp_k, zone_k=zone_k)
            issued.append(
                {
                    "time_s": t,
                    "zone_read_C": zone_k - 273.15,
                    "uHeat_issued": bool(uh),
                    "uCool_issued": bool(uc),
                }
            )
            t, zone_k, q_w = _do_physics_step(slave, refs, t=t, mode=_hvac_mode(uh, uc))
            ah, ac = commands_from_qhvac(q_w)
            applied.append(
                {
                    "time_s": t,
                    "QHvac_W": q_w,
                    "uHeat_applied": ah,
                    "uCool_applied": ac,
                }
            )
            hourly.append({"time_s": t, "TRoom_C": zone_k - 273.15})
    finally:
        _release_slave(slave, unzip)

    edge_frame = pd.DataFrame(hourly)
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "cdl_edge_commands.json").write_text(
        json.dumps({"issued": issued, "applied": applied}, indent=2) + "\n",
        encoding="utf-8",
    )
    heat_on = sum(1 for row in issued if row["uHeat_issued"])
    cool_on = sum(1 for row in issued if row["uCool_issued"])
    meta = {
        "edge_mode": "fmu_cosimulation",
        "modelica_edge_model": "LittleHouse.Stage06_EdgeFMU",
        "modelica_edge_fmu": fmu_path.name,
        "cdl_dt_s": DT,
        "fmu_physics_step_s": PHYSICS_STEP_S,
        "fmu_integrator": "euler",
        "cdl_steps": n_steps,
        "edge_heat_steps_on": heat_on,
        "edge_cool_steps_on": cool_on,
    }
    return edge_frame, meta