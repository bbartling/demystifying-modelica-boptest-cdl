"""Edge CDL via FMI 2.0 co-simulation (thermal state carried inside the FMU)."""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from cdl_edge import CONTROL_DT_S, EdgeMemory, fractions_to_calls, step
from export_edge_fmu import export_edge_fmu

Q_HEAT_CAP_W = 5500.0
Q_COOL_CAP_W = 5000.0
Q_FRAC_TOL = 0.12
FMU_SUBSTEP_S = float(os.environ.get("LESSON15_FMU_SUBSTEP_S", "60"))
DT = CONTROL_DT_S


@dataclass(frozen=True)
class EdgeFmuRefs:
    u_heat_frac: int
    u_cool_frac: int
    t_room: int
    q_hvac: int
    t_air_start: int | None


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
        u_heat_frac=pick(("uHeatFrac",), "input", "Real"),
        u_cool_frac=pick(("uCoolFrac",), "input", "Real"),
        t_room=pick(("TRoomSensor",), "output", "Real"),
        q_hvac=pick(("QHvac",), "output", "Real"),
        t_air_start=t_start,
    )


def applied_fracs_from_qhvac(q_w: float) -> tuple[float, float]:
    if q_w > 100.0:
        return min(1.0, q_w / Q_HEAT_CAP_W), 0.0
    if q_w < -100.0:
        return 0.0, min(1.0, -q_w / Q_COOL_CAP_W)
    return 0.0, 0.0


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


def _fmu_substeps() -> int:
    if FMU_SUBSTEP_S <= 0 or FMU_SUBSTEP_S >= DT:
        return 1
    n = int(round(DT / FMU_SUBSTEP_S))
    if n < 1:
        return 1
    if abs(n * FMU_SUBSTEP_S - DT) > 1.0:
        raise RuntimeError(f"LESSON15_FMU_SUBSTEP_S={FMU_SUBSTEP_S} must divide CDL interval {DT}")
    return n


def _do_step_hold_inputs(
    slave,
    refs: EdgeFmuRefs,
    *,
    t: float,
    heat_frac: float,
    cool_frac: float,
) -> tuple[float, float, float]:
    slave.setReal([refs.u_heat_frac, refs.u_cool_frac], [heat_frac, cool_frac])
    sub = _fmu_substeps()
    h = DT / sub
    pt = t
    zone_k = float(slave.getReal([refs.t_room])[0])
    q_w = 0.0
    for _ in range(sub):
        slave.doStep(currentCommunicationPoint=pt, communicationStepSize=h)
        pt += h
        zone_k = float(slave.getReal([refs.t_room])[0])
        q_w = float(slave.getReal([refs.q_hvac])[0])
        if not (-50.0 < zone_k - 273.15 < 60.0):
            raise RuntimeError(f"FMU zone temperature diverged: {zone_k - 273.15:.2f} C at t={pt:.0f} s")
    return pt, zone_k, q_w


def assert_commands_reachable(*, zone_start_k: float, heat_sp_k: float, cool_sp_k: float) -> None:
    """Second communication step must change QHvac sign (proves fractions are not stuck)."""
    _ = heat_sp_k, cool_sp_k
    fmu_path = export_edge_fmu()
    slave, refs, unzip = _open_slave(fmu_path, stop_s=2 * DT, zone_start_k=zone_start_k)
    try:
        _, _, q_heat = _do_step_hold_inputs(slave, refs, t=0.0, heat_frac=1.0, cool_frac=0.0)
        _, _, q_cool = _do_step_hold_inputs(slave, refs, t=DT, heat_frac=0.0, cool_frac=1.0)
    finally:
        try:
            slave.terminate()
        finally:
            slave.freeInstance()
            shutil.rmtree(unzip, ignore_errors=True)
    if q_heat <= 100.0 or q_cool >= -100.0:
        raise RuntimeError(
            f"CDL FMU command regression failed: QHvac heat={q_heat:.0f} W cool={q_cool:.0f} W"
        )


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
            heat_frac, cool_frac = step(
                mem, heat_sp_k=heat_sp_k, cool_sp_k=cool_sp_k, zone_k=zone_k, dt_s=DT
            )
            u_heat, u_cool = fractions_to_calls(heat_frac, cool_frac)
            issued.append(
                {
                    "time_s": t,
                    "zone_read_C": zone_k - 273.15,
                    "heat_frac_issued": heat_frac,
                    "cool_frac_issued": cool_frac,
                    "uHeat_issued": u_heat,
                    "uCool_issued": u_cool,
                }
            )
            t_end, zone_k, q_w = _do_step_hold_inputs(
                slave, refs, t=t, heat_frac=heat_frac, cool_frac=cool_frac
            )
            t = t_end
            ah, ac = applied_fracs_from_qhvac(q_w)
            applied.append(
                {
                    "time_s": t,
                    "QHvac_W": q_w,
                    "heat_frac_applied": ah,
                    "cool_frac_applied": ac,
                    "uHeat_applied": ah > Q_FRAC_TOL,
                    "uCool_applied": ac > Q_FRAC_TOL,
                }
            )
            hourly.append({"time_s": t, "TRoom_C": zone_k - 273.15})
    finally:
        try:
            slave.terminate()
        finally:
            slave.freeInstance()
            shutil.rmtree(unzip, ignore_errors=True)

    edge_frame = pd.DataFrame(hourly)
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "cdl_edge_commands.json").write_text(
        json.dumps({"issued": issued, "applied": applied}, indent=2) + "\n",
        encoding="utf-8",
    )
    pd.DataFrame(issued).to_csv(results_dir / "cdl_edge_commands.csv", index=False)
    heat_on = sum(1 for row in issued if row["uHeat_issued"])
    cool_on = sum(1 for row in issued if row["uCool_issued"])
    meta = {
        "edge_mode": "fmu_cosimulation",
        "modelica_edge_model": "LittleHouse.Stage06_EdgeFMU",
        "modelica_edge_fmu": fmu_path.name,
        "fmu_substep_s": FMU_SUBSTEP_S if _fmu_substeps() > 1 else DT,
        "fmu_integrator": "cvode",
        "cdl_steps": n_steps,
        "edge_heat_steps_on": heat_on,
        "edge_cool_steps_on": cool_on,
        "edge_heat_fraction_on": heat_on / n_steps if n_steps else 0.0,
        "edge_cool_fraction_on": cool_on / n_steps if n_steps else 0.0,
    }
    return edge_frame, meta