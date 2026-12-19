"""Second calibration method: SciPy minimize, then compare it with the grid search.

Run make_bills.py and calibrate.py first (run_all.py does this in order).
"""
from __future__ import annotations

import sys
import time

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from calibrate import CVRMSE_LIMIT, NMBE_LIMIT, RESULTS, gl14, passes
from calibrate_scipy_figures import make_figure, make_monthly_figure
from calibrate_scipy_table import (
    GRID_LABEL,
    METHOD_LABEL,
    SELECTION_RULE,
    first_pass_run,
    grid_summary,
    pick_winner,
    row_for,
    write_best_model,
)
from make_idf import BASELINE_ACH, BASELINE_LIGHTS_W_M2
from run_energyplus import simulate
from selection import best_pass_then_score

METHOD = "Nelder-Mead"
X0 = [BASELINE_ACH, BASELINE_LIGHTS_W_M2]
BOUNDS = [(0.10, 2.00), (4.00, 20.00)]
INITIAL_SIMPLEX = [[1.20, 14.0], [0.40, 14.0], [1.20, 8.0]]
MAXFEV = 30

GL14_LIMITS = {
    "monthly": {"nmbe_pct": NMBE_LIMIT, "cvrmse_pct": CVRMSE_LIMIT},
    "hourly": {"nmbe_pct": 10.0, "cvrmse_pct": 30.0},
}
GL14_TEXT = f"GL14 monthly: |NMBE| <= {NMBE_LIMIT:g}%, CV(RMSE) <= {CVRMSE_LIMIT:g}%"

LO = np.array([b[0] for b in BOUNDS])
HI = np.array([b[1] for b in BOUNDS])


def to_unit(p):
    return (np.asarray(p, dtype=float) - LO) / (HI - LO)


def from_unit(z):
    return LO + np.clip(np.asarray(z, dtype=float), 0.0, 1.0) * (HI - LO)


_bills = None
_history: list = []
_cache: dict = {}
_monthly_by_key: dict = {}
_optimizer_status: dict = {}


def objective(z):
    ach, lights = (float(v) for v in from_unit(z))
    key = (round(ach, 6), round(lights, 6))
    iteration = len(_history) + 1
    if key in _cache:
        row = dict(_cache[key], iteration=iteration, reused=True)
    else:
        monthly = simulate(f"scipy_{iteration:04d}", ach, lights)
        _monthly_by_key[key] = monthly
        elec_nmbe, elec_cv = gl14(_bills["electricity_kwh"], monthly["electricity_kwh"])
        row = {
            "iteration": iteration, "ach": ach, "lights_w_m2": lights,
            "elec_nmbe": elec_nmbe, "elec_cvrmse": elec_cv,
            "score": elec_cv,
            "meets_gl14_monthly": passes(elec_nmbe, elec_cv),
            "reused": False,
        }
        _cache[key] = row
    _history.append(row)
    note = " (reused)" if row["reused"] else ""
    print(
        f"scipy_{iteration:04d}: ach={ach:.3f}, lights={lights:.2f}, "
        f"elec_cv={row['elec_cvrmse']:.2f}, "
        f"score={row['score']:.2f}, GL14={'pass' if row['meets_gl14_monthly'] else 'fail'}{note}",
        flush=True,
    )
    return row["score"]


def main():
    for needed in ("utility_bills.csv", "grid.csv"):
        if not (RESULTS / needed).exists():
            raise SystemExit(f"Missing {needed}. Run make_bills.py and calibrate.py first.")
    global _bills, _history, _cache, _monthly_by_key, _optimizer_status
    _bills = pd.read_csv(RESULTS / "utility_bills.csv")
    _history = []
    _cache = {}
    _monthly_by_key = {}

    print(f"{METHOD_LABEL} calibration: minimize electricity CV(RMSE)")
    print(f"x0={X0}, bounds={BOUNDS}, parameters scaled to [0, 1], "
          f"initial simplex={INITIAL_SIMPLEX}, maxfev={MAXFEV}")
    print(f"Acceptance: {GL14_TEXT} on electricity")
    start = time.perf_counter()
    result = minimize(
        objective,
        to_unit(X0),
        bounds=[(0.0, 1.0), (0.0, 1.0)],
        method=METHOD,
        options={
            "initial_simplex": to_unit(INITIAL_SIMPLEX),
            "maxfev": MAXFEV,
            "xatol": 0.01,
            "fatol": 0.05,
        },
    )
    scipy_time = time.perf_counter() - start
    _optimizer_status = {
        "success": bool(result.success),
        "message": str(result.message),
        "n_evaluations": int(result.nfev),
        "budget": MAXFEV,
        "termination": ("converged" if result.success else
                        "evaluation_budget" if "Maximum number of function evaluations" in str(result.message)
                        else "stopped_without_convergence"),
    }

    hist = pd.DataFrame(_history)
    hist.drop(columns=["reused"]).round(4).to_csv(RESULTS / "scipy_history.csv", index=False)
    sim = hist[~hist["reused"]].reset_index(drop=True)
    scipy_runs = len(sim)
    best_scipy = hist.loc[best_pass_then_score(hist)]
    x_ret = from_unit(result.x)
    print(f"\n{METHOD} finished: success={result.success}, message={result.message}")
    print(f"{METHOD} returned x=[{x_ret[0]:.3f}, {x_ret[1]:.2f}], fun={result.fun:.2f}, "
          f"evaluations={result.nfev}, EnergyPlus runs={scipy_runs}, wall time={scipy_time:.1f} s")
    print(f"Best trial: #{int(best_scipy['iteration'])} ach={best_scipy['ach']:.3f}, "
          f"lights={best_scipy['lights_w_m2']:.2f}, score={best_scipy['score']:.2f}")

    grid_cases, grid_best, grid_time = grid_summary()
    base = grid_cases[(grid_cases["ach"] == BASELINE_ACH) & (grid_cases["lights_w_m2"] == BASELINE_LIGHTS_W_M2)].iloc[0]
    table = pd.DataFrame([
        row_for("Baseline", 1, float("nan"), base),
        row_for(f"{GRID_LABEL} (best)", len(grid_cases), grid_time, grid_best,
                first_pass_run(grid_cases["run"], grid_cases["meets_gl14_monthly"])),
        row_for(f"{METHOD_LABEL} (best)", scipy_runs, scipy_time, best_scipy,
                first_pass_run(range(1, scipy_runs + 1), sim["meets_gl14_monthly"])),
    ])
    table["first_gl14_pass_run"] = table["first_gl14_pass_run"].astype("Int64")
    winner = pick_winner(table)
    table["winner"] = table.index == winner
    table.to_csv(RESULTS / "grid_vs_scipy.csv", index=False)

    print(f"\n{GRID_LABEL} vs SciPy minimize (objective = electricity CV(RMSE); {GL14_TEXT})")
    print(f"{'method':<26}{'runs':>5}{'time s':>8}{'ACH':>7}{'W/m2':>7}"
          f"{'eNMBE':>8}{'eCV':>7}{'score':>8}{'GL14':>6}{'1st':>5}{'win':>5}")
    for r in table.itertuples(index=False):
        t = "n/a" if pd.isna(r.runtime_s) else f"{r.runtime_s:.1f}"
        fp = "-" if pd.isna(r.first_gl14_pass_run) else str(int(r.first_gl14_pass_run))
        print(f"{r.method:<26}{r.runs:>5}{t:>8}{r.best_ach:>7.3f}{r.best_lights_w_m2:>7.2f}"
              f"{r.elec_nmbe:>8.2f}{r.elec_cvrmse:>7.2f}"
              f"{r.total_score:>8.2f}{('yes' if r.meets_gl14 else 'no'):>6}{fp:>5}{('*' if r.winner else ''):>5}")

    json_path, best = write_best_model(
        table, winner, method=METHOD, optimizer_status=_optimizer_status, gl14_limits=GL14_LIMITS,
    )
    print(f"\nWinning model ({SELECTION_RULE}) -> {best['method']} ({best['n_runs']} runs): "
          f"{best['infiltration_ach']} ACH, {best['lighting_w_per_m2']} W/m2, GL14 pass={best['gl14_pass']}")

    fig = make_figure(
        grid_cases, table, _history, best_scipy, winner,
        bounds=BOUNDS, x0=X0, gl14_text=GL14_TEXT, gl14_limits=GL14_LIMITS,
    )
    monthly_fig = make_monthly_figure(
        _bills, grid_best, best_scipy, _monthly_by_key, table, winner, gl14_text=GL14_TEXT,
    )
    for p in (RESULTS / "scipy_history.csv", RESULTS / "grid_vs_scipy.csv", json_path, fig,
              RESULTS / "monthly_fuel_comparison.csv", monthly_fig):
        print(f"Wrote {p}")

    scipy_ok = bool(table.loc[table["method"] == f"{METHOD_LABEL} (best)", "meets_gl14"].iloc[0])
    if not scipy_ok:
        print(f"FAIL: {METHOD_LABEL} best case does not meet Guideline 14 monthly limits.")
        return 1
    if not best["gl14_pass"]:
        print("FAIL: the winning model in best_model.json does not meet Guideline 14 monthly limits.")
        return 1
    print(f"PASS: {METHOD_LABEL} meets Guideline 14 monthly limits ({GL14_TEXT} on electricity).")
    print(f"PASS: best_model.json written with the winning model ({best['method']}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())