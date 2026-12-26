"""Three-day January free-float: EnergyPlus vs Modelica Stage03 zone temperature."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
sys.path.insert(0, str(LABS / "tutorial00"))
sys.path.insert(0, str(ROOT))

from derive_parameters import main as write_params  # noqa: E402
from make_idf import write_idf  # noqa: E402
from omc_util import simulate  # noqa: E402
from run_energyplus import find_install, find_weather, weather_location  # noqa: E402

RESULTS = ROOT / "results"


def patch_idf_three_day_freefloat(text: str) -> str:
    text = text.replace(
        "RunPeriod,\n  Annual, 1, 1, , 12, 31, , Monday, Yes, Yes, No, Yes, Yes;",
        "RunPeriod,\n  JanFF, 1, 1, , 1, 3, , Monday, Yes, Yes, No, Yes, Yes;",
    )
  # Turn off zone HVAC at the thermostat; ideal HP stays but setpoints are extreme.
    text = text.replace("Schedule:Constant, HeatSetpoint, Temperature, 21;", "Schedule:Constant, HeatSetpoint, Temperature, 10;")
    text = text.replace("Schedule:Constant, CoolSetpoint, Temperature, 24;", "Schedule:Constant, CoolSetpoint, Temperature, 35;")
    return text


def run_energyplus_freefloat() -> list[float]:
    eplus_dir, exe = find_install()
    lat, lon, tz, elev = weather_location(eplus_dir)
    idf = RESULTS / "freefloat.idf"
    write_idf(idf, ach=0.4, lights_w_m2=8.0, version="26.1", latitude=lat, longitude=lon, timezone=tz, elevation=elev)
    idf.write_text(patch_idf_three_day_freefloat(idf.read_text(encoding="utf-8")), encoding="utf-8")
    out = RESULTS / "ep_freefloat"
    out.mkdir(parents=True, exist_ok=True)
    epw = find_weather(eplus_dir)
    subprocess.run([str(exe), "-w", str(epw), "-d", str(out), "-r", str(idf)], check=True, capture_output=True, text=True)
    import pandas as pd

    frame = pd.read_csv(out / "eplusout.csv")
    col = next(c for c in frame.columns if "Zone Mean Air Temperature" in c)
    return pd.to_numeric(frame[col], errors="coerce").dropna().to_numpy()[:72].tolist()


def run_modelica_freefloat() -> list[float]:
    rows = simulate("LittleHouse.Stage06_DetailedFreeFloat", stop=255600, intervals=71)
    key = next(
        k for k in rows[0]
        if k.endswith("TRoomSensor") or k.endswith("TRoom") or k.endswith(".TAir")
    )
    return [float(r[key]) - 273.15 for r in rows]


def main() -> dict:
    write_params()
    ep = run_energyplus_freefloat()
    mo = run_modelica_freefloat()
    n = min(len(ep), len(mo))
    ep_arr = np.asarray(ep[:n], dtype=float)
    mo_arr = np.asarray(mo[:n], dtype=float)
    report = {
        "label": "3-day January free float (synthetic compare, not Guideline 14)",
        "hours": n,
        "modelica_model": "LittleHouse.Stage06_DetailedFreeFloat",
        "temperature_bias_c": float(np.mean(mo_arr - ep_arr)),
        "temperature_rmse_c": float(np.sqrt(np.mean((mo_arr - ep_arr) ** 2))),
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "freefloat_compare.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Free float RMSE={report['temperature_rmse_c']:.2f} C over {n} hours")
    return report


if __name__ == "__main__":
    main()