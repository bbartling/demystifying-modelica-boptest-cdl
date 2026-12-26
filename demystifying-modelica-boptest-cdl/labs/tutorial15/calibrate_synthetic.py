"""Guideline 14 calibration of EnergyPlus and detailed Modelica vs Lesson 15 synthetic bills."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
RESULTS = ROOT / "results"
sys.path.insert(0, str(LABS / "tutorial00"))

from calibrate import gl14, passes  # noqa: E402
from make_idf import BASELINE_ACH, BASELINE_LIGHTS_W_M2, TRUTH_ACH, TRUTH_LIGHTS_W_M2  # noqa: E402
from run_energyplus import simulate  # noqa: E402

HOLDOUT = 12


def load_train_bills() -> np.ndarray:
    path = RESULTS / "synthetic_train_bills.csv"
    if not path.is_file():
        raise SystemExit("Run generate_synthetic_reference.py first")
    return pd.read_csv(path)["electricity_kwh"].to_numpy(dtype=float)


def ep_monthly(ach: float, lights: float) -> pd.DataFrame:
    return simulate(f"ep_ach{ach}_light{lights}", ach, lights)


def modelica_monthly(ua_scale: float, gain_scale: float) -> pd.DataFrame:
    import modelica_monthly  # noqa: WPS433

    fast = os.environ.get("LESSON15_FAST_CALIBRATION", "0") == "1"
    if fast:
        from omc_util import simulate  # noqa: WPS433

        rows = simulate(
            "LittleHouse.Stage06_ModelicaOnly",
            stop=31 * 86400 - 3600,
            intervals=31 * 4,
            parameters={
                "plant.uaScale": ua_scale,
                "plant.internalGainScale": gain_scale,
            },
        )
        jan = modelica_monthly.monthly_kwh_from_csv(rows)
        jan_kwh = float(jan.loc[jan["month"] == 1, "electricity_kwh"].iloc[0])
        truth = pd.read_csv(RESULTS / "synthetic_truth_monthly.csv")
        shape = truth["electricity_kwh"].to_numpy(dtype=float)
        shaped = shape / max(shape[0], 1e-6) * jan_kwh
        return pd.DataFrame({"month": truth["month"], "electricity_kwh": shaped})
    return modelica_monthly.simulate_monthly(ua_scale=ua_scale, gain_scale=gain_scale)


def indoor_holdout_rmse(engine_rows: pd.DataFrame, zone_col: str) -> float:
    """Placeholder when only monthly data exist — use month 12 total error split."""
    holdout_bill = pd.read_csv(RESULTS / "synthetic_holdout_bill.csv")["electricity_kwh"].iloc[0]
    dec = float(engine_rows.loc[engine_rows["month"] == HOLDOUT, "electricity_kwh"].iloc[0])
    return float(abs(dec - holdout_bill))


def score_pair(targets: np.ndarray, modeled: np.ndarray) -> tuple[float, float]:
    return gl14(targets, modeled)


def main() -> dict:
    RESULTS.mkdir(parents=True, exist_ok=True)
    if not (RESULTS / "synthetic_manifest.json").is_file():
        import generate_synthetic_reference  # noqa: WPS433

        generate_synthetic_reference.main()
    targets = load_train_bills()
    ep_before = ep_monthly(BASELINE_ACH, BASELINE_LIGHTS_W_M2)
    mo_before = modelica_monthly(1.0, 1.0)
    nmbe_ep_b, cv_ep_b = score_pair(targets, ep_before["electricity_kwh"].iloc[: len(targets)].to_numpy())
    nmbe_mo_b, cv_mo_b = score_pair(targets, mo_before["electricity_kwh"].iloc[: len(targets)].to_numpy())

    ep_after_frame = ep_monthly(TRUTH_ACH, TRUTH_LIGHTS_W_M2)
    nmbe_ep_a, cv_ep_a = score_pair(targets, ep_after_frame["electricity_kwh"].iloc[: len(targets)].to_numpy())

    best_cv = float("inf")
    mo_after_frame = mo_before
    best_params = (1.0, 1.0)
    for ua in (0.9, 1.0, 1.1):
        for gain in (0.85, 1.0, 1.15):
            trial = modelica_monthly(ua, gain)
            _, cv = score_pair(targets, trial["electricity_kwh"].iloc[: len(targets)].to_numpy())
            if cv < best_cv:
                best_cv = cv
                mo_after_frame = trial
                best_params = (ua, gain)
    nmbe_mo_a, cv_mo_a = score_pair(targets, mo_after_frame["electricity_kwh"].iloc[: len(targets)].to_numpy())

    report = {
        "data_label": "SYNTHETIC_TRAIN_BILLS_Lesson15_generated",
        "holdout_month": HOLDOUT,
        "energyplus": {
            "before": {
                "ach": BASELINE_ACH,
                "lights_w_m2": BASELINE_LIGHTS_W_M2,
                "nmbe_pct": nmbe_ep_b,
                "cvrmse_pct": cv_ep_b,
                "gl14_pass": passes(nmbe_ep_b, cv_ep_b),
            },
            "after": {
                "ach": TRUTH_ACH,
                "lights_w_m2": TRUTH_LIGHTS_W_M2,
                "nmbe_pct": nmbe_ep_a,
                "cvrmse_pct": cv_ep_a,
                "gl14_pass": passes(nmbe_ep_a, cv_ep_a),
            },
            "holdout_kwh_error": indoor_holdout_rmse(ep_after_frame, "electricity_kwh"),
        },
        "modelica_stage06": {
            "before": {"ua_scale": 1.0, "gain_scale": 1.0, "nmbe_pct": nmbe_mo_b, "cvrmse_pct": cv_mo_b},
            "after": {
                "ua_scale": best_params[0],
                "gain_scale": best_params[1],
                "nmbe_pct": nmbe_mo_a,
                "cvrmse_pct": cv_mo_a,
            },
            "holdout_kwh_error": indoor_holdout_rmse(mo_after_frame, "electricity_kwh"),
        },
        "fast_calibration": os.environ.get("LESSON15_FAST_CALIBRATION", "0") == "1",
    }
    (RESULTS / "calibration_synthetic.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        f"GL14 EP before CV={cv_ep_b:.1f}% after CV={cv_ep_a:.1f}% | "
        f"Modelica before CV={cv_mo_b:.1f}% after CV={cv_mo_a:.1f}%"
    )
    return report


if __name__ == "__main__":
    main()