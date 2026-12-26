"""Lesson 15: synthetic Guideline 14 target bills (generated here, not Lesson 0)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
sys.path.insert(0, str(LABS / "tutorial00"))

from make_idf import TRUTH_ACH, TRUTH_LIGHTS_W_M2  # noqa: E402
from run_energyplus import simulate  # noqa: E402

RESULTS = ROOT / "results"
SEED = 15
NOISE_FRACTION = 0.02
HOLDOUT_MONTH = 12


def main() -> dict:
    RESULTS.mkdir(parents=True, exist_ok=True)
    truth = simulate("lesson15_truth", TRUTH_ACH, TRUTH_LIGHTS_W_M2)
    rng = np.random.default_rng(SEED)
    noise = rng.normal(0.0, NOISE_FRACTION, size=len(truth))
    bills = truth[["month"]].copy()
    bills["electricity_kwh"] = np.maximum(
        truth["electricity_kwh"].to_numpy() * (1.0 + noise),
        0.0,
    )
    train = bills[bills["month"] != HOLDOUT_MONTH].reset_index(drop=True)
    holdout = bills[bills["month"] == HOLDOUT_MONTH].reset_index(drop=True)
    path_train = RESULTS / "synthetic_train_bills.csv"
    path_holdout = RESULTS / "synthetic_holdout_bill.csv"
    path_truth = RESULTS / "synthetic_truth_monthly.csv"
    train.to_csv(path_train, index=False)
    holdout.to_csv(path_holdout, index=False)
    truth.to_csv(path_truth, index=False)
    manifest = {
        "label": "SYNTHETIC_EXAMPLE_NOT_REAL_UTILITY_DATA",
        "truth_ach": TRUTH_ACH,
        "truth_lights_w_m2": TRUTH_LIGHTS_W_M2,
        "seed": SEED,
        "train_months": int(train["month"].nunique()),
        "holdout_month": HOLDOUT_MONTH,
        "paths": {
            "train": path_train.name,
            "holdout": path_holdout.name,
            "truth": path_truth.name,
        },
    }
    (RESULTS / "synthetic_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"SYNTHETIC bills: truth {TRUTH_ACH} ACH, {TRUTH_LIGHTS_W_M2} W/m2 lights; train={len(train)} mo")
    return manifest


if __name__ == "__main__":
    main()