"""Generate an original two-zone building using EnergyPlus 26.1 HVAC templates.

Requires the EnergyPlus installation's ExampleFiles for template field defaults,
schedules and design days. No example IDF is distributed by this script.
"""
import argparse
import csv
import json
import os
import re
import subprocess
import sys
from pathlib import Path


def objects(path):
    text = re.sub(r"!.*", "", path.read_text(encoding="utf-8-sig", errors="replace"))
    return [[v.strip() for v in obj.split(",")] for obj in text.split(";") if obj.strip()]


def render(fields):
    return ",\n  ".join(fields) + ";\n"


def surface(name, kind, construction, zone, boundary, other, points):
    outside = "SunExposed, WindExposed" if boundary == "Outdoors" else "NoSun, NoWind"
    return (f"BuildingSurface:Detailed,{name},{kind},{construction},{zone},,{boundary},{other},"
            f"{outside},, {len(points)}," + ",".join(str(c) for p in points for c in p) + ";\n")


def build(example):
    objs = objects(example)
    selected = [o for o in objs if o[0].lower() in {
        "scheduletypelimits", "schedule:compact", "sizingperiod:designday"}]
    system = next(o.copy() for o in objs if o[0].lower() == "hvactemplate:system:packagedvav")
    system = ["" if v.upper() == "PLENUM-1" else v for v in system]
    system[2] = "FanAvailSched"
    zone_template = next(o for o in objs if o[0].lower() == "hvactemplate:zone:vav")
    text = """Version,26.1;
Building,Two Zone VAV,0,Suburbs,0.04,0.4,FullExterior,25,6;
Timestep,60;
SimulationControl,Yes,Yes,No,No,Yes;
GlobalGeometryRules,UpperLeftCorner,CounterClockWise,World;
Site:Location,Chicago,41.98,-87.92,-6,201;
RunPeriod,Sample,7,21,2026,7,21,2026,,Yes,Yes,No,Yes,Yes;
Material:NoMass,Envelope,Rough,2.5,0.9,0.7,0.7;
Material,Partition,MediumSmooth,0.12,0.7,1800,840,0.9,0.7,0.7;
Construction,Wall,Envelope;
Construction,Inner,Partition;
Site:GroundTemperature:BuildingSurface,18,18,18,18,18,18,18,18,18,18,18,18;
"""
    text += "".join(render(o) for o in selected)
    text += render(["HVACTemplate:Thermostat", "Thermostat", "", "21", "", "24"])
    text += render(system)
    for i, zone in enumerate(("Zone A", "Zone B")):
        x = 10 * i
        text += f"Zone,{zone},0,0,0,0,1,1;\n"
        template = zone_template.copy()
        template[1:4] = [zone, system[1], "Thermostat"]
        text += render(template)
        # Counterclockwise seen from outside. The shared wall has paired surfaces.
        p = [(x,0,0),(x+10,0,0),(x+10,8,0),(x,8,0)]
        q = [(a,b,3) for a,b,_ in p]
        text += surface(f"Floor {i}", "Floor", "Wall", zone, "Ground", "", p[::-1])
        text += surface(f"Roof {i}", "Roof", "Wall", zone, "Outdoors", "", q)
        for j in range(4):
            k = (j+1)%4
            shared = (i == 0 and j == 1) or (i == 1 and j == 3)
            other = f"Partition {1-i} {3 if i == 0 else 1}" if shared else ""
            name = f"Partition {i} {j}" if shared else f"Wall {i} {j}"
            text += surface(name, "Wall", "Inner" if shared else "Wall", zone,
                            "Surface" if shared else "Outdoors", other, [p[j],p[k],q[k],q[j]])
        text += f"ElectricEquipment,Load {i},{zone},Always Load,EquipmentLevel,{500 if i == 0 else 3500},,,0,0,0;\n"
    text += "Schedule:Constant,Always Load,Any Number,1;\n"
    text += "Output:Variable,*,Zone Mean Air Temperature,Timestep;\n"
    text += "Output:Variable,*,System Node Mass Flow Rate,Timestep;\n"
    text += "Output:Variable,*,System Node Temperature,Timestep;\n"
    text += "Output:Variable,*,Site Outdoor Air Drybulb Temperature,Timestep;\n"
    return text


def prepare(root, scratch):
    """Resolve inputs and refuse old results before launching EnergyPlus."""
    root, scratch = root.expanduser().resolve(), scratch.expanduser().resolve()
    executable = root / ("energyplus.exe" if sys.platform == "win32" else "energyplus")
    example = root / "ExampleFiles" / "HVACTemplate-5ZonePackagedVAV.idf"
    weather = root / "WeatherData" / "USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw"
    for path in (executable, example, weather):
        if not path.is_file():
            raise FileNotFoundError(path)
    version = subprocess.run([str(executable), "--version"], check=True, capture_output=True, text=True).stdout
    if not re.search(r"\bVersion\s+26\.1(?:\.0)?(?:[-\s]|$)", version, re.IGNORECASE):
        raise ValueError(f"EnergyPlus 26.1 is required, found {version.strip()}")
    scratch.mkdir(parents=True, exist_ok=True)
    if any(scratch.iterdir()):
        raise ValueError(f"Scratch directory must be empty to avoid stale results: {scratch}")
    return executable, example, weather, scratch


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--energyplus", type=Path, default=os.environ.get("ENERGYPLUS_DIR"),
                        help="EnergyPlus 26.1 installation directory, or set ENERGYPLUS_DIR")
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("sample_day.json"))
    args = parser.parse_args()
    if args.energyplus is None:
        parser.error("provide --energyplus or set ENERGYPLUS_DIR")
    executable, example, weather, scratch = prepare(Path(args.energyplus), args.scratch)
    idf = scratch / "two_zone.idf"
    idf.write_text(build(example), encoding="utf-8")
    subprocess.run([str(executable), "-x", "-r", "-w", str(weather), "-d", str(scratch), str(idf)], check=True)
    with (scratch / "eplusout.csv").open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        names = reader.fieldnames
        prefixes = {
            "zoneA": "ZONE A:Zone Mean Air Temperature",
            "zoneB": "ZONE B:Zone Mean Air Temperature",
            "flowA": "ZONE A SUPPLY INLET:System Node Mass Flow Rate",
            "flowB": "ZONE B SUPPLY INLET:System Node Mass Flow Rate",
            "sat": "DXVAV SYS 1 SUPPLY FAN OUTLET:System Node Temperature",
            "outdoor": "Environment:Site Outdoor Air Drybulb Temperature",
        }
        columns = {}
        for key, prefix in prefixes.items():
            matches = [name for name in names if name.startswith(prefix)]
            if len(matches) != 1:
                raise ValueError(f"Expected one output column for {key}: {matches}")
            columns[key] = matches[0]
        rows = []
        for minute, record in enumerate(reader, 1):
            date, clock = record["Date/Time"].split()
            hour, mins, seconds = map(int, clock.split(":"))
            if date != "07/21" or (hour * 60 + mins) != minute or seconds != 0:
                raise ValueError(f"Unexpected timestamp {record['Date/Time']}")
            rows.append({"minute": minute, **{key: round(float(record[col]), 4) for key, col in columns.items()}})
    if len(rows) != 1440:
        raise ValueError(f"Expected 1440 rows, got {len(rows)}")
    result = {"source": "EnergyPlus 26.1.0 | two-zone packaged DX VAV with electric reheat | Chicago TMY3", "date": "2026-07-21", "rows": rows}
    args.output.expanduser().resolve().write_text(json.dumps(result, separators=(",", ":"), allow_nan=False) + "\n", encoding="utf-8")
    print("Simulation completed:", scratch)


if __name__ == "__main__":
    main()
