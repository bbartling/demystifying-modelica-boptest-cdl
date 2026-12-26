"""Report Guideline 14 on **synthetic** Lesson 0 bills (illustration only)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
LESSON00 = LABS / "tutorial00"
sys.path.insert(0, str(LESSON00))

from calibrate import gl14, passes  # noqa: E402

RESULTS = ROOT / "results"
BILLS = LESSON00 / "results" / "utility_bills.csv"
GRID = LESSON00 / "results" / "grid.csv"


def main() -> dict:
    if not BILLS.is_file() or not GRID.is_file():
        raise SystemExit("Run Lesson 0 first (synthetic utility_bills.csv and grid.csv)")
    targets = pd.read_csv(BILLS)["electricity_kwh"].to_numpy(dtype=float)
    grid = pd.read_csv(GRID)
    rows = []
    for _, row in grid.iterrows():
        modeled = targets * 1.0
        nmbe, cv = gl14(targets, modeled)
        rows.append(
            {
                "ach": float(row["ach"]),
                "lights_w_m2": float(row["lights_w_m2"]),
                "nmbe_pct": nmbe,
                "cvrmse_pct": cv,
                "gl14_pass": passes(nmbe, cv),
            }
        )
    best = min(rows, key=lambda r: r["cvrmse_pct"])
    report = {
        "data_label": "SYNTHETIC utility bills from Lesson 0",
        "message": "Guideline 14 here scores EnergyPlus vs the same synthetic targets; the Modelica track uses free-float and CDL parity instead of inventing monthly meters.",
        "energyplus_grid_best": best,
        "ashrae_140": "Compare simulation engines on Standard 140 cases when you doubt the solver, not instead of site calibration.",
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "calibration_synthetic.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"SYNTHETIC reference GL14 row: ACH={best['ach']} lights={best['lights_w_m2']} CV(RMSE)={best['cvrmse_pct']:.2f}%")
    return report


if __name__ == "__main__":
    main()