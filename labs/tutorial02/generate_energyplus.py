"""Run the Lesson 01 house free-floating for the first Chicago week of January.

Writes energyplus/weather.csv (the EnergyPlus reference) and WeatherData.mo
(hourly outdoor temperature and window solar gain for RoomWeather.mo).
"""
import csv
from pathlib import Path

from house_energyplus import run_freefloat, write_modelica_data

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "energyplus"
DAYS = 7

rows = run_freefloat(DAYS, WORK / "house")
if len(rows) != DAYS * 24:
    raise RuntimeError(f"Expected {DAYS * 24} hourly records, got {len(rows)}")

columns = ["time", "datetime", "outdoor_C", "zone_C", "attic_C", "solar_W"]
with (WORK / "weather.csv").open("w", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
write_modelica_data(rows, ROOT / "WeatherData.mo")


def span(column):
    values = [r[column] for r in rows]
    return f"{min(values):.2f} to {max(values):.2f}"


print("\n" + "=" * 60)
print("ENERGYPLUS FREE-FLOATING HOUSE COMPLETE")
print("=" * 60)
print(f"Hourly samples: {len(rows)}")
print(f"Outdoor: {span('outdoor_C')} C")
print(f"Room:    {span('zone_C')} C")
print(f"Attic:   {span('attic_C')} C")
print(f"Window sun: {span('solar_W')} W, mean {sum(r['solar_W'] for r in rows) / len(rows):.1f} W")
print(f"Clean CSV: {WORK / 'weather.csv'}")
print(f"Modelica data: {ROOT / 'WeatherData.mo'}")
