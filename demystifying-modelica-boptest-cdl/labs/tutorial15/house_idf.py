"""EnergyPlus IDFs for Lesson 15 (Lesson 0 writer — no OpenStudio)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
RESULTS = ROOT / "results" / "idf"
HOUSE = json.loads((LABS / "house.json").read_text(encoding="utf-8"))


def _weather():
    sys.path.insert(0, str(LABS / "tutorial00"))
    from run_energyplus import energyplus_version, find_install, weather_location  # noqa: WPS433

    eplus, _ = find_install()
    lat, lon, tz, elev = weather_location(eplus)
    return eplus, energyplus_version(), lat, lon, tz, elev


def write_controlled_idf(*, ach: float, lights_w_m2: float, out: Path | None = None) -> Path:
    from ep_house import openstudio_available  # noqa: WPS433

    RESULTS.mkdir(parents=True, exist_ok=True)
    target = out or (RESULTS / f"house_ach{ach}_lights{lights_w_m2}.idf")
    if openstudio_available():
        import shutil
        import re
        from ep_house import house_idf as os_house  # noqa: WPS433

        base = os_house()
        text = base.read_text(encoding="utf-8")
        text = re.sub(
            r"(ZoneInfiltration:DesignFlowRate,\s*\n\s*\S+,.*?AirChanges/Hour,\s*\n(?:\s*\S+,?\s*\n){5}\s*)([0-9.]+)",
            rf"\g<1>{ach}",
            text,
            count=1,
            flags=re.MULTILINE | re.DOTALL,
        )
        text = re.sub(
            r"(Lights,\s*\n\s*\S+,.*?Watts per Zone Floor Area,\s*\n\s*)([0-9.]+)",
            rf"\g<1>{lights_w_m2}",
            text,
            count=1,
            flags=re.MULTILINE | re.DOTALL,
        )
        target.write_text(text, encoding="utf-8", newline="\n")
        return target

    sys.path.insert(0, str(LABS / "tutorial00"))
    from make_idf import write_idf  # noqa: WPS433

    _, version, lat, lon, tz, elev = _weather()
    write_idf(target, ach, lights_w_m2, version, lat, lon, tz, elev)
    return target


def write_freefloat_idf(*, days: int = 3, ach: float | None = None) -> Path:
    """January free float: infiltration only, no HVAC or internal gains."""
    from ep_house import openstudio_available  # noqa: WPS433

    if openstudio_available():
        from ep_house import freefloat_idf  # noqa: WPS433

        return freefloat_idf(days=days)
    RESULTS.mkdir(parents=True, exist_ok=True)
    target = RESULTS / f"freefloat_{days}d.idf"
    length = float(HOUSE["length_m"])
    width = float(HOUSE["width_m"])
    height = float(HOUSE["height_m"])
    ach_val = float(HOUSE["infiltration_ach"]) if ach is None else ach
    wall_rsi = float(HOUSE["wall_rsi"])
    roof_rsi = float(HOUSE["ceiling_rsi"])
    floor = HOUSE["floor_concrete"]
    _, version, lat, lon, tz, elev = _weather()
    text = f"""Version,{version};

SimulationControl,
  No, No, No, No, Yes;

Building,
  LittleHouseFreeFloat,
  0, Suburbs, 0.04, 0.4, FullExterior, 25, 6;

Timestep,4;

Site:Location,
  WeatherFileLocation,
  {lat}, {lon}, {tz}, {elev};

RunPeriod,
  JanFreeFloat, 1, 1, , 1, {days}, , Monday, Yes, Yes, No, Yes, Yes;

GlobalGeometryRules,
  UpperLeftCorner, CounterClockWise, World;

Schedule:Constant, AlwaysOn, Fraction, 1.0;

Material:NoMass, WallInsulation, Rough, {wall_rsi}, 0.9, 0.7, 0.7;
Material:NoMass, RoofInsulation, Rough, {roof_rsi}, 0.9, 0.7, 0.7;
Material, ConcreteFloor, MediumRough,
  {floor['thickness_m']}, {floor['conductivity_w_mk']}, {floor['density_kg_m3']}, {floor['specific_heat_j_kgk']},
  {floor['thermal_absorptance']}, {floor['solar_absorptance']}, {floor['visible_absorptance']};

Construction, Wall, WallInsulation;
Construction, Roof, RoofInsulation;
Construction, Floor, ConcreteFloor;

Zone, ZONE ONE, 0, 0, 0, 0, 1, 1, autocalculate, autocalculate;

BuildingSurface:Detailed, SouthWall, Wall, Wall, ZONE ONE, , Outdoors, , SunExposed, WindExposed, 0.5, 4,
  0,0,{height}, 0,0,0, {length},0,0, {length},0,{height};
BuildingSurface:Detailed, EastWall, Wall, Wall, ZONE ONE, , Outdoors, , SunExposed, WindExposed, 0.5, 4,
  {length},0,{height}, {length},0,0, {length},{width},0, {length},{width},{height};
BuildingSurface:Detailed, NorthWall, Wall, Wall, ZONE ONE, , Outdoors, , SunExposed, WindExposed, 0.5, 4,
  {length},{width},{height}, {length},{width},0, 0,{width},0, 0,{width},{height};
BuildingSurface:Detailed, WestWall, Wall, Wall, ZONE ONE, , Outdoors, , SunExposed, WindExposed, 0.5, 4,
  0,{width},{height}, 0,{width},0, 0,0,0, 0,0,{height};
BuildingSurface:Detailed, Floor, Floor, Floor, ZONE ONE, , Adiabatic, , NoSun, NoWind, 1, 4,
  {length},0,0, 0,0,0, 0,{width},0, {length},{width},0;
BuildingSurface:Detailed, Roof, Roof, Roof, ZONE ONE, , Outdoors, , SunExposed, WindExposed, 0, 4,
  0,{width},{height}, 0,0,{height}, {length},0,{height}, {length},{width},{height};

ZoneInfiltration:DesignFlowRate,
  Infiltration, ZONE ONE, AlwaysOn, AirChanges/Hour, , , , {ach_val}, 1, 0, 0, 0;

Output:Variable,*,Zone Mean Air Temperature,Hourly;
"""
    target.write_text(text, encoding="utf-8", newline="\n")
    return target