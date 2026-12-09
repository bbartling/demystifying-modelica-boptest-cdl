"""Find EnergyPlus, run one annual IDF, and return 12 monthly fuel totals.

Discovery order matches labs/tutorial02/energyplus_paths.py, then the weather
file:
1. WeatherData/USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw if that file exists.
2. Otherwise the first *.epw in WeatherData, sorted by file name.
"""
import subprocess
from pathlib import Path

import pandas as pd

from energyplus_paths import energyplus_exe, find_energyplus_dir
from make_idf import BASELINE_ACH, BASELINE_LIGHTS_W_M2, write_idf

ROOT = Path(__file__).resolve().parent
J_PER_KWH = 3.6e6
J_PER_THERM = 105505585.262  # 100,000 Btu
PREFERRED_EPW = "USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw"


def find_install():
    eplus = find_energyplus_dir()
    return eplus, energyplus_exe(eplus)


def find_weather(eplus_dir):
    weather_dir = Path(eplus_dir) / "WeatherData"
    preferred = weather_dir / PREFERRED_EPW
    if preferred.is_file():
        return preferred
    matches = sorted(weather_dir.glob("*.epw"))
    if not matches:
        raise FileNotFoundError(f"No EPW files in {weather_dir}")
    return matches[0]


def weather_location(eplus_dir):
    """Latitude, longitude, time zone, elevation from the chosen EPW header."""
    weather = find_weather(eplus_dir)
    for line in weather.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("LOCATION"):
            fields = line.split(",")
            return float(fields[6]), float(fields[7]), float(fields[8]), float(fields[9])
    raise RuntimeError(f"{weather} has no LOCATION header")


def energyplus_version():
    _eplus, exe = find_install()
    out = subprocess.check_output([str(exe), "--version"], text=True)
    token = out.split("Version", 1)[1].strip().split()[0]
    major_minor = token.split("-", 1)[0].split(".")
    return ".".join(major_minor[:2])


def monthly_from_hourly(csv_path):
    frame = pd.read_csv(csv_path)
    electric_col = next(col for col in frame.columns if "Electricity:Facility" in col)
    gas_col = next(col for col in frame.columns if "NaturalGas:Facility" in col)
    month = frame["Date/Time"].astype(str).str.extract(r"(\d+)\s*/")[0].astype(int)
    grouped = frame.groupby(month)[[electric_col, gas_col]].sum()
    if list(grouped.index) != list(range(1, 13)):
        raise RuntimeError(f"Expected 12 months, got {list(grouped.index)}")
    return pd.DataFrame({
        "month": list(range(1, 13)),
        "electricity_kwh": grouped[electric_col].to_numpy() / J_PER_KWH,
        "gas_therms": grouped[gas_col].to_numpy() / J_PER_THERM,
    })


def simulate(tag, ach, lights_w_m2):
    """Run one case. tag is a folder name under energyplus/."""
    eplus, exe = find_install()
    weather = find_weather(eplus)
    lat, lon, tz, elev = weather_location(eplus)
    work = ROOT / "energyplus" / tag
    output = work / "output"
    output.mkdir(parents=True, exist_ok=True)
    idf = write_idf(
        work / "box.idf",
        ach,
        lights_w_m2,
        energyplus_version(),
        lat,
        lon,
        tz,
        elev,
    )
    command = [str(exe), "-w", str(weather), "-d", str(output), "-r", str(idf)]
    print("Running:", " ".join(command), flush=True)
    completed = subprocess.run(command)
    if completed.returncode != 0:
        raise RuntimeError(f"EnergyPlus failed for {tag}. See {output / 'eplusout.err'}")
    monthly = monthly_from_hourly(output / "eplusout.csv")
    monthly.insert(0, "tag", tag)
    monthly.insert(1, "ach", ach)
    monthly.insert(2, "lights_w_m2", lights_w_m2)
    print(
        f"{tag}: annual electricity {monthly['electricity_kwh'].sum():.1f} kWh, "
        f"gas {monthly['gas_therms'].sum():.1f} therms"
    )
    print(f"Weather file: {weather}")
    return monthly


if __name__ == "__main__":
    simulate("baseline", BASELINE_ACH, BASELINE_LIGHTS_W_M2)
