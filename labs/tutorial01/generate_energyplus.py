import csv
import re
import subprocess
from pathlib import Path

from energyplus_paths import energyplus_exe, find_energyplus_dir


# --------------------------------------------------
# Configuration
# --------------------------------------------------

ROOT = Path(__file__).resolve().parent

EPLUS = find_energyplus_dir()

EXE = energyplus_exe(EPLUS)

SOURCE_IDF = (
    EPLUS
    / "ExampleFiles"
    / "1ZoneUncontrolled.idf"
)

WEATHER = (
    EPLUS
    / "WeatherData"
    / "USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw"
)

WORK = ROOT / "energyplus"
OUTPUT = WORK / "output"

TARGET_IDF = WORK / "RoomCooling.idf"

WORK.mkdir(exist_ok=True)
OUTPUT.mkdir(exist_ok=True)


# --------------------------------------------------
# Read and parse the original IDF
# --------------------------------------------------

def read_idf(path):

    text = path.read_text(
        encoding="utf-8-sig",
        errors="replace"
    )

    # Remove IDF comments.
    text = re.sub(r"![^\n]*", "", text)

    objects = []

    for obj in text.split(";"):

        obj = obj.strip()

        if obj:
            objects.append(obj)

    return objects


def object_type(obj):

    return obj.split(",", 1)[0].strip().lower()


objects = read_idf(SOURCE_IDF)

print(f"Source IDF: {SOURCE_IDF}")
print(f"Original objects: {len(objects)}")


# --------------------------------------------------
# Remove objects we want to replace
# --------------------------------------------------

replace_types = {
    "simulationcontrol",
    "runperiod",
    "timestep",
    "output:variable",
    "outputcontrol:files",
}

objects = [
    obj
    for obj in objects
    if object_type(obj) not in replace_types
]


# --------------------------------------------------
# Configure simulation
# --------------------------------------------------

objects.append("""
SimulationControl,
    No,
    No,
    No,
    No,
    Yes
""".strip())


# Six zone timesteps per hour.
objects.append("""
Timestep,
    6
""".strip())


# January 1 through January 7.
objects.append("""
RunPeriod,
    Chicago Winter Week,
    1,
    1,
    ,
    1,
    7
""".strip())


# --------------------------------------------------
# Request engineering outputs
# --------------------------------------------------

objects.append("""
Output:Variable,
    *,
    Site Outdoor Air Drybulb Temperature,
    Hourly
""".strip())


objects.append("""
Output:Variable,
    *,
    Zone Mean Air Temperature,
    Hourly
""".strip())


# --------------------------------------------------
# Write the modified building
# --------------------------------------------------

TARGET_IDF.write_text(
    ";\n\n".join(objects) + ";\n",
    encoding="utf-8",
    newline="\n",  # keep LF so git stays clean on Windows
)

print(f"Generated IDF: {TARGET_IDF}")
print(f"Weather file: {WEATHER}")


# --------------------------------------------------
# Run EnergyPlus
# --------------------------------------------------

command = [
    str(EXE),
    "-w", str(WEATHER),
    "-d", str(OUTPUT),
    "-r",
    str(TARGET_IDF),
]

print("\nRunning EnergyPlus...")
print(" ".join(command))

result = subprocess.run(command)

if result.returncode != 0:

    raise RuntimeError(
        f"EnergyPlus failed. Inspect {OUTPUT / 'eplusout.err'}"
    )


# --------------------------------------------------
# Read EnergyPlus output
# --------------------------------------------------

csv_path = OUTPUT / "eplusout.csv"

if not csv_path.exists():

    raise FileNotFoundError(
        f"Expected CSV was not generated: {csv_path}"
    )

with csv_path.open(newline="") as f:

    reader = csv.DictReader(f)

    columns = reader.fieldnames

    rows = list(reader)


def find_column(variable):

    matches = [
        col for col in columns
        if variable.lower() in col.lower()
        and "(hourly)" in col.lower()
    ]

    if len(matches) != 1:

        raise RuntimeError(
            f"Expected one column for {variable}, "
            f"found {matches}"
        )

    return matches[0]


outdoor_column = find_column(
    "Site Outdoor Air Drybulb Temperature"
)

zone_column = find_column(
    "Zone Mean Air Temperature"
)


outdoor = [
    float(row[outdoor_column])
    for row in rows
]

zone = [
    float(row[zone_column])
    for row in rows
]

if len(rows) != 168:

    raise RuntimeError(
        f"Expected 168 hourly records, got {len(rows)}"
    )


# --------------------------------------------------
# Write a clean weather/temperature CSV
# --------------------------------------------------

clean_csv = WORK / "weather.csv"

with clean_csv.open("w", newline="") as f:

    writer = csv.writer(f)

    writer.writerow([
        "time",
        "datetime",
        "outdoor_C",
        "zone_C",
    ])

    for i, row in enumerate(rows):

        writer.writerow([
            i * 3600,
            row["Date/Time"],
            outdoor[i],
            zone[i],
        ])


# --------------------------------------------------
# Generate Modelica weather data
# --------------------------------------------------

# We use a generated Modelica package so this lab
# does not require installing the Buildings Library.

temperatures = ",\n    ".join(
    f"{value:.8f}" for value in outdoor
)

weather_model = f"""
package WeatherData

  constant Integer N = {len(outdoor)};

  constant Real dt = 3600;

  constant Real TInitialC = {zone[0]:.8f};

  constant Real TOutdoorC[N] = {{
    {temperatures}
  }};

end WeatherData;
"""

(ROOT / "WeatherData.mo").write_text(
    weather_model,
    encoding="utf-8",
    newline="\n",  # keep LF so git stays clean on Windows
)


# --------------------------------------------------
# Report
# --------------------------------------------------

print("\n" + "=" * 60)
print("ENERGYPLUS SIMULATION COMPLETE")
print("=" * 60)

print(f"Hourly samples: {len(rows)}")

print(f"Outdoor minimum: {min(outdoor):.2f} C")
print(f"Outdoor maximum: {max(outdoor):.2f} C")

print(f"Zone minimum: {min(zone):.2f} C")
print(f"Zone maximum: {max(zone):.2f} C")

print(f"Clean CSV: {clean_csv}")
print(f"Modelica data: {ROOT / 'WeatherData.mo'}")