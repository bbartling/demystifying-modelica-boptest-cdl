"""Annual EnergyPlus runs for Lesson 15 (course house IDF + facility electricity)."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results" / "ep_annual"


def _lesson00():
    sys.path.insert(0, str(ROOT.parent / "tutorial00"))
    from run_energyplus import find_install, find_weather, monthly_from_hourly  # noqa: WPS433

    return find_install, find_weather, monthly_from_hourly


def run_case(tag: str, ach: float, lights_w_m2: float) -> tuple[pd.DataFrame, Path]:
    """Run one annual case; return monthly kWh and path to hourly CSV."""
    from house_idf import write_controlled_idf  # noqa: WPS433

    find_install, find_weather, monthly_from_hourly = _lesson00()
    eplus, exe = find_install()
    epw = find_weather(eplus)
    work = RESULTS / tag
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    idf = write_controlled_idf(ach=ach, lights_w_m2=lights_w_m2, out=work / "house.idf")
    subprocess.run([str(exe), "-w", str(epw), "-d", str(work), "-r", str(idf)], check=True)
    csv_path = work / "eplusout.csv"
    if not csv_path.is_file():
        raise RuntimeError(f"EnergyPlus did not produce {csv_path}")
    monthly = monthly_from_hourly(csv_path)
    monthly.insert(0, "tag", tag)
    monthly.insert(1, "ach", ach)
    monthly.insert(2, "lights_w_m2", lights_w_m2)
    return monthly, csv_path


def december_zone_series(csv_path: Path) -> pd.Series:
    from ep_zone import zone_mean_air_column  # noqa: WPS433

    frame = pd.read_csv(csv_path, encoding="utf-8")
    temp_col = zone_mean_air_column(list(frame.columns))
    from ep_csv_time import parse_eplus_datetime  # noqa: WPS433

    parsed = parse_eplus_datetime(frame["Date/Time"])
    if parsed.isna().any():
        bad = int(parsed.isna().sum())
        raise RuntimeError(f"Invalid timestamps in {csv_path} ({bad} rows)")
    mask = parsed.dt.month == 12
    temps = pd.to_numeric(frame.loc[mask, temp_col], errors="coerce").dropna()
    if temps.empty:
        raise RuntimeError(f"No December zone temperatures in {csv_path}")
    return temps.reset_index(drop=True)