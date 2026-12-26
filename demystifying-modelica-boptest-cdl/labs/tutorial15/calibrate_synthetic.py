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

from calibrate import gl14  # noqa: E402
from canonical_house_idf import BASELINE_ACH, BASELINE_LIGHTS_W_M2  # noqa: E402
from selection import best_pass_then_score  # noqa: E402

HOLDOUT = 12
NMBE_LIMIT = 10.0
CVRMSE_LIMIT = 30.0
ACH_GRID = (0.40, 0.80, 1.20)
LIGHTS_GRID = (8.0, 11.0, 14.0)


def passes_lesson15(nmbe: float, cvrmse: float) -> bool:
    return abs(nmbe) <= NMBE_LIMIT and cvrmse <= CVRMSE_LIMIT


def load_train_bills() -> np.ndarray:
    path = RESULTS / "synthetic_train_bills.csv"
    if not path.is_file():
        raise SystemExit("Run generate_synthetic_reference.py first")
    return pd.read_csv(path)["electricity_kwh"].to_numpy(dtype=float)


def ep_monthly(ach: float, lights: float) -> pd.DataFrame:
    from ep_annual import run_case  # noqa: WPS433

    monthly, _ = run_case(f"cal_ach{ach}_lights{lights}", ach, lights)
    return monthly


def modelica_monthly(ua_scale: float, gain_scale: float) -> pd.DataFrame:
    import modelica_monthly  # noqa: WPS433

    fast = os.environ.get("LESSON15_FAST_CALIBRATION", "0") == "1"
    intervals = 2 if fast else 4
    period_days = 120 if fast else 365
    return modelica_monthly.simulate_monthly(
        ua_scale=ua_scale,
        gain_scale=gain_scale,
        intervals_per_day=intervals,
        period_days=period_days,
    )


def holdout_zone_rmse_c(series_c: pd.Series) -> float:
    truth = pd.read_csv(RESULTS / "synthetic_holdout_zone_c.csv")["zone_c"]
    n = min(len(series_c), len(truth))
    if n < 24:
        raise RuntimeError("Holdout zone series too short for RMSE")
    err = series_c.iloc[:n].to_numpy(dtype=float) - truth.iloc[:n].to_numpy(dtype=float)
    return float(np.sqrt(np.mean(err**2)))


def ep_december_zone_c(ach: float, lights: float) -> pd.Series:
    from ep_annual import december_zone_series, run_case  # noqa: WPS433

    _, csv_path = run_case(f"holdout_ep_ach{ach}_lights{lights}", ach, lights)
    return december_zone_series(csv_path)


def modelica_december_zone_c(ua_scale: float, gain_scale: float) -> pd.Series:
    import modelica_monthly  # noqa: WPS433
    from omc_util import simulate  # noqa: WPS433

    dec = next(b for b in modelica_monthly.month_bounds() if b[0] == HOLDOUT)
    fast = os.environ.get("LESSON15_FAST_CALIBRATION", "0") == "1"
    intervals = 24 if fast else 24
    rows = simulate(
        "LittleHouse.Stage06_ModelicaOnly",
        start=dec[1],
        stop=dec[2],
        intervals=intervals * 31,
        parameters={"plant.uaScale": ua_scale, "plant.internalGainScale": gain_scale},
    )
    t_key = next(c for c in rows[0] if c.endswith("TRoomSensor") or "heaPorAir" in c)
    return pd.Series([float(r[t_key]) - 273.15 for r in rows])


def search_ep(targets: np.ndarray) -> tuple[dict, pd.DataFrame]:
    grid_rows = []
    monthly_by_key: dict[tuple[float, float], pd.DataFrame] = {}
    for ach in ACH_GRID:
        for lights in LIGHTS_GRID:
            monthly = ep_monthly(ach, lights)
            modeled = monthly["electricity_kwh"].iloc[: len(targets)].to_numpy(dtype=float)
            nmbe, cvrmse = gl14(targets, modeled)
            grid_rows.append(
                {
                    "ach": ach,
                    "lights_w_m2": lights,
                    "nmbe_pct": nmbe,
                    "cvrmse_pct": cvrmse,
                    "meets_gl14_monthly": passes_lesson15(nmbe, cvrmse),
                    "score": abs(nmbe) + cvrmse,
                }
            )
            monthly_by_key[(ach, lights)] = monthly
    grid = pd.DataFrame(grid_rows)
    grid.to_csv(RESULTS / "ep_calibration_grid.csv", index=False)
    best = best_pass_then_score(grid)
    ach = float(best["ach"])
    lights = float(best["lights_w_m2"])
    return {"ach": ach, "lights_w_m2": lights, **best.to_dict()}, monthly_by_key[(ach, lights)]


def main() -> dict:
    RESULTS.mkdir(parents=True, exist_ok=True)
    if not (RESULTS / "synthetic_manifest.json").is_file():
        import generate_synthetic_reference  # noqa: WPS433

        generate_synthetic_reference.main()
    targets = load_train_bills()
    fast = os.environ.get("LESSON15_FAST_CALIBRATION", "0") == "1"
    modelica_months = 4 if fast else len(targets)
    targets_mo = targets[:modelica_months]

    ep_before = ep_monthly(BASELINE_ACH, BASELINE_LIGHTS_W_M2)
    mo_before = modelica_monthly(1.0, 1.0)
    nmbe_ep_b, cv_ep_b = gl14(targets, ep_before["electricity_kwh"].iloc[: len(targets)].to_numpy())
    nmbe_mo_b, cv_mo_b = gl14(
        targets_mo, mo_before["electricity_kwh"].iloc[:modelica_months].to_numpy()
    )

    ep_best, ep_after_frame = search_ep(targets)
    nmbe_ep_a, cv_ep_a = gl14(
        targets, ep_after_frame["electricity_kwh"].iloc[: len(targets)].to_numpy()
    )

    best_pass_score = float("inf")
    best_any_score = float("inf")
    mo_after_frame = mo_before
    best_params = (1.0, 1.0)
    ua_grid = (0.75, 0.85, 0.95, 1.0, 1.05, 1.15, 1.25)
    gain_grid = (0.75, 0.85, 0.95, 1.0, 1.05, 1.15, 1.25)
    for ua in ua_grid:
        for gain in gain_grid:
            trial = modelica_monthly(ua, gain)
            modeled = trial["electricity_kwh"].iloc[:modelica_months].to_numpy()
            nmbe, cv = gl14(targets_mo, modeled)
            score = abs(nmbe) + cv
            if passes_lesson15(nmbe, cv) and score < best_pass_score:
                best_pass_score = score
                mo_after_frame = trial
                best_params = (ua, gain)
            elif score < best_any_score:
                best_any_score = score
                if best_pass_score == float("inf"):
                    mo_after_frame = trial
                    best_params = (ua, gain)
    nmbe_mo_a, cv_mo_a = gl14(
        targets_mo, mo_after_frame["electricity_kwh"].iloc[:modelica_months].to_numpy()
    )

    ep_holdout_rmse = holdout_zone_rmse_c(
        ep_december_zone_c(ep_best["ach"], ep_best["lights_w_m2"])
    )
    mo_holdout_rmse = holdout_zone_rmse_c(
        modelica_december_zone_c(best_params[0], best_params[1])
    )

    report = {
        "data_label": "SYNTHETIC_TRAIN_BILLS_Lesson15_generated",
        "holdout_month": HOLDOUT,
        "gl14_thresholds": {
            "monthly_nmbe_pct": NMBE_LIMIT,
            "monthly_cvrmse_pct": CVRMSE_LIMIT,
            "hourly_cvrmse_pct": CVRMSE_LIMIT,
            "note": "Lesson 15 monthly targets use 10% NMBE and 30% CV(RMSE); holdout scored on December zone temperature RMSE (C).",
        },
        "energyplus": {
            "before": {
                "ach": BASELINE_ACH,
                "lights_w_m2": BASELINE_LIGHTS_W_M2,
                "nmbe_pct": nmbe_ep_b,
                "cvrmse_pct": cv_ep_b,
                "gl14_pass": passes_lesson15(nmbe_ep_b, cv_ep_b),
            },
            "after": {
                "ach": ep_best["ach"],
                "lights_w_m2": ep_best["lights_w_m2"],
                "nmbe_pct": nmbe_ep_a,
                "cvrmse_pct": cv_ep_a,
                "gl14_pass": passes_lesson15(nmbe_ep_a, cv_ep_a),
                "selected_from_grid": True,
            },
            "holdout_zone_rmse_c": ep_holdout_rmse,
        },
        "modelica_stage06": {
            "period_days": 120 if fast else 365,
            "train_months_scored": int(modelica_months),
            "before": {"ua_scale": 1.0, "gain_scale": 1.0, "nmbe_pct": nmbe_mo_b, "cvrmse_pct": cv_mo_b},
            "after": {
                "ua_scale": best_params[0],
                "gain_scale": best_params[1],
                "nmbe_pct": nmbe_mo_a,
                "cvrmse_pct": cv_mo_a,
                "gl14_pass": passes_lesson15(nmbe_mo_a, cv_mo_a),
                "selected_from_grid": True,
            },
            "holdout_zone_rmse_c": mo_holdout_rmse,
        },
        "fast_calibration": fast,
    }
    (RESULTS / "calibration_synthetic.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        f"GL14 EP before CV={cv_ep_b:.1f}% after CV={cv_ep_a:.1f}% | "
        f"Modelica before CV={cv_mo_b:.1f}% after CV={cv_mo_a:.1f}% | "
        f"holdout zone RMSE EP={ep_holdout_rmse:.2f} C Modelica={mo_holdout_rmse:.2f} C"
    )
    if not passes_lesson15(nmbe_ep_a, cv_ep_a) or not passes_lesson15(nmbe_mo_a, cv_mo_a):
        raise SystemExit("FAIL: Guideline 14 monthly limits not met after calibration")
    return report


if __name__ == "__main__":
    main()