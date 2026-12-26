"""Apply the shared CDL thermostat inside the twin server (cdl_python controller)."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Mapping

LAB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAB / "controller"))
from controller_service import commands, thermostat  # noqa: E402


def step_inputs(memory: dict, heat_c: float, cool_c: float, zone_c: float, fan: str) -> tuple[dict[str, Any], dict]:
    call = thermostat(memory, heat_c, cool_c, zone_c)
    out = commands(call, heat_c, cool_c, fan)
    return {
        "heating_setpoint_c": out["heating_setpoint_c"],
        "cooling_setpoint_c": out["cooling_setpoint_c"],
        "unit_enable": out["unit_enable"],
        "fan_override": out["fan_override"],
    }, call


def apply(memory: dict, run: Mapping[str, Any], zone_c: float | None, client: Mapping[str, Any]) -> tuple[dict[str, Any], dict]:
    if client:
        return dict(client), memory
    if zone_c is None or run.get("controller_id") != "cdl_python":
        return {}, memory
    heat = float(run.get("inputs", {}).get("heating_setpoint_c", 21))
    cool = float(run.get("inputs", {}).get("cooling_setpoint_c", 24))
    fan = run.get("fan_mode") or "auto"
    inputs, call = step_inputs(memory, heat, cool, zone_c, fan)
    memory = {**memory, **call}
    return inputs, memory