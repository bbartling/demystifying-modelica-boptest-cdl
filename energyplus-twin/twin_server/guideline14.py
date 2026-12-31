"""Write model/house.idf and its score data/guideline14.json from a finished Lesson 0 run (labs/tutorial00/run_all.py). Needs EnergyPlus 26.1.

It repeats the winning 365-day run, checks that the monthly numbers are the ones Lesson 0 scored, and runs the same
year once more with the one-minute steps of the live twin.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from . import model

import sys

sys.path.insert(0, str(model.COURSE_LABS / "tutorial00"))
RESULTS = model.COURSE_LABS / "tutorial00" / "results"
END_USES = {"heating_kwh": "Heating:Electricity", "cooling_kwh": "Cooling:Electricity", "fans_kwh": "Fans:Electricity"}


def annual(idf: str, root: Path):
    """Monthly kWh of one 365-day run."""
    import pandas as pd
    from run_energyplus import J_PER_KWH, energyplus_exe, monthly_from_hourly

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "house.idf"
        path.write_text(idf, encoding="utf-8", newline="\n")
        subprocess.run([str(energyplus_exe(root)), "-w", str(model.weather_file(root)), "-d", tmp, "-r", str(path)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        csv = Path(tmp) / "eplusout.csv"
        monthly = monthly_from_hourly(csv)
        hourly = pd.read_csv(csv)
    month = hourly["Date/Time"].str.extract(r"(\d+)\s*/")[0].astype(int)
    for name, meter in END_USES.items():
        column = next(c for c in hourly.columns if meter in c)
        monthly[name] = (hourly[column].groupby(month).sum() / J_PER_KWH).to_numpy()
    return monthly


def main() -> None:
    import pandas as pd
    from calibrate import gl14, passes
    from make_idf import HOUSE, write_idf
    from run_energyplus import energyplus_version, find_install

    from .eplus_adapter import EnergyPlusAdapter
    from .score import weather_identity

    root = Path(find_install()[0])
    best = json.loads((RESULTS / "best_model.json").read_text(encoding="utf-8"))
    bills = pd.read_csv(RESULTS / "utility_bills.csv")["electricity_kwh"].to_numpy()
    lesson0 = pd.read_csv(RESULTS / "monthly_fuel_comparison.csv")
    inputs = {k: best[k] for k in ("infiltration_ach", "lighting_w_per_m2")}
    epw = root / "WeatherData" / HOUSE["weather_file"]
    model.IDF.parent.mkdir(exist_ok=True)
    write_idf(model.IDF, inputs["infiltration_ach"], inputs["lighting_w_per_m2"], energyplus_version(), *model.location(epw))
    idf = model.IDF.read_text(encoding="utf-8")
    year, minute = annual(idf, root), annual(model.one_minute(idf), root)
    column = "scipy_kwh" if best["method"].startswith("SciPy") else "grid_kwh"
    if (year["electricity_kwh"] - lesson0[column]).abs().max() > 0.01:
        raise SystemExit("FAIL: the repeated run does not match the Lesson 0 table; run Lesson 0 again")

    def score(modeled) -> dict:
        nmbe, cv = gl14(bills, modeled)
        return {"nmbe_pct": round(nmbe, 4), "cvrmse_pct": round(cv, 4), "pass": bool(passes(nmbe, cv))}

    build = EnergyPlusAdapter(root).build()
    r = lambda x: round(float(x), 2)
    out = {
        "standard": "ASHRAE Guideline 14-2014 limits, p = 1",
        "simulated_days": 365,
        "target": {"kind": "synthetic", "note": "Lesson 0 example bills: a reference model with 2 % noise. Not a real building."},
        "model": {
            "name": "Lesson 0 little house, calibrated", "engine": "energyplus", "engine_version": energyplus_version(),
            "engine_full_version": build["version"], "engine_build": build["build"],
            "weather_file": HOUSE["weather_file"], "weather_identity": weather_identity(epw.read_bytes()), "method": best["method"], "energyplus_runs": best["n_runs"], "inputs": inputs,
            "heating_setpoint_c": HOUSE["heating_setpoint_c"], "cooling_setpoint_c": HOUSE["cooling_setpoint_c"],
            "idf_sha256": model.sha256(idf),
        },
        "monthly": {"limits": {"nmbe_pct": 5.0, "cvrmse_pct": 15.0}, "scored": True, **score(year["electricity_kwh"])},
        "hourly": {"limits": {"nmbe_pct": 10.0, "cvrmse_pct": 30.0}, "scored": False, "pass": None,
                   "note": "Lesson 0 has monthly bills only, so there is no hourly target to score."},
        "baseline": score(lesson0["baseline_kwh"]),
        "live_step_check": {"step_s": 60, **score(minute["electricity_kwh"]), "annual_kwh": r(minute["electricity_kwh"].sum())},
        "live_run_control_changes": model.RUN_CONTROL_CHANGES,
        "fuel": {"electricity": True, "gas": False},
        "annual": {"bill_kwh": r(bills.sum()), "model_kwh": r(year["electricity_kwh"].sum()), **{k: r(year[k].sum()) for k in END_USES}},
        "months": [{"month": i + 1, "bill_kwh": r(bills[i]), "model_kwh": r(year["electricity_kwh"][i]),
                    "baseline_kwh": r(lesson0["baseline_kwh"][i]), "error_pct": round(100 * float(year["electricity_kwh"][i] / bills[i] - 1), 2),
                    **{k: r(year[k][i]) for k in END_USES}} for i in range(12)],
    }
    model.CALIBRATION.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"PASS: wrote {model.CALIBRATION}")


if __name__ == "__main__":
    main()
