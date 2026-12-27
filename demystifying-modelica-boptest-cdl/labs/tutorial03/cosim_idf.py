"""Patch the Lesson 01 house IDF for co-simulation windows and outputs."""
from __future__ import annotations

import re
from pathlib import Path

from heat_pump_idf import (
    cdl_modulating_actuator_targets,
    cdl_operating_setpoints,
    heat_pump_fields,
    heat_pump_unit_name,
)

import cosim_config
from cosim_config import EQUIPMENT_REPORTS, SUPPLY_FLOW_KG_S, SUPPLY_REPORTS


def kelvin(celsius: float) -> float:
    return celsius + 273.15


def heat_pump_actuator_targets(heating_on: bool, cooling_on: bool) -> tuple[float, float, float]:
    """Map CDL Booleans to zone setpoints (C) and heat-pump availability (0–1)."""
    return cdl_operating_setpoints(heating_on, cooling_on)


def heat_pump_modulating_targets(heat_frac: float, cool_frac: float) -> tuple[float, float, float]:
    return cdl_modulating_actuator_targets(heat_frac, cool_frac)


def heating_schedule_name(idf_text: str) -> str:
    text = re.sub(r"!.*", "", idf_text)
    for raw in text.split(";"):
        fields = [part.strip() for part in raw.strip().split(",")]
        if fields and fields[0].upper() == "THERMOSTATSETPOINT:DUALSETPOINT":
            if len(fields) < 3 or not fields[2]:
                raise RuntimeError("ThermostatSetpoint:DualSetpoint has no heating schedule")
            return fields[2]
    raise RuntimeError("The house IDF has no ThermostatSetpoint:DualSetpoint")


def cooling_schedule_name(idf_text: str) -> str:
    text = re.sub(r"!.*", "", idf_text)
    for raw in text.split(";"):
        fields = [part.strip() for part in raw.strip().split(",")]
        if fields and fields[0].upper() == "THERMOSTATSETPOINT:DUALSETPOINT":
            if len(fields) < 4 or not fields[3]:
                raise RuntimeError("ThermostatSetpoint:DualSetpoint has no cooling schedule")
            return fields[3]
    raise RuntimeError("The house IDF has no ThermostatSetpoint:DualSetpoint")


def _replace_object_number(text: str, kind: str, value: str) -> str:
    pattern = re.compile(rf"(^\s*{kind}\s*,\s*)([0-9]+)", re.IGNORECASE | re.MULTILINE)
    if not pattern.search(text):
        raise RuntimeError(f"The house IDF has no {kind} object")
    return pattern.sub(rf"\g<1>{value}", text, count=1)


def set_run_periods(text: str, periods: list[tuple[int, int, int, int]]) -> str:
    match = re.search(r"^\s*RunPeriod,[^;]*;", text, flags=re.IGNORECASE | re.MULTILINE)
    if not match:
        raise RuntimeError("Could not find the RunPeriod in the house IDF")
    blocks = []
    for i, (sm, sd, em, ed) in enumerate(periods):
        name = "Winter" if i == 0 else f"Summer{i}" if sm >= 6 else f"Period{i}"
        blocks.append(
            "\nRunPeriod,\n"
            f"  {name},\n"
            f"  {sm},\n"
            f"  {sd},\n"
            "  ,\n"
            f"  {em},\n"
            f"  {ed},\n"
            "  ,\n"
            "  Tuesday,\n"
            "  Yes,\n"
            "  Yes,\n"
            "  No,\n"
            "  Yes,\n"
            "  Yes;"
        )
    return text[: match.start()] + "\n".join(blocks) + text[match.end() :]


def set_run_period(text: str, end_month: int, end_day: int) -> str:
    return set_run_periods(text, [(1, 1, end_month, end_day)])


def _set_schedule_constant_value(text: str, name: str, value: float) -> str:
    pattern = re.compile(
        rf"(Schedule:Constant\s*,\s*{re.escape(name)}\s*,\s*[^,]+,\s*)([^,;]+)",
        re.IGNORECASE,
    )
    if not pattern.search(text):
        raise RuntimeError(f"No Schedule:Constant named {name!r}")
    return pattern.sub(rf"\g<1>{value:g}", text, count=1)


def prepare_idf(
    source: Path,
    dest: Path,
    *,
    periods: list[tuple[int, int, int, int]],
    steps_per_hour: int,
    heat_setpoint_c: float | None = None,
    cool_setpoint_c: float | None = None,
) -> dict[str, str]:
    heat_c = cosim_config.TSET_HEAT_C if heat_setpoint_c is None else float(heat_setpoint_c)
    cool_c = cosim_config.TSET_COOL_C if cool_setpoint_c is None else float(cool_setpoint_c)
    if cool_c - heat_c < 1.0:
        raise ValueError(f"cooling setpoint {cool_c} C must be at least 1 K above heating {heat_c} C")
    text = source.read_text(encoding="utf-8", errors="replace")
    heat_sp = heating_schedule_name(text)
    cool_sp = cooling_schedule_name(text)
    unit = heat_pump_unit_name(text)
    supply_node = heat_pump_fields(text)[4]
    text = set_run_periods(text, periods)
    text = _replace_object_number(text, "Timestep", str(steps_per_hour))
    text = _set_schedule_constant_value(text, heat_sp, heat_c)
    text = _set_schedule_constant_value(text, cool_sp, cool_c)
    outputs = [
        "Zone Mean Air Temperature",
        "Surface Inside Face Temperature",
        "Zone Air System Sensible Heating Rate",
        "Zone Air System Sensible Cooling Rate",
        "Zone Air System Sensible Heating Energy",
        "Zone Air System Sensible Cooling Energy",
        "Site Outdoor Air Drybulb Temperature",
    ]
    extra = [f"Output:Variable,*,{name},Timestep;" for name in outputs if name not in text]
    for variable, _ in SUPPLY_REPORTS.values():
        extra.append(f"Output:Variable,{supply_node},{variable},Timestep;")
    for variable, key, _ in EQUIPMENT_REPORTS.values():
        extra.append(f"Output:Variable,{key},{variable},Timestep;")
    if "Output:SQLite" not in text:
        extra.append("Output:SQLite,SimpleAndTabular;")
    if extra:
        text = text.rstrip() + "\n\n! Lesson 3 co-simulation outputs\n" + "\n".join(extra) + "\n"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8", newline="\n")
    return {
        "heating_setpoint": heat_sp,
        "cooling_setpoint": cool_sp,
        "heat_pump_unit": unit,
        "ideal_loads_unit": unit,
        "supply_node": supply_node,
        "heat_setpoint_c": f"{heat_c:g}",
        "cool_setpoint_c": f"{cool_c:g}",
        "design_flow_kg_s": f"{SUPPLY_FLOW_KG_S:.6g}",
    }