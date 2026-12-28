"""Write two_zone.idf, the two-zone VAV building that the twin server can run live.

Everything in it is written here: geometry, constructions, schedules, design days and the HVAC template fields. ExpandObjects of
EnergyPlus 26.1 turns the templates into ordinary objects. The building is synthetic and not calibrated.

  python make_model.py --energyplus <installation-directory>
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from twin_server import idf  # noqa: E402

SIZE, DEPTH, HEIGHT = 10.0, 8.0, 3.0
LOADS_W = {"Zone A": 500.0, "Zone B": 3500.0}
ON = "Through: 12/31,For: AllDays,Until: 24:00,1"
# No gains on the winter design day. Otherwise zone B needs no heating there and EnergyPlus can not size its reheat coil.
GAINS = "Through: 12/31,For: WinterDesignDay,Until: 24:00,0,For: AllOtherDays,Until: 24:00,1"


def compact(kind: str, text: str) -> dict:
    return {"schedule_type_limits_name": kind, "data": [{"field": f} for f in text.split(",")]}


def surfaces() -> dict:
    out = {}
    for i, zone in enumerate(LOADS_W):
        x = SIZE * i
        low = [(x, 0, 0), (x + SIZE, 0, 0), (x + SIZE, DEPTH, 0), (x, DEPTH, 0)]
        high = [(a, b, HEIGHT) for a, b, _ in low]
        faces = {"Floor": ("Floor", low[::-1]), "Roof": ("Roof", high)}
        for j, side in enumerate(("South", "East", "North", "West")):
            k = (j + 1) % 4
            faces[side] = ("Wall", [high[j], low[j], low[k], high[k]])
        for side, (kind, points) in faces.items():
            shared = (i, side) in ((0, "East"), (1, "West"))
            boundary = "Ground" if side == "Floor" else "Surface" if shared else "Outdoors"
            sun = boundary == "Outdoors"
            body = {"surface_type": kind, "construction_name": "Inner Wall" if shared else side if side in ("Floor", "Roof") else "Outer Wall", "zone_name": zone,
                    "outside_boundary_condition": boundary, "sun_exposure": "SunExposed" if sun else "NoSun", "wind_exposure": "WindExposed" if sun else "NoWind",
                    "number_of_vertices": 4, "vertices": [dict(zip(("vertex_x_coordinate", "vertex_y_coordinate", "vertex_z_coordinate"), p)) for p in points]}
            if shared:
                body["outside_boundary_condition_object"] = "Zone B West" if i == 0 else "Zone A East"
            out[f"{zone} {side}"] = body
    return out


def design_day(month: int, day: int, kind: str, dry: float, span: float, wet: float, wind: float, clear: float) -> dict:
    return {"month": month, "day_of_month": day, "day_type": kind, "maximum_dry_bulb_temperature": dry, "daily_dry_bulb_temperature_range": span,
            "humidity_condition_type": "WetBulb", "wetbulb_or_dewpoint_at_maximum_dry_bulb": wet, "barometric_pressure": 98934, "wind_speed": wind,
            "wind_direction": 270 if month == 1 else 230, "solar_model_indicator": "ASHRAEClearSky", "sky_clearness": clear}


def source() -> dict:
    layer = lambda t, k, d, c: {"roughness": "MediumRough", "thickness": t, "conductivity": k, "density": d, "specific_heat": c}
    return {
        "Version": {"Version 1": {"version_identifier": "26.1"}},
        "Building": {"Two Zone VAV": {"north_axis": 0, "terrain": "Suburbs", "solar_distribution": "FullExterior", "maximum_number_of_warmup_days": 40,
                                      "minimum_number_of_warmup_days": 6}},
        "Timestep": {"Timestep 1": {"number_of_timesteps_per_hour": 60}},
        "SimulationControl": {"SimulationControl 1": {"do_zone_sizing_calculation": "Yes", "do_system_sizing_calculation": "Yes", "do_plant_sizing_calculation": "No",
                                                      "run_simulation_for_sizing_periods": "No", "run_simulation_for_weather_file_run_periods": "Yes"}},
        "GlobalGeometryRules": {"GlobalGeometryRules 1": {"starting_vertex_position": "UpperLeftCorner", "vertex_entry_direction": "Counterclockwise", "coordinate_system": "World"}},
        "Site:Location": {"Chicago": {"latitude": 41.98, "longitude": -87.92, "time_zone": -6, "elevation": 201}},
        "SizingPeriod:DesignDay": {"Winter 99.6%": design_day(1, 21, "WinterDesignDay", -20.0, 0, -20.0, 4.9, 0),
                                   "Summer 0.4%": design_day(7, 21, "SummerDesignDay", 33.3, 10.5, 23.7, 5.3, 1)},
        "RunPeriod": {"Year": {"begin_month": 1, "begin_day_of_month": 1, "begin_year": 2026, "end_month": 12, "end_day_of_month": 31, "end_year": 2026}},
        "Site:GroundTemperature:BuildingSurface": {"Ground 1": {f"{m}_ground_temperature": 18 for m in ("january", "february", "march", "april", "may", "june", "july",
                                                                "august", "september", "october", "november", "december")}},
        "ScheduleTypeLimits": {"Fraction": {"lower_limit_value": 0, "upper_limit_value": 1, "numeric_type": "Continuous"},
                               "Temperature": {"lower_limit_value": -60, "upper_limit_value": 200, "numeric_type": "Continuous", "unit_type": "Temperature"}},
        "Schedule:Compact": {"Always On": compact("Fraction", ON), "AHU Availability": compact("Fraction", ON),
                             **{f"{zone} Minimum Flow": compact("Fraction", ON[:-1] + "0.3") for zone in LOADS_W}, "Internal Gains": compact("Fraction", GAINS)},
        "Material": {"Insulated Panel": layer(0.12, 0.045, 60, 1000), "Gypsum": layer(0.0125, 0.16, 800, 1090), "Concrete": layer(0.15, 1.7, 2300, 880),
                     "Roof Insulation": layer(0.2, 0.045, 60, 1000)},
        "Construction": {"Outer Wall": {"outside_layer": "Insulated Panel", "layer_2": "Gypsum"}, "Inner Wall": {"outside_layer": "Gypsum", "layer_2": "Insulated Panel", "layer_3": "Gypsum"},
                         "Roof": {"outside_layer": "Roof Insulation", "layer_2": "Gypsum"}, "Floor": {"outside_layer": "Concrete"}},
        "Zone": {zone: {} for zone in LOADS_W},
        "BuildingSurface:Detailed": surfaces(),
        "ElectricEquipment": {f"{zone} Gains": {"zone_or_zonelist_or_space_or_spacelist_name": zone, "schedule_name": "Internal Gains", "design_level_calculation_method": "EquipmentLevel",
                                                "design_level": w} for zone, w in LOADS_W.items()},
        "ZoneInfiltration:DesignFlowRate": {f"{zone} Infiltration": {"zone_or_zonelist_or_space_or_spacelist_name": zone, "schedule_name": "Always On",
                                                                     "design_flow_rate_calculation_method": "AirChanges/Hour", "air_changes_per_hour": 0.3} for zone in LOADS_W},
        "HVACTemplate:Thermostat": {"Comfort": {"constant_heating_setpoint": 21, "constant_cooling_setpoint": 24}},
        "HVACTemplate:Zone:VAV": {f"{zone} VAV": {"zone_name": zone, "template_vav_system_name": "AHU", "template_thermostat_name": "Comfort", 
                                                  "zone_minimum_air_flow_input_method": "Scheduled", "minimum_air_flow_fraction_schedule_name": f"{zone} Minimum Flow",
                                                  "outdoor_air_method": "Flow/Zone", "outdoor_air_flow_rate_per_zone": 0.02,
                                                  "reheat_coil_type": "Electric", "damper_heating_action": "Normal"} for zone in LOADS_W},
        "HVACTemplate:System:PackagedVAV": {"AHU": {"system_availability_schedule_name": "AHU Availability", "cooling_coil_type": "TwoSpeedDX", "heating_coil_type": "Electric",
                                                    "supply_fan_placement": "DrawThrough", "cooling_coil_design_setpoint": 13, "heating_coil_design_setpoint": 10,
                                                    "economizer_type": "NoEconomizer", "minimum_outdoor_air_control_type": "FixedMinimum"}},
    }


def build(root: Path) -> str:
    text = idf.from_epjson(source(), idf.schema(root))
    with tempfile.TemporaryDirectory(prefix="two-zone-") as folder:
        work = Path(folder)
        (work / "in.idf").write_text(text, encoding="utf-8")
        shutil.copy(root / "Energy+.idd", work)
        name = "ExpandObjects.exe" if sys.platform == "win32" else "ExpandObjects"
        done = subprocess.run([str(root / name)], cwd=work, capture_output=True, text=True, timeout=120)
        if not (work / "expanded.idf").is_file():
            raise RuntimeError(f"ExpandObjects failed: {done.stdout[-500:]}")
        expanded = idf.Model((work / "expanded.idf").read_text(encoding="utf-8"), idf.schema(root))
    # Template objects stay in the file as comments; only the objects are kept, one field per line.
    head = "! Two-zone VAV building, synthetic and not calibrated. Written by make_model.py; do not edit by hand.\n\n"
    return head + "\n".join(idf.render(i.kind, i.fields) for i in expanded.items)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--energyplus", type=Path, default=os.environ.get("ENERGYPLUS_DIR"))
    parser.add_argument("--output", type=Path, default=HERE / "two_zone.idf")
    args = parser.parse_args()
    if args.energyplus is None:
        parser.error("provide --energyplus or set ENERGYPLUS_DIR")
    args.output.write_text(build(Path(args.energyplus)), encoding="utf-8", newline="\n")
    print(args.output)


if __name__ == "__main__":
    main()
