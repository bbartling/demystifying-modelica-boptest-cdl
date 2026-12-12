"""Score a baseline model, then grid-search two inputs against synthetic bills.

ASHRAE Guideline 14-2014 monthly statistics, with p = 1:

    NMBE = 100 * sum(y - yhat) / ((n - p) * mean(y))
    CV(RMSE) = 100 * sqrt(sum((y - yhat)^2) / (n - p)) / mean(y)

y is the bill, yhat is the model. Positive NMBE means the model is low.
Monthly acceptance used here: abs(NMBE) <= 5% and CV(RMSE) <= 15%.
"""
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from make_idf import BASELINE_ACH, BASELINE_LIGHTS_W_M2
from run_energyplus import simulate
from selection import best_pass_then_score

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
P_PARAMETERS = 1
NMBE_LIMIT = 5.0
CVRMSE_LIMIT = 15.0
ACH_GRID = (0.40, 0.80, 1.20)
LIGHTS_GRID = (8.0, 14.0)


def gl14(measured, modeled):
    measured = np.asarray(measured, dtype=float)
    modeled = np.asarray(modeled, dtype=float)
    n = len(measured)
    mean = measured.mean()
    if mean == 0:
        raise RuntimeError("Cannot normalize by a zero mean bill")
    error = measured - modeled
    nmbe = 100.0 * error.sum() / ((n - P_PARAMETERS) * mean)
    cvrmse = 100.0 * np.sqrt(np.sum(error ** 2) / (n - P_PARAMETERS)) / mean
    return float(nmbe), float(cvrmse)


def passes(nmbe, cvrmse):
    return abs(nmbe) <= NMBE_LIMIT and cvrmse <= CVRMSE_LIMIT


def score_case(name, ach, lights, bills):
    monthly = simulate(name, ach, lights)
    rows = []
    for fuel, bill_col, model_col in (
        ("electricity_kwh", "electricity_kwh", "electricity_kwh"),
        ("gas_therms", "gas_therms", "gas_therms"),
    ):
        nmbe, cvrmse = gl14(bills[bill_col], monthly[model_col])
        rows.append({
            "case": name,
            "ach": ach,
            "lights_w_m2": lights,
            "fuel": fuel,
            "nmbe_pct": nmbe,
            "cvrmse_pct": cvrmse,
            "meets_limits": passes(nmbe, cvrmse),
        })
    return monthly, rows


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    bills_path = RESULTS / "utility_bills.csv"
    if not bills_path.exists():
        raise SystemExit("Missing utility_bills.csv. Run make_bills.py first.")
    bills = pd.read_csv(bills_path)

    grid_rows = []
    monthly_by_key = {}
    for ach in ACH_GRID:
        for lights in LIGHTS_GRID:
            tag = f"ach{ach:.2f}_lights{lights:.0f}"
            monthly, rows = score_case(tag, ach, lights, bills)
            monthly_by_key[(ach, lights)] = monthly
            grid_rows.extend(rows)

    grid = pd.DataFrame(grid_rows)
    grid.to_csv(RESULTS / "grid.csv", index=False)

    grouped = {key: frame for key, frame in grid.groupby(["ach", "lights_w_m2"], sort=False)}
    case_rows = []
    for (ach, lights), frame in grouped.items():
        case_rows.append({
            "ach": ach,
            "lights_w_m2": lights,
            "score": float(frame["cvrmse_pct"].sum()),
            "meets_gl14_monthly": bool(frame["meets_limits"].all()),
        })
    cases = pd.DataFrame(case_rows)
    best_index = best_pass_then_score(cases)
    best_key = (cases.loc[best_index, "ach"], cases.loc[best_index, "lights_w_m2"])
    best = grouped[best_key]
    baseline_key = (BASELINE_ACH, BASELINE_LIGHTS_W_M2)
    if baseline_key not in grouped:
        raise SystemExit(f"Baseline {baseline_key} is not on the search grid")
    baseline = grouped[baseline_key]

    scorecard = pd.concat([
        baseline.assign(role="baseline"),
        best.assign(role="calibrated"),
    ], ignore_index=True)
    scorecard.to_csv(RESULTS / "scorecard.csv", index=False)

    comparison = bills.rename(columns={
        "electricity_kwh": "bill_kwh",
        "gas_therms": "bill_therms",
    })
    base_month = monthly_by_key[baseline_key]
    cal_month = monthly_by_key[best_key]
    comparison["baseline_kwh"] = base_month["electricity_kwh"].to_numpy()
    comparison["calibrated_kwh"] = cal_month["electricity_kwh"].to_numpy()
    comparison["baseline_therms"] = base_month["gas_therms"].to_numpy()
    comparison["calibrated_therms"] = cal_month["gas_therms"].to_numpy()
    comparison.to_csv(RESULTS / "monthly_comparison.csv", index=False)

    print("\nGuideline 14 monthly scorecard (p = 1, limits |NMBE|<=5% and CV(RMSE)<=15%)")
    print(f"{'role':<12} {'fuel':<18} {'NMBE %':>10} {'CV(RMSE) %':>12} {'meets':>6}")
    for row in scorecard.itertuples(index=False):
        meets = "yes" if row.meets_limits else "no"
        print(f"{row.role:<12} {row.fuel:<18} {row.nmbe_pct:10.2f} {row.cvrmse_pct:12.2f} {meets:>6}")
    print(f"Calibrated inputs: {best_key[0]} ACH, {best_key[1]} W/m2 lights")

    months = comparison["month"].to_numpy()
    fig, axes = plt.subplots(2, 1, figsize=(8, 6), sharex=True)
    axes[0].bar(months, comparison["bill_kwh"], color="0.75", label="Synthetic bills")
    axes[0].plot(months, comparison["baseline_kwh"], "s--", label="Baseline model")
    axes[0].plot(months, comparison["calibrated_kwh"], "o-", label="Calibrated model")
    axes[0].set_ylabel("Electricity (kWh)")
    axes[0].legend()
    axes[0].grid(alpha=0.3)
    axes[1].bar(months, comparison["bill_therms"], color="0.75", label="Synthetic bills")
    axes[1].plot(months, comparison["baseline_therms"], "s--", label="Baseline model")
    axes[1].plot(months, comparison["calibrated_therms"], "o-", label="Calibrated model")
    axes[1].set_ylabel("Gas (therms)")
    axes[1].set_xlabel("Month")
    axes[1].set_xticks(list(range(1, 13)))
    axes[1].legend()
    axes[1].grid(alpha=0.3)
    fig.tight_layout()
    figure_path = RESULTS / "modeled_vs_bills.png"
    fig.savefig(figure_path, dpi=120)
    plt.close(fig)
    print(f"Wrote {figure_path}")

    baseline_ok = bool(baseline["meets_limits"].all())
    calibrated_ok = bool(best["meets_limits"].all())
    if baseline_ok or not calibrated_ok:
        raise SystemExit(
            "Expected the baseline to fail Guideline 14 and the calibrated case to pass. "
            f"baseline_pass={baseline_ok} calibrated_pass={calibrated_ok}"
        )
    print("PASS: baseline fails Guideline 14 monthly limits; calibrated case passes.")


if __name__ == "__main__":
    main()
