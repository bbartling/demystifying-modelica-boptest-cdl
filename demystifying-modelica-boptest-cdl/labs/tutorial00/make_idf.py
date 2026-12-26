"""Write a one-zone little-house EnergyPlus IDF as plain text.

The box is 10 m by 8 m by 3 m with an all-electric packaged terminal heat pump
(sized for ~80 m²), not IdealLoads. Lights and plug loads are electric.
"""
from pathlib import Path
import json
import sys

LABS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LABS))
from heat_pump_idf import heat_pump_objects  # noqa: E402

HOUSE = json.loads((LABS / "house.json").read_text(encoding="utf-8"))
LENGTH_M = HOUSE["length_m"]
WIDTH_M = HOUSE["width_m"]
HEIGHT_M = HOUSE["height_m"]
EQUIP_W_M2 = HOUSE["equipment_w_m2"]
HEAT_SETPOINT_C = HOUSE["heating_setpoint_c"]
COOL_SETPOINT_C = HOUSE["cooling_setpoint_c"]
WALL_RSI = HOUSE["wall_rsi"]
ROOF_RSI = HOUSE["ceiling_rsi"]
FLOOR = HOUSE["floor_concrete"]

TRUTH_ACH = HOUSE["infiltration_ach"]
TRUTH_LIGHTS_W_M2 = HOUSE["lights_w_m2"]

BASELINE_ACH = 1.20
BASELINE_LIGHTS_W_M2 = 14.0


def write_idf(
    path,
    ach,
    lights_w_m2,
    version,
    latitude,
    longitude,
    timezone,
    elevation,
    heat_setpoint_c=None,
    cool_setpoint_c=None,
    heat_sat_c=None,
    cool_sat_c=None,
):
    """Write one annual IDF. ach is infiltration air changes per hour.

    heat_setpoint_c / cool_setpoint_c — zone dual setpoints (house.json defaults).
    heat_sat_c / cool_sat_c — accepted for Lesson 0 API compatibility; ignored for
    the physical heat pump (supply air comes from coil/fan physics).
    """
    _ = heat_sat_c, cool_sat_c
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    length, width, height = LENGTH_M, WIDTH_M, HEIGHT_M
    heat_sp = HEAT_SETPOINT_C if heat_setpoint_c is None else float(heat_setpoint_c)
    cool_sp = COOL_SETPOINT_C if cool_setpoint_c is None else float(cool_setpoint_c)
    if heat_sp >= cool_sp:
        raise ValueError(f"heating setpoint {heat_sp} must be below cooling {cool_sp}")
    hvac = heat_pump_objects()
    text = f"""Version,{version};

SimulationControl,
  No, No, No, No, Yes;

Building,
  SmallOfficeBox,
  0, Suburbs, 0.04, 0.4, FullExterior, 25, 6;

Timestep,4;

Site:Location,
  WeatherFileLocation,
  {latitude}, {longitude}, {timezone}, {elevation};

RunPeriod,
  Annual, 1, 1, , 12, 31, , Monday, Yes, Yes, No, Yes, Yes;

GlobalGeometryRules,
  UpperLeftCorner, CounterClockWise, World;

ScheduleTypeLimits, Fraction, 0, 1, Continuous;
ScheduleTypeLimits, Temperature, -60, 200, Continuous, Temperature;
ScheduleTypeLimits, ControlType, 0, 4, Discrete, Control;

Schedule:Constant, AlwaysOn, Fraction, 1.0;
Schedule:Constant, HeatSetpoint, Temperature, {heat_sp};
Schedule:Constant, CoolSetpoint, Temperature, {cool_sp};
Schedule:Constant, ControlSched, ControlType, 4;

Material:NoMass, WallInsulation, Rough, {WALL_RSI}, 0.9, 0.7, 0.7;
Material:NoMass, RoofInsulation, Rough, {ROOF_RSI}, 0.9, 0.7, 0.7;
Material, ConcreteFloor, MediumRough,
  {FLOOR['thickness_m']}, {FLOOR['conductivity_w_mk']}, {FLOOR['density_kg_m3']}, {FLOOR['specific_heat_j_kgk']},
  {FLOOR['thermal_absorptance']}, {FLOOR['solar_absorptance']}, {FLOOR['visible_absorptance']};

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
  Infiltration, ZONE ONE, AlwaysOn, AirChanges/Hour, , , , {ach}, 1, 0, 0, 0;

Lights, OfficeLights, ZONE ONE, AlwaysOn, Watts/Area, , {lights_w_m2}, , 0, 0.2, 0.2, 0, General;
ElectricEquipment, OfficeEquipment, ZONE ONE, AlwaysOn, Watts/Area, , {EQUIP_W_M2}, , 0, 0, 0;

ZoneControl:Thermostat,
  ZoneThermostat, ZONE ONE, ControlSched, ThermostatSetpoint:DualSetpoint, DualSetpoints;

ThermostatSetpoint:DualSetpoint,
  DualSetpoints, HeatSetpoint, CoolSetpoint;

{hvac}
Output:Meter, Electricity:Facility, Hourly;
Output:Meter, Cooling:Electricity, Hourly;
Output:Meter, Heating:Electricity, Hourly;
Output:Meter, Fans:Electricity, Hourly;
Output:Variable,*,Zone Mean Air Temperature,Hourly;
"""
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


if __name__ == "__main__":
    from run_energyplus import find_install, weather_location, energyplus_version

    eplus, _exe = find_install()
    lat, lon, tz, elev = weather_location(eplus)
    version = energyplus_version()
    target = Path(__file__).resolve().parent / "energyplus" / "baseline" / "box.idf"
    write_idf(target, BASELINE_ACH, BASELINE_LIGHTS_W_M2, version, lat, lon, tz, elev)
    print(f"Wrote {target}")
    print(f"Baseline infiltration {BASELINE_ACH} ACH, lights {BASELINE_LIGHTS_W_M2} W/m2")