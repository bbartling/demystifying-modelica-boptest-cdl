"""Single-zone canonical house IDF from labs/house.json (Lesson 15).

EnergyPlus and Modelica both use this geometry: one conditioned zone (ZONE ONE),
south glazing, north door, slab floor, idealized multilayer walls/roof, PTHP HVAC
for controlled runs. No OpenStudio and no attic — the footprint matches
LittleHouse.Stage06_Plant MixedAir parameters.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

LABS = Path(__file__).resolve().parent.parent
ROOT = Path(__file__).resolve().parent
HOUSE = json.loads((LABS / "house.json").read_text(encoding="utf-8"))
sys.path.insert(0, str(LABS))
from heat_pump_idf import heat_pump_objects  # noqa: E402

TRUTH_ACH = float(HOUSE["infiltration_ach"])
TRUTH_LIGHTS_W_M2 = float(HOUSE["lights_w_m2"])
BASELINE_ACH = 1.20
BASELINE_LIGHTS_W_M2 = 14.0

ZONE = "ZONE ONE"
FREEFLOAT_INIT_C = float(HOUSE.get("freefloat_initial_zone_c", 20.0))


def _weather_fields() -> tuple[str, float, float, float, float]:
    sys.path.insert(0, str(LABS / "tutorial00"))
    try:
        from run_energyplus import energyplus_version, find_install, weather_location  # noqa: WPS433

        eplus, _ = find_install()
        lat, lon, tz, elev = weather_location(eplus)
        return energyplus_version(), lat, lon, tz, elev
    except (FileNotFoundError, RuntimeError, ModuleNotFoundError):
        # Chicago O'Hare TMY3 header (for IDF review when EnergyPlus is not installed).
        return "26.1", 41.978, -87.905, -6.0, 205.0


def _ground_temperatures() -> str:
    temps = HOUSE.get("ground_building_surface_c", [18] * 12)
    vals = ", ".join(str(float(t)) for t in temps)
    return f"""
Site:GroundTemperature:BuildingSurface,
  {vals};
"""




def _envelope_objects() -> str:
    win = HOUSE["window"]
    door = HOUSE["door"]
    floor = HOUSE["floor_concrete"]
    wall_r = float(HOUSE["wall_rsi"])
    roof_r = float(HOUSE["ceiling_rsi"]) + float(HOUSE["roof_deck_rsi"])
    door_r = float(HOUSE["door_rsi"])
    u_win = float(win["u_w_m2k"])
    shgc = float(win["shgc"])
    return f"""
Material:NoMass, WallInsulation, Rough, {wall_r}, 0.9, 0.7, 0.7;
Material:NoMass, RoofInsulation, Rough, {roof_r}, 0.9, 0.7, 0.7;
Material:NoMass, DoorInsulation, Rough, {door_r}, 0.9, 0.7, 0.7;
Material, ConcreteFloor, MediumRough,
  {floor['thickness_m']}, {floor['conductivity_w_mk']}, {floor['density_kg_m3']}, {floor['specific_heat_j_kgk']},
  {floor['thermal_absorptance']}, {floor['solar_absorptance']}, {floor['visible_absorptance']};

WindowMaterial:SimpleGlazingSystem,
  SouthGlazing, {u_win}, {shgc};

Construction, Wall, WallInsulation;
Construction, Roof, RoofInsulation;
Construction, Floor, ConcreteFloor;
Construction, Door, DoorInsulation;
Construction, SouthWindow, SouthGlazing;
"""


def _surfaces(length: float, width: float, height: float) -> str:
    win = HOUSE["window"]
    door = HOUSE["door"]
    ww = float(win["width_m"])
    wh = float(win["height_m"])
    sill = float(win["sill_m"])
    dw = float(door["width_m"])
    dh = float(door["height_m"])
    door_bottom = float(door["bottom_m"])
    wx0 = (length - ww) / 2.0
    wx1 = wx0 + ww
    dx0 = (length - dw) / 2.0
    dx1 = dx0 + dw

    def _fen(name: str, surf_type: str, constr: str, parent: str, verts: str) -> str:
        # EnergyPlus 26+: View Factor, Frame/Divider, Multiplier, then vertex count (IDD min-fields 18).
        return f"""FenestrationSurface:Detailed,
  {name},
  {surf_type},
  {constr},
  {parent},
  ,
  Autocalculate,
  ,
  1,
  4,
  {verts};

"""

    return f"""
Zone, {ZONE}, 0, 0, 0, 0, 1, 1, autocalculate, autocalculate;

BuildingSurface:Detailed, SouthWall, Wall, Wall, {ZONE}, , Outdoors, , SunExposed, WindExposed, 0.5, 4,
  0,0,{height}, 0,0,0, {length},0,0, {length},0,{height};

{_fen(
    "SouthWindow",
    "Window",
    "SouthWindow",
    "SouthWall",
    f"{wx0},0,{sill}, {wx1},0,{sill}, {wx1},0,{sill + wh}, {wx0},0,{sill + wh}",
)}

BuildingSurface:Detailed, EastWall, Wall, Wall, {ZONE}, , Outdoors, , SunExposed, WindExposed, 0.5, 4,
  {length},0,{height}, {length},0,0, {length},{width},0, {length},{width},{height};
BuildingSurface:Detailed, WestWall, Wall, Wall, {ZONE}, , Outdoors, , SunExposed, WindExposed, 0.5, 4,
  0,{width},{height}, 0,{width},0, 0,0,0, 0,0,{height};
BuildingSurface:Detailed, NorthWall, Wall, Wall, {ZONE}, , Outdoors, , SunExposed, WindExposed, 0.5, 4,
  {length},{width},{height}, {length},{width},0, 0,{width},0, 0,{width},{height};

{_fen(
    "NorthDoor",
    "Door",
    "Door",
    "NorthWall",
    f"{dx1},{width},{door_bottom}, {dx0},{width},{door_bottom}, "
    f"{dx0},{width},{door_bottom + dh}, {dx1},{width},{door_bottom + dh}",
)}

BuildingSurface:Detailed, Floor, Floor, Floor, {ZONE}, , Ground, , NoSun, NoWind, 1, 4,
  {length},0,0, 0,0,0, 0,{width},0, {length},{width},0;
BuildingSurface:Detailed, Roof, Roof, Roof, {ZONE}, , Outdoors, , SunExposed, WindExposed, 0, 4,
  0,{width},{height}, 0,0,{height}, {length},0,{height}, {length},{width},{height};
"""


def _header(*, version: str, lat: float, lon: float, tz: float, elev: float, run_period: str) -> str:
    return f"""Version,{version};

SimulationControl,
  No, No, No, No, Yes;

Building,
  LittleHouseCanonical,
  0, Suburbs, 0.04, 0.4, FullExterior, 25, 6;

Timestep,4;

Site:Location,
  WeatherFileLocation,
  {lat}, {lon}, {tz}, {elev};

RunPeriod,
  {run_period};

{_ground_temperatures().strip()}

GlobalGeometryRules,
  UpperLeftCorner, CounterClockWise, World;

ScheduleTypeLimits, Fraction, 0, 1, Continuous;
ScheduleTypeLimits, Temperature, -60, 200, Continuous, Temperature;
ScheduleTypeLimits, ControlType, 0, 4, Discrete, Control;

Schedule:Constant, AlwaysOn, Fraction, 1.0;
"""


def _outputs() -> str:
    return """
Output:Meter,Electricity:Facility,Hourly;
Output:Meter,Cooling:Electricity,Hourly;
Output:Meter,Heating:Electricity,Hourly;
Output:Meter,Fans:Electricity,Hourly;
Output:Variable,*,Zone Mean Air Temperature,Hourly;
"""


def write_annual_idf(
    *,
    ach: float,
    lights_w_m2: float,
    path: Path,
    heat_setpoint_c: float | None = None,
    cool_setpoint_c: float | None = None,
) -> Path:
    """Annual controlled IDF with PTHP, lights, and equipment."""
    version, lat, lon, tz, elev = _weather_fields()
    length = float(HOUSE["length_m"])
    width = float(HOUSE["width_m"])
    height = float(HOUSE["height_m"])
    equip = float(HOUSE["equipment_w_m2"])
    heat_sp = float(HOUSE["heating_setpoint_c"]) if heat_setpoint_c is None else heat_setpoint_c
    cool_sp = float(HOUSE["cooling_setpoint_c"]) if cool_setpoint_c is None else cool_setpoint_c
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    hvac = heat_pump_objects(zone_name=ZONE)
    text = (
        _header(
            version=version,
            lat=lat,
            lon=lon,
            tz=tz,
            elev=elev,
            run_period="Annual, 1, 1, , 12, 31, , Monday, Yes, Yes, No, Yes, Yes",
        )
        + """
Schedule:Constant, HeatSetpoint, Temperature, """
        + f"{heat_sp};\nSchedule:Constant, CoolSetpoint, Temperature, {cool_sp};\n"
        + "Schedule:Constant, ControlSched, ControlType, 4;\n"
        + _envelope_objects()
        + _surfaces(length, width, height)
        + f"""
ZoneInfiltration:DesignFlowRate,
  Infiltration, {ZONE}, AlwaysOn, AirChanges/Hour, , , , {ach}, 1, 0, 0, 0;

Lights, OfficeLights, {ZONE}, AlwaysOn, Watts/Area, , {lights_w_m2}, , 0, 0.2, 0.2, 0, General;
ElectricEquipment, OfficeEquipment, {ZONE}, AlwaysOn, Watts/Area, , {equip}, , 0, 0, 0;

ZoneControl:Thermostat,
  ZoneThermostat, {ZONE}, ControlSched, ThermostatSetpoint:DualSetpoint, DualSetpoints;

ThermostatSetpoint:DualSetpoint,
  DualSetpoints, HeatSetpoint, CoolSetpoint;

{hvac}
"""
        + _outputs()
    )
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def write_freefloat_idf(*, days: int = 3, ach: float | None = None, path: Path | None = None) -> Path:
    """January free float: infiltration only, 20 °C uniform zone initial condition."""
    version, lat, lon, tz, elev = _weather_fields()
    length = float(HOUSE["length_m"])
    width = float(HOUSE["width_m"])
    height = float(HOUSE["height_m"])
    ach_val = TRUTH_ACH if ach is None else ach
    target = path or (ROOT / "results" / "idf" / f"freefloat_{days}d.idf")
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = (
        _header(
            version=version,
            lat=lat,
            lon=lon,
            tz=tz,
            elev=elev,
            run_period=f"JanFreeFloat, 1, 1, , 1, {days}, , Monday, Yes, Yes, No, Yes, Yes",
        )
        + _envelope_objects()
        + _surfaces(length, width, height)
        + f"""

ZoneInfiltration:DesignFlowRate,
  Infiltration, {ZONE}, AlwaysOn, AirChanges/Hour, , , , {ach_val}, 1, 0, 0, 0;
{_outputs().strip()}
"""
    )
    target.write_text(text, encoding="utf-8", newline="\n")
    return target


def materialize_baseline_idf() -> Path:
    """Tracked copy used when EnergyPlus is not installed (syntax / review)."""
    out = ROOT / "idf" / "canonical_house_baseline.idf"
    return write_annual_idf(ach=BASELINE_ACH, lights_w_m2=BASELINE_LIGHTS_W_M2, path=out)


if __name__ == "__main__":
    path = materialize_baseline_idf()
    print(f"Wrote {path}")