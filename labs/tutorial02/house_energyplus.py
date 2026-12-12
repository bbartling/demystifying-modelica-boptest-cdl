"""Run the Lesson 01 house free-floating in EnergyPlus and return hourly data.

Free-floating means no heating, cooling, lights or plugs: only Chicago weather
and the sun drive the room. Lessons 02 and 03 use this run as the reference
for their RC models. The house is built by labs/tutorial01/build_model.py
(variant "freefloat") from labs/house.json and run with the OpenStudio CLI.
"""
import sqlite3
import subprocess
import sys
from pathlib import Path

LESSON01 = Path(__file__).resolve().parent.parent / "tutorial01"
sys.path.insert(0, str(LESSON01))
from paths import epw_path, find_openstudio  # noqa: E402  (Lesson 01 helper)

ZONE = "ZONE ONE"


def run_freefloat(days, out_dir):
    """Build and run the free-floating house for January 1..days; return hourly rows."""
    out_dir = Path(out_dir)
    cli, epw = find_openstudio(), epw_path()
    subprocess.run([str(cli), "execute_python_script", "build_model.py", "freefloat", str(epw), str(out_dir), str(days)],
                   cwd=LESSON01, check=True)
    subprocess.run([str(cli), "run", "-w", str(out_dir / "freefloat.osw")], cwd=LESSON01, check=True)
    run = out_dir / "run"
    err = (run / "eplusout.err").read_text(errors="replace")
    if "Completed Successfully" not in err or "** Severe  **" in err:
        raise SystemExit(f"EnergyPlus reported a problem, see {run / 'eplusout.err'}")
    return read_hourly(run / "eplusout.sql")


def read_hourly(sql_path):
    query = """
        SELECT t.Month, t.Day, t.Hour, d.Name, d.KeyValue, r.Value
        FROM ReportData r
        JOIN ReportDataDictionary d ON r.ReportDataDictionaryIndex = d.ReportDataDictionaryIndex
        JOIN Time t ON r.TimeIndex = t.TimeIndex
        JOIN EnvironmentPeriods e ON t.EnvironmentPeriodIndex = e.EnvironmentPeriodIndex
        WHERE e.EnvironmentType = 3 AND d.ReportingFrequency = 'Hourly'
        ORDER BY t.TimeIndex
    """
    wanted = {("Site Outdoor Air Drybulb Temperature", "ENVIRONMENT"): "outdoor_C",
              ("Zone Mean Air Temperature", ZONE): "zone_C",
              ("Zone Mean Air Temperature", "ATTIC"): "attic_C",
              ("Enclosure Windows Total Transmitted Solar Radiation Rate", "ROOM"): "solar_W"}
    rows = {}
    with sqlite3.connect(sql_path) as con:
        for month, day, hour, name, key, value in con.execute(query):
            column = wanted.get((name, key.upper()))
            if column:
                stamp = f"{month:02d}/{day:02d} {hour:02d}:00"
                rows.setdefault(stamp, {"datetime": stamp})[column] = value
    hourly = list(rows.values())
    for i, row in enumerate(hourly):
        row["time"] = i * 3600
        missing = {"outdoor_C", "zone_C", "attic_C", "solar_W"} - set(row)
        if missing:
            raise RuntimeError(f"{row['datetime']} is missing {sorted(missing)} in {sql_path}")
    return hourly


def write_modelica_data(rows, path, package="WeatherData"):
    """Hourly interval-mean forcing and the first zone interval mean."""
    temps = ",\n    ".join(f"{r['outdoor_C']:.6f}" for r in rows)
    solar = ",\n    ".join(f"{r['solar_W']:.4f}" for r in rows)
    text = (f"package {package}\n  \"Generated from the free-floating Lesson 01 house; do not edit\"\n\n"
            f"  constant Integer N = {len(rows)};\n  constant Real dt = 3600;\n"
            f"  constant Real TInitialC = {rows[0]['zone_C']:.6f} \"First interval mean\";\n\n"
            f"  constant Real TOutdoorC[N] = {{\n    {temps}\n  }};\n\n"
            f"  constant Real QSolarW[N] = {{\n    {solar}\n  }};\n\nend {package};\n")
    Path(path).write_text(text, encoding="utf-8", newline="\n")
