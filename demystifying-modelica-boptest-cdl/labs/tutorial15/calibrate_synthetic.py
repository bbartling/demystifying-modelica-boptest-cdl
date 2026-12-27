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
# Deliberately exclude house.json truth (0.4 ACH, 8 W/m2) — see synthetic_manifest reference_mode.
ACH_GRID = (0.35, 0.55, 0.75, 0.95, 1.15)
LIGHTS_GRID = (6.0, 9.0, 11.0, 13.0, 15.0)
HOLDOUT_KWH_PCT_LIMIT = 25.0


def calibration_fast_mode() -> bool:
    """Default tutorial calibration is fast; set LESSON15_FULL_CALIBRATION=1 for the full grid."""
    if os.environ.get("LESSON15_FULL_CALIBRATION", "0") == "1":
        return False
    if os.environ.get("LESSON15_FAST_CALIBRATION", "0") == "1":
        return True
    return True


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


def fetch_modelica_monthly(ua_scale: float, gain_scale: float) -> pd.DataFrame:
    import modelica_monthly as mo_lib  # noqa: WPS433

    fast = calibration_fast_mode()
    intervals = 1 if fast else 2
    period_days = 90 if fast else 365
    return mo_lib.simulate_monthly(
        ua_scale=ua_scale,
        gain_scale=gain_scale,
        intervals_per_day=intervals,
        period_days=period_days,
    )


def holdout_zone_rmse_c(model: pd.DataFrame) -> float:
    truth_path = RESULTS / "synthetic_holdout_zone_c.csv"
    truth = pd.read_csv(truth_path, encoding="utf-8")
    if "time_s" not in truth.columns:
        if len(model) != len(truth):
            raise RuntimeError("Holdout zone truth has no time_s; cannot align with Modelica samples")
        err = model["zone_c"].to_numpy(dtype=float) - truth["zone_c"].to_numpy(dtype=float)
        return float(np.sqrt(np.mean(err**2)))
    merged = pd.merge_asof(
        truth.sort_values("time_s"),
        model.sort_values("time_s"),
        on="time_s",
        direction="nearest",
        tolerance=1800.0,
    ).dropna(subset=["zone_c_x", "zone_c_y"])
    if len(merged) < 24:
        raise RuntimeError(f"Holdout zone alignment too short: {len(merged)} rows")
    err = merged["zone_c_y"].to_numpy(dtype=float) - merged["zone_c_x"].to_numpy(dtype=float)
    return float(np.sqrt(np.mean(err**2)))


def ep_december_zone_c(ach: float, lights: float) -> pd.DataFrame:
    from ep_annual import december_zone_frame, run_case  # noqa: WPS433

    _, csv_path = run_case(f"holdout_ep_ach{ach}_lights{lights}", ach, lights)
    return december_zone_frame(csv_path)


def fetch_modelica_annual_rows(
    ua_scale: float,
    gain_scale: float,
    *,
    period_days: int = 365,
) -> list[dict[str, str]]:
    import modelica_monthly as mo_lib  # noqa: WPS433

    fast = calibration_fast_mode()
    return mo_lib.simulate_annual_rows(
        ua_scale=ua_scale,
        gain_scale=gain_scale,
        period_days=period_days,
        intervals_per_day=1 if fast else 2,
    )


def december_zone_from_annual(rows: list[dict[str, str]]) -> pd.DataFrame:
    import modelica_monthly as mo_lib  # noqa: WPS433

    return mo_lib.december_zone_frame(rows)


def december_kwh_from_monthly(monthly: pd.DataFrame) -> float:
    row = monthly.loc[monthly["month"] == HOLDOUT]
    if row.empty:
        raise RuntimeError("December month missing from Modelica monthly frame")
    return float(row["electricity_kwh"].iloc[0])


def search_ep(targets: np.ndarray) -> tuple[dict, pd.DataFrame]:
    grid_rows = []
    monthly_by_key: dict[tuple[float, float], pd.DataFrame] = {}
    if calibration_fast_mode():
        ach_grid = (0.55, 0.95)
        lights_grid = (6.0, 13.0)
    else:
        ach_grid = ACH_GRID
        lights_grid = LIGHTS_GRID
    for ach in ach_grid:
        for lights in lights_grid:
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
    best = grid.loc[best_pass_then_score(grid)]
    ach = float(best["ach"])
    lights = float(best["lights_w_m2"])
    return {"ach": ach, "lights_w_m2": lights, **best.to_dict()}, monthly_by_key[(ach, lights)]


def main() -> dict:
    RESULTS.mkdir(parents=True, exist_ok=True)
    if not (RESULTS / "synthetic_manifest.json").is_file():
        import generate_synthetic_reference  # noqa: WPS433

        generate_synthetic_reference.main()
    targets = load_train_bills()
    fast = calibration_fast_mode()
    period_days = 90 if fast else 365
    from modelica_monthly import months_fully_covered_by_period  # noqa: WPS433

    modelica_months = months_fully_covered_by_period(period_days) if fast else len(targets)
    targets_mo = targets[:modelica_months]

    ep_before = ep_monthly(BASELINE_ACH, BASELINE_LIGHTS_W_M2)
    mo_before = fetch_modelica_monthly(1.0, 1.0)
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
    if fast:
        ua_grid = (0.85, 1.15)
        gain_grid = (0.85, 1.15)
    else:
        ua_grid = (0.75, 0.85, 0.95, 1.0, 1.05, 1.15, 1.25)
        gain_grid = (0.75, 0.85, 0.95, 1.0, 1.05, 1.15, 1.25)
    for ua in ua_grid:
        for gain in gain_grid:
            trial = fetch_modelica_monthly(ua, gain)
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

    holdout_truth_kwh = float(
        pd.read_csv(RESULTS / "synthetic_holdout_bill.csv")["electricity_kwh"].iloc[0]
    )
    ep_dec_zone = ep_december_zone_c(ep_best["ach"], ep_best["lights_w_m2"])
    ep_holdout_rmse = holdout_zone_rmse_c(ep_dec_zone)
    ep_holdout_kwh = float(
        ep_after_frame.loc[ep_after_frame["month"] == HOLDOUT, "electricity_kwh"].iloc[0]
    )
    ep_holdout_kwh_pct = 100.0 * abs(ep_holdout_kwh - holdout_truth_kwh) / max(holdout_truth_kwh, 1.0)

    import modelica_monthly as mo_lib  # noqa: WPS433

    mo_annual = fetch_modelica_annual_rows(
        best_params[0], best_params[1], period_days=365
    )
    mo_monthly_full = mo_lib.monthly_kwh_from_csv(mo_annual)
    mo_holdout_rmse = holdout_zone_rmse_c(december_zone_from_annual(mo_annual))
    mo_holdout_kwh = december_kwh_from_monthly(mo_monthly_full)
    mo_holdout_kwh_pct = 100.0 * abs(mo_holdout_kwh - holdout_truth_kwh) / max(holdout_truth_kwh, 1.0)

    report = {
        "data_label": "SYNTHETIC_TRAIN_BILLS_Lesson15_generated",
        "reference_mode": "ep_self_consistency",
        "reference_note": (
            "Monthly targets are EnergyPlus canonical IDF at house.json truth + 2% noise. "
            "EnergyPlus calibration is a self-consistency check (grid excludes exact truth ACH/lights). "
            "Modelica is tuned independently (uaScale/gainScale)."
        ),
        "holdout_month": HOLDOUT,
        "gl14_thresholds": {
            "monthly_nmbe_pct": NMBE_LIMIT,
            "monthly_cvrmse_pct": CVRMSE_LIMIT,
            "hourly_cvrmse_pct": CVRMSE_LIMIT,
            "holdout_kwh_pct_error": HOLDOUT_KWH_PCT_LIMIT,
            "note": "Monthly train uses 10% NMBE and 30% CV(RMSE); December hold-out uses zone RMSE and monthly kWh.",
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
            "holdout_kwh": ep_holdout_kwh,
            "holdout_kwh_pct_error": ep_holdout_kwh_pct,
        },
        "modelica_stage06": {
            "period_days": period_days,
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
            "holdout_kwh": mo_holdout_kwh,
            "holdout_kwh_pct_error": mo_holdout_kwh_pct,
        },
        "fast_calibration": fast,
    }
    (RESULTS / "calibration_synthetic.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        f"GL14 EP before CV={cv_ep_b:.1f}% after CV={cv_ep_a:.1f}% | "
        f"Modelica before CV={cv_mo_b:.1f}% after CV={cv_mo_a:.1f}% | "
        f"holdout zone RMSE EP={ep_holdout_rmse:.2f} C Modelica={mo_holdout_rmse:.2f} C | "
        f"Dec kWh err EP={ep_holdout_kwh_pct:.1f}% Modelica={mo_holdout_kwh_pct:.1f}%"
    )
    if not passes_lesson15(nmbe_ep_a, cv_ep_a) or not passes_lesson15(nmbe_mo_a, cv_mo_a):
        raise SystemExit("FAIL: Guideline 14 monthly limits not met after calibration")
    if ep_holdout_kwh_pct > HOLDOUT_KWH_PCT_LIMIT or mo_holdout_kwh_pct > HOLDOUT_KWH_PCT_LIMIT:
        raise SystemExit(f"FAIL: December hold-out kWh error exceeds {HOLDOUT_KWH_PCT_LIMIT}%")
    return report


if __name__ == "__main__":
    main()