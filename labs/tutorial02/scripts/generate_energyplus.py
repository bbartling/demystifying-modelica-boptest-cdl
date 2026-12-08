"""Run the EnergyPlus 1ZoneUncontrolled model for 14 Chicago winter days.

Hourly output averages are treated as interpolated boundary samples for this
introductory exercise. They are NOT instantaneous weather measurements.
"""
import csv
import glob
import os
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
WORK = ROOT / "energyplus"
OUTPUT = WORK / "output"
DAYS = 14


def find_energyplus():
    configured = os.getenv("ENERGYPLUS_DIR")
    if configured:
        path = Path(configured)
        return path.parent if path.is_file() else path
    executable = shutil.which("energyplus")
    if executable:
        return Path(executable).resolve().parent
    known = Path(r"C:\EnergyPlusV26-1-0")
    if known.exists():
        return known
    candidates = sorted(glob.glob(r"C:\EnergyPlusV*"), reverse=True)
    if candidates:
        return Path(candidates[0])
    raise FileNotFoundError("Cannot find EnergyPlus. Set ENERGYPLUS_DIR.")


def find_column(columns, name):
    matches = [column for column in columns
               if name.casefold() in column.casefold()
               and "(hourly)" in column.casefold()]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one hourly column for {name}: {matches}")
    return matches[0]


def main():
    eplus = find_energyplus()
    exe = next((p for p in (eplus/"energyplus.exe", eplus/"energyplus")
                if p.exists()), None)
    if exe is None:
        raise FileNotFoundError(f"Missing EnergyPlus executable in {eplus}")
    source = eplus/"ExampleFiles"/"1ZoneUncontrolled.idf"
    weather = eplus/"WeatherData"/"USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw"
    for file in (source, weather):
        if not file.exists():
            raise FileNotFoundError(file)
    for directory in (WORK, OUTPUT, DATA):
        directory.mkdir(parents=True, exist_ok=True)

    original = source.read_text(encoding="utf-8-sig", errors="replace")
    original = re.sub(r"![^\n]*", "", original)
    objects = [obj.strip() for obj in original.split(";") if obj.strip()]
    replace = {"simulationcontrol", "runperiod", "timestep",
               "output:variable", "outputcontrol:files"}
    objects = [obj for obj in objects
               if obj.split(",", 1)[0].strip().lower() not in replace]
    objects.extend([
        "SimulationControl, No, No, No, No, Yes",
        "Timestep, 6",
        f"RunPeriod, Chicago Calibration and Validation, 1, 1, , 1, {DAYS}",
        "Output:Variable, *, Site Outdoor Air Drybulb Temperature, Hourly",
        "Output:Variable, *, Zone Mean Air Temperature, Hourly",
    ])
    target = WORK/"RoomCalibration.idf"
    target.write_text(";\n\n".join(objects)+";\n", encoding="utf-8")
    output_csv = OUTPUT/"eplusout.csv"
    output_csv.unlink(missing_ok=True)
    command = [str(exe), "-w", str(weather), "-d", str(OUTPUT), "-r", str(target)]
    print("Running:", " ".join(command), flush=True)
    subprocess.run(command, check=True)
    if not output_csv.exists():
        raise RuntimeError(f"EnergyPlus output not created: {output_csv}")

    with output_csv.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        columns = reader.fieldnames or []
        rows = list(reader)
    if len(rows) != DAYS*24:
        raise RuntimeError(f"Expected {DAYS*24} hourly records; got {len(rows)}")
    outdoor_col = find_column(columns, "Site Outdoor Air Drybulb Temperature")
    zone_col = find_column(columns, "Zone Mean Air Temperature")
    outdoor = [float(row[outdoor_col]) for row in rows]
    zone = [float(row[zone_col]) for row in rows]

    with (DATA/"weather.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["time", "datetime", "outdoor_C", "zone_C", "dataset"])
        for i, row in enumerate(rows):
            writer.writerow([
                i*3600, row["Date/Time"], outdoor[i], zone[i],
                "calibration" if i < 168 else "validation",
            ])

    values = ",\n    ".join(f"{x:.12f}" for x in outdoor)
    modelica = (
        "package WeatherData\n"
        f"  constant Integer N = {len(outdoor)};\n"
        '  constant Real dt(unit="s") = 3600;\n'
        f"  constant Real TInitialC = {zone[0]:.12f};\n"
        f"  constant Real TOutdoorC[N] = {{{values}}};\n"
        "end WeatherData;\n"
    )
    (DATA/"WeatherData.mo").write_text(modelica, encoding="utf-8")
    print(f"PASS: Generated {len(rows)} hourly records")
    print(f"Outdoor range: {min(outdoor):.2f} to {max(outdoor):.2f} C")
    print(f"Zone range: {min(zone):.2f} to {max(zone):.2f} C")


if __name__ == "__main__":
    main()
