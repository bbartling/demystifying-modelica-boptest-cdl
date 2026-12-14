"""Find EnergyPlus, run one annual IDF, and return 12 monthly fuel totals.

The preferred weather filename is specified in labs/house.json. If that exact
file is missing, fail instead of silently simulating another climate.
"""
import os
import subprocess
from pathlib import Path

import pandas as pd

from energyplus_paths import energyplus_exe, find_energyplus_dir
from make_idf import BASELINE_ACH, BASELINE_LIGHTS_W_M2, HOUSE, write_idf

ROOT = Path(__file__).resolve().parent
J_PER_KWH = 3.6e6
J_PER_THERM = 105505585.262  # 100,000 Btu
PREFERRED_EPW = HOUSE["weather_file"]


def find_install():
    eplus = find_energyplus_dir()
    return eplus, energyplus_exe(eplus)


def find_weather(eplus_dir):
    weather_dir = Path(eplus_dir) / "WeatherData"
    preferred = weather_dir / PREFERRED_EPW
    if preferred.is_file():
        return preferred
    raise FileNotFoundError(
        f"Required course weather file not found: {preferred}. "
        "Install the file named by labs/house.json or update that setting deliberately."
    )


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


# Comfort band for the Guideline 36 control step (occupied-ish, C).
COMFORT_LOW_C = 20.0
COMFORT_HIGH_C = 26.0
THERM_TO_KWH = J_PER_THERM / J_PER_KWH


def monthly_from_hourly(csv_path):
    frame = pd.read_csv(csv_path)
    electric_col = next((col for col in frame.columns if "Electricity:Facility" in col), None)
    gas_col = next((col for col in frame.columns if "NaturalGas:Facility" in col), None)
    if electric_col is None or gas_col is None:
        raise RuntimeError(f"EnergyPlus CSV is missing required facility meters: {csv_path}")
    values = frame[[electric_col, gas_col]].apply(pd.to_numeric, errors="coerce")
    if values.empty or values.isna().any().any() or values.isin([float("inf"), float("-inf")]).any().any():
        raise RuntimeError(f"EnergyPlus CSV has missing or invalid facility meter values: {csv_path}")
    parsed_month = frame["Date/Time"].astype(str).str.extract(r"(\d+)\s*/")[0]
    if parsed_month.isna().any():
        raise RuntimeError(f"EnergyPlus CSV has invalid timestamps: {csv_path}")
    month = parsed_month.astype(int)
    if not month.between(1, 12).all():
        raise RuntimeError(f"EnergyPlus CSV has invalid months: {csv_path}")
    # This model uses a non-leap calendar with hourly interval ends 01:00 through 24:00.
    stamps = frame["Date/Time"].str.strip().str.replace(r"\s+", " ", regex=True)
    expected = [f"{day:%m/%d} {hour:02d}:00:00"
                for day in pd.date_range("2001-01-01", periods=365) for hour in range(1, 25)]
    if stamps.tolist() != expected:
        raise RuntimeError(f"Expected 8760 consecutive hourly meter timestamps: {csv_path}")
    grouped = values.groupby(month).sum()
    if list(grouped.index) != list(range(1, 13)):
        raise RuntimeError(f"Expected 12 months, got {list(grouped.index)}")
    return pd.DataFrame({
        "month": list(range(1, 13)),
        "electricity_kwh": grouped[electric_col].to_numpy() / J_PER_KWH,
        "gas_therms": grouped[gas_col].to_numpy() / J_PER_THERM,
    })


def comfort_hours_from_csv(csv_path, low_c=COMFORT_LOW_C, high_c=COMFORT_HIGH_C):
    """Count hourly samples with zone mean air temp outside [low_c, high_c]."""
    frame = pd.read_csv(csv_path)
    temp_col = next(
        (col for col in frame.columns if "Zone Mean Air Temperature" in col),
        None,
    )
    if temp_col is None:
        raise RuntimeError(f"EnergyPlus CSV is missing Zone Mean Air Temperature: {csv_path}")
    temps = pd.to_numeric(frame[temp_col], errors="coerce").dropna()
    if len(temps) != len(frame) or temps.empty or temps.isin([float("inf"), float("-inf")]).any():
        raise RuntimeError(f"EnergyPlus CSV has missing or invalid zone temperatures: {csv_path}")
    outside = (temps < float(low_c)) | (temps > float(high_c))
    return float(outside.sum())


def site_energy_kwh_eq(electricity_kwh, gas_therms):
    """Rough site energy in kWh-equivalent (elec + gas therms converted)."""
    return float(electricity_kwh) + float(gas_therms) * THERM_TO_KWH


def simulate(
    tag,
    ach,
    lights_w_m2,
    *,
    heat_setpoint_c=None,
    cool_setpoint_c=None,
    heat_sat_c=None,
    cool_sat_c=None,
    return_comfort=False,
):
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
        heat_setpoint_c=heat_setpoint_c,
        cool_setpoint_c=cool_setpoint_c,
        heat_sat_c=heat_sat_c,
        cool_sat_c=cool_sat_c,
    )
    command = [str(exe), "-w", str(weather), "-d", str(output), "-r", str(idf)]
    quiet = os.environ.get("LESSON00_VERBOSE_EP", "").strip().lower() not in ("1", "true", "yes")
    if quiet:
        print(f"Running EnergyPlus case {tag} ({ach:.3f} ACH, {lights_w_m2:.2f} W/m2)…", flush=True)
    else:
        print("Running:", " ".join(command), flush=True)
    (output / "eplusout.csv").unlink(missing_ok=True)
    completed = subprocess.run(
        command,
        stdout=None if not quiet else subprocess.DEVNULL,
        stderr=None if not quiet else subprocess.DEVNULL,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"EnergyPlus failed for {tag}. See {output / 'eplusout.err'}")
    csv_path = output / "eplusout.csv"
    monthly = monthly_from_hourly(csv_path)
    monthly.insert(0, "tag", tag)
    monthly.insert(1, "ach", ach)
    monthly.insert(2, "lights_w_m2", lights_w_m2)
    print(
        f"{tag}: annual electricity {monthly['electricity_kwh'].sum():.1f} kWh, "
        f"gas {monthly['gas_therms'].sum():.1f} therms",
        flush=True,
    )
    if not quiet:
        print(f"Weather file: {weather}", flush=True)
    if return_comfort:
        hours = comfort_hours_from_csv(csv_path)
        print(f"{tag}: comfort hours outside [{COMFORT_LOW_C:g}, {COMFORT_HIGH_C:g}] C: {hours:.0f}")
        return monthly, hours
    return monthly


if __name__ == "__main__":
    simulate("baseline", BASELINE_ACH, BASELINE_LIGHTS_W_M2)
