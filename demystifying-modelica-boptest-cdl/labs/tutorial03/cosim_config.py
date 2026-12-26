"""Paths and constants for Lesson 3 CDL ↔ EnergyPlus co-simulation."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
LESSON01 = LABS / "tutorial01"
LESSON02 = LABS / "tutorial02"
LESSON05 = LABS / "tutorial05"
sys.path.insert(0, str(LABS))
sys.path.insert(0, str(LESSON02))
from heat_pump_idf import DESIGN_FLOW_KG_S, IDS  # noqa: E402
from house_setpoint import load_house_setpoints, load_setpoints  # noqa: E402

_HOUSE_SETPOINTS = load_house_setpoints()
TSET_HEAT_C = float(_HOUSE_SETPOINTS["heating_setpoint_c"])
TSET_COOL_C = float(_HOUSE_SETPOINTS["cooling_setpoint_c"])
TSET_C = TSET_HEAT_C
DEADBAND_K = float(_HOUSE_SETPOINTS["deadband_K"])
ZONE_NAME = "ZONE ONE"
BUILD = ROOT / "build"
FMU_PATH = LESSON02 / "build" / "HeatingThermostat.fmu"
RESULTS = ROOT / "results"
IMAGES = ROOT / "images"
COSIM_PLOT_NAMES = ("cosim_january.png", "cosim_heating.png")

THERMOSTAT_COMPONENT = "Zone Temperature Control"
ACTUATOR_HEAT_SP = "Heating Setpoint"
ACTUATOR_COOL_SP = "Cooling Setpoint"
SCHEDULE_COMPONENT = "Schedule:Constant"
ACTUATOR_SCHEDULE_VALUE = "Schedule Value"
AVAILABILITY_SCHEDULE = IDS.cdl_availability_schedule
SUPPLY_FLOW_KG_S = DESIGN_FLOW_KG_S
MIN_SUPPLY_FLOW_KG_S = 0.02

LIVE_KEYS = (
    "time", "outdoor", "names", "temps", "surfNames", "surfTemps",
    "month", "day", "hour", "minute", "stepsPerHour",
    "hvacNames", "heatW", "coolW", "source", "cdlHeating", "cdlCooling",
)
ALLOWED_STEPS_PER_HOUR = (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60)
HEAT_RATE = "Zone Air System Sensible Heating Rate"
HEAT_ENERGY = "Zone Air System Sensible Heating Energy"
COOL_RATE = "Zone Air System Sensible Cooling Rate"
COOL_ENERGY = "Zone Air System Sensible Cooling Energy"
WEATHER_ENVIRONMENT = 3
OFF_HEAT_TOLERANCE_W = 50.0
OFF_COOL_TOLERANCE_W = 50.0
DEMAND_OUTDOOR_BELOW_C = 15.0
DEMAND_OUTDOOR_ABOVE_C = 22.0
MIN_ACTUATOR_EFFECT_W = 100.0
BAND_TOLERANCE_K = 1.5
BAND_FRACTION_MIN = 0.85
COMFORT_REPORT_LOW_C = 20.0
COMFORT_REPORT_HIGH_C = 26.0
JOULES_PER_KWH = 3.6e6
SUPPLY_REPORTS = {
    "supply_flow_kg_s": ("System Node Mass Flow Rate", "kg/s"),
    "supply_temp_C": ("System Node Temperature", "C"),
    "supply_humidity_kg_kg": ("System Node Humidity Ratio", "kgWater/kgDryAir"),
}
_UNIT = IDS.unit_name.replace(" ", "")
# What the heat pump used and how long it ran. None of these is the heat it delivered to the room.
EQUIPMENT_REPORTS = {
    "unit_electric_W": ("Zone Packaged Terminal Heat Pump Electricity Rate", IDS.unit_name, "W"),
    "heat_compressor_W": ("Heating Coil Electricity Rate", f"{_UNIT}DXHeatCoil", "W"),
    "cool_compressor_W": ("Cooling Coil Electricity Rate", f"{_UNIT}CoolCoil", "W"),
    "backup_heat_W": ("Heating Coil Electricity Rate", f"{_UNIT}SuppHeatCoil", "W"),
    "fan_W": ("Fan Electricity Rate", f"{_UNIT}SupplyFan", "W"),
    "heat_compressor_runtime": ("Heating Coil Runtime Fraction", f"{_UNIT}DXHeatCoil", ""),
    "cool_compressor_runtime": ("Cooling Coil Runtime Fraction", f"{_UNIT}CoolCoil", ""),
}
CSV_FIELDS = (
    "controller", *SUPPLY_REPORTS, *EQUIPMENT_REPORTS,
    "t_start_s", "t_end_s", "time_s", "time",
    "month", "day", "hour", "minute",
    "T_in_C", "outdoor_C", "zone_C",
    "heating", "cooling",
    "heat_sample_W", "cool_sample_W",
    "heat_mean_W", "cool_mean_W",
    "heat_energy_J", "cool_energy_J",
    "heat_W",
)