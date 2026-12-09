"""Run the Lesson 01 house free-floating in EnergyPlus for 14 Chicago days.

Week 1 (Jan 1-7) calibrates tau; week 2 (Jan 8-14) is held out for validation.
Writes data/weather.csv, data/WeatherData.mo (hourly outdoor temperature and
window sun) and the house physics from Lesson 02 (data/house_rc.json and
data/HouseData.mo). Hourly EnergyPlus averages are treated as interpolated
boundary samples for this introductory exercise.
"""
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
WORK = ROOT / "energyplus"
DAYS = 14
sys.path.insert(0, str(ROOT.parent / "tutorial02"))
from house_energyplus import run_freefloat, write_modelica_data  # noqa: E402  (Lesson 02 helpers)
from house_rc import write_outputs  # noqa: E402


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    rc = write_outputs(DATA)
    print(f"House physics: UA = {rc['UA_W_per_K']:.2f} W/K, C = {rc['C_J_per_K']:,.0f} J/K, "
          f"tau = {rc['tau_s']:,.0f} s ({rc['tau_h']:.2f} h)")
    rows = run_freefloat(DAYS, WORK / "house")
    if len(rows) != DAYS * 24:
        raise RuntimeError(f"Expected {DAYS * 24} hourly records; got {len(rows)}")
    with (DATA / "weather.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["time", "datetime", "outdoor_C", "zone_C", "solar_W", "dataset"])
        for i, row in enumerate(rows):
            writer.writerow([row["time"], row["datetime"], row["outdoor_C"], row["zone_C"], row["solar_W"],
                             "calibration" if i < 168 else "validation"])
    write_modelica_data(rows, DATA / "WeatherData.mo")
    outdoor = [r["outdoor_C"] for r in rows]
    zone = [r["zone_C"] for r in rows]
    print(f"PASS: Generated {len(rows)} hourly records")
    print(f"Outdoor range: {min(outdoor):.2f} to {max(outdoor):.2f} C")
    print(f"Room range: {min(zone):.2f} to {max(zone):.2f} C")


if __name__ == "__main__":
    main()
