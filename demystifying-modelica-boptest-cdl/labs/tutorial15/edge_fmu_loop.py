"""Edge CDL via FMI 2.0 co-simulation (thermal state carried inside the FMU)."""
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from cdl_edge import EdgeMemory, step
from export_edge_fmu import export_edge_fmu

DT = 600.0
Q_HEAT_ON_W = 500.0
Q_COOL_ON_W = -500.0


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


def assert_commands_reachable(*, zone_start_k: float, heat_sp_k: float, cool_sp_k: float) -> None:
    """Second communication step must change QHvac (proves inputs are not stuck)."""
    _ = heat_sp_k, cool_sp_k
    fmu_path = export_edge_fmu()
    slave, refs, unzip = _open_slave(fmu_path, stop_s=2 * DT, zone_start_k=zone_start_k)
    try:
        slave.setInteger([refs.hvac_mode], [1])
        slave.doStep(currentCommunicationPoint=0.0, communicationStepSize=DT)
        q_heat = float(slave.getReal([refs.q_hvac])[0])
        slave.setInteger([refs.hvac_mode], [2])
        slave.doStep(currentCommunicationPoint=DT, communicationStepSize=DT)
        q_cool = float(slave.getReal([refs.q_hvac])[0])
    finally:
        try:
            slave.terminate()
        finally:
            slave.freeInstance()
            shutil.rmtree(unzip, ignore_errors=True)
    if q_heat <= Q_HEAT_ON_W or q_cool >= Q_COOL_ON_W:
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
            uh, uc = step(mem, heat_sp_k=heat_sp_k, cool_sp_k=cool_sp_k, zone_k=zone_k)
            issued.append(
                {
                    "time_s": t,
                    "zone_read_C": zone_k - 273.15,
                    "uHeat_issued": bool(uh),
                    "uCool_issued": bool(uc),
                }
            )
            slave.setInteger([refs.hvac_mode], [_hvac_mode(uh, uc)])
            slave.doStep(currentCommunicationPoint=t, communicationStepSize=DT)
            t += DT
            zone_k = float(slave.getReal([refs.t_room])[0])
            q_w = float(slave.getReal([refs.q_hvac])[0])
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
        "cdl_steps": n_steps,
        "edge_heat_steps_on": heat_on,
        "edge_cool_steps_on": cool_on,
        "edge_heat_fraction_on": heat_on / n_steps if n_steps else 0.0,
    }
    return edge_frame, meta