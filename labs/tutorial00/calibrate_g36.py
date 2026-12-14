"""Step 2: Guideline 36–style control tuning on the calibrated (G14) model.

Guideline 14 (step 1) asks: does the *model* match the bills?
Guideline 36 (this step) asks: which *control parameters* run that building best?

On the winning ACH/lights from results/best_model.json, tune zone heating and
cooling setpoints (within a small G36-ish occupied band) with the same tools as
step 1: a tiny grid search, then SciPy Nelder-Mead. Objective is annual site
energy (kWh-equivalent) plus a penalty for hours the zone mean air temperature
is outside [20, 26] C.

This IdealLoads box has no real AHU, so there is no true SAT reset or
trim-and-respond. Zone dual setpoints are the knobs the house model supports
today; IdealLoads supply-air limits stay at the defaults unless you extend
write_idf later.

Keep it small: 4 grid runs + up to 8 SciPy evaluations.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from make_idf import COOL_SETPOINT_C, HEAT_SETPOINT_C
from run_energyplus import (
    COMFORT_HIGH_C,
    COMFORT_LOW_C,
    simulate,
    site_energy_kwh_eq,
)

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
BEST_MODEL = RESULTS / "best_model.json"

# Occupied-ish G36-style setpoint candidates (C). heat < cool always.
HEAT_GRID = (20.0, 21.0)
COOL_GRID = (24.0, 25.0)
# SciPy bounds keep a deadband and stay inside the comfort discussion band.
HEAT_BOUNDS = (20.0, 22.0)
COOL_BOUNDS = (23.0, 26.0)
MIN_DEADBAND_K = 1.0
MAXFEV = 8
# Hard-ish comfort: reject candidates with too many uncomfortable hours, and
# weight any remaining discomfort heavily so energy alone cannot win.
MAX_COMFORT_HOURS = 24.0
COMFORT_PENALTY_KWH = 500.0

history: list[dict] = []
cache: dict[tuple, dict] = {}


def load_calibrated_envelope() -> tuple[float, float]:
    if not BEST_MODEL.is_file():
        raise SystemExit(
            "FAIL: results/best_model.json missing. Run calibrate.py / calibrate_scipy.py first."
        )
    best = json.loads(BEST_MODEL.read_text(encoding="utf-8"))
    if not best.get("gl14_pass"):
        raise SystemExit("FAIL: best_model.json does not pass Guideline 14; skip G36 step")
    ach = float(best["infiltration_ach"])
    lights = float(best["lighting_w_per_m2"])
    print(
        f"Using G14-calibrated envelope: {ach:.3f} ACH, {lights:.2f} W/m2 "
        f"({best.get('method', '?')})"
    )
    return ach, lights


def score_controls(ach, lights, heat_c, cool_c, tag):
    """One EnergyPlus year → energy + comfort objective."""
    heat_c = float(heat_c)
    cool_c = float(cool_c)
    if cool_c - heat_c < MIN_DEADBAND_K:
        # Infeasible deadband: large penalty, do not run EP.
        return {
            "heat_setpoint_c": heat_c,
            "cool_setpoint_c": cool_c,
            "elec_kwh": float("nan"),
            "gas_therms": float("nan"),
            "energy_kwh_eq": 1e9,
            "comfort_hours": 8760.0,
            "objective": 1e9,
            "feasible": False,
            "tag": tag,
        }
    key = (round(ach, 6), round(lights, 6), round(heat_c, 4), round(cool_c, 4))
    if key in cache:
        row = dict(cache[key], tag=tag, reused=True)
        return row

    monthly, comfort_hours = simulate(
        tag,
        ach,
        lights,
        heat_setpoint_c=heat_c,
        cool_setpoint_c=cool_c,
        return_comfort=True,
    )
    elec = float(monthly["electricity_kwh"].sum())
    gas = float(monthly["gas_therms"].sum())
    energy = site_energy_kwh_eq(elec, gas)
    comfort_ok = float(comfort_hours) <= MAX_COMFORT_HOURS
    objective = energy + COMFORT_PENALTY_KWH * float(comfort_hours)
    if not comfort_ok:
        # Still record the run, but mark it infeasible so pick_best skips it.
        objective = 1e9 + objective
    row = {
        "heat_setpoint_c": heat_c,
        "cool_setpoint_c": cool_c,
        "elec_kwh": elec,
        "gas_therms": gas,
        "energy_kwh_eq": energy,
        "comfort_hours": float(comfort_hours),
        "objective": objective,
        "feasible": comfort_ok,
        "tag": tag,
        "reused": False,
    }
    cache[key] = row
    return row


def run_grid(ach, lights) -> pd.DataFrame:
    rows = []
    for i, heat in enumerate(HEAT_GRID):
        for j, cool in enumerate(COOL_GRID):
            tag = f"g36_grid_h{heat:g}_c{cool:g}"
            row = score_controls(ach, lights, heat, cool, tag)
            row["method"] = "Grid Search"
            row["run"] = len(rows) + 1
            rows.append(row)
            print(
                f"G36 grid {row['run']}: heat={heat:g} cool={cool:g} "
                f"energy={row['energy_kwh_eq']:.1f} kWh-eq, "
                f"comfort_h={row['comfort_hours']:.0f}, obj={row['objective']:.1f}",
                flush=True,
            )
    return pd.DataFrame(rows)


def run_scipy(ach, lights, x0_heat, x0_cool) -> tuple[pd.DataFrame, dict]:
    lo = np.array([HEAT_BOUNDS[0], COOL_BOUNDS[0]], dtype=float)
    hi = np.array([HEAT_BOUNDS[1], COOL_BOUNDS[1]], dtype=float)

    def to_unit(p):
        return (np.asarray(p, dtype=float) - lo) / (hi - lo)

    def from_unit(z):
        return lo + np.clip(np.asarray(z, dtype=float), 0.0, 1.0) * (hi - lo)

    def objective(z):
        heat, cool = (float(v) for v in from_unit(z))
        iteration = len(history) + 1
        tag = f"g36_scipy_{iteration:04d}"
        row = score_controls(ach, lights, heat, cool, tag)
        row = dict(row, iteration=iteration, method="SciPy Nelder-Mead")
        history.append(row)
        print(
            f"G36 scipy {iteration}: heat={heat:.2f} cool={cool:.2f} "
            f"obj={row['objective']:.1f}"
            f"{' (reused)' if row.get('reused') else ''}",
            flush=True,
        )
        return float(row["objective"])

    # Simplex: house defaults, warmer heat, cooler cool.
    simplex = np.array(
        [
            [x0_heat, x0_cool],
            [min(x0_heat + 0.5, HEAT_BOUNDS[1]), x0_cool],
            [x0_heat, max(x0_cool - 0.5, COOL_BOUNDS[0])],
        ],
        dtype=float,
    )
    result = minimize(
        objective,
        to_unit([x0_heat, x0_cool]),
        method="Nelder-Mead",
        bounds=[(0.0, 1.0), (0.0, 1.0)],
        options={
            "initial_simplex": to_unit(simplex),
            "maxfev": MAXFEV,
            "xatol": 1e-3,
            "fatol": 1e-2,
            "adaptive": True,
        },
    )
    # The run budget is deliberately small. Record convergence separately from
    # feasibility so a budget-limited search is never described as converged.
    scipy_status = {
        "success": bool(result.success),
        "message": str(result.message),
        "n_evaluations": int(result.nfev),
        "budget": MAXFEV,
        "termination": ("converged" if result.success else
                        "evaluation_budget" if "Maximum number of function evaluations" in str(result.message)
                        else "stopped_without_convergence"),
    }
    if not result.success and "Maximum number of function evaluations" not in str(result.message):
        raise SystemExit(f"FAIL: G36 SciPy stopped unexpectedly: {result.message}")
    return pd.DataFrame(history), scipy_status


def pick_best(frame: pd.DataFrame) -> pd.Series:
    feasible = frame[frame["feasible"] == True]  # noqa: E712
    if feasible.empty:
        raise SystemExit("FAIL: no feasible G36 trials")
    return feasible.loc[feasible["objective"].idxmin()]


def write_g36_results(grid: pd.DataFrame, scipy_df: pd.DataFrame, winner: pd.Series, scipy_status: dict) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    combined = pd.concat([grid, scipy_df], ignore_index=True, sort=False)
    combined.to_csv(RESULTS / "g36_controls.csv", index=False)
    payload = {
        "about": (
            "Guideline 36–style control tuning on the G14-calibrated envelope. "
            "Objective = site energy (kWh-eq) + "
            f"{COMFORT_PENALTY_KWH:g} * hours outside [{COMFORT_LOW_C:g}, {COMFORT_HIGH_C:g}] C. "
            f"Candidates with more than {MAX_COMFORT_HOURS:g} uncomfortable hours are rejected."
        ),
        "comfort_low_c": COMFORT_LOW_C,
        "comfort_high_c": COMFORT_HIGH_C,
        "comfort_penalty_kwh_per_hour": COMFORT_PENALTY_KWH,
        "max_comfort_hours": MAX_COMFORT_HOURS,
        "heating_setpoint_c": float(winner["heat_setpoint_c"]),
        "cooling_setpoint_c": float(winner["cool_setpoint_c"]),
        "objective": float(winner["objective"]),
        "energy_kwh_eq": float(winner["energy_kwh_eq"]),
        "comfort_hours": float(winner["comfort_hours"]),
        "method": str(winner.get("method", "unknown")),
        "n_grid_runs": int(len(grid)),
        "n_scipy_evals": int(len(scipy_df)),
        "scipy_optimizer": scipy_status,
        "house_json_defaults": {
            "heating_setpoint_c": HEAT_SETPOINT_C,
            "cooling_setpoint_c": COOL_SETPOINT_C,
        },
    }
    (RESULTS / "g36_controls.json").write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

    # Annotate best_model.json without changing the G14 hand-off fields Lesson 01 reads.
    best = json.loads(BEST_MODEL.read_text(encoding="utf-8"))
    best["g36_controls"] = {
        "heating_setpoint_c": payload["heating_setpoint_c"],
        "cooling_setpoint_c": payload["cooling_setpoint_c"],
        "objective": payload["objective"],
        "method": payload["method"],
        "results_file": "g36_controls.json",
    }
    BEST_MODEL.write_text(json.dumps(best, indent=2) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    started = time.perf_counter()
    ach, lights = load_calibrated_envelope()
    print(
        "\nG36 step: tune zone heating/cooling setpoints "
        f"(comfort band [{COMFORT_LOW_C:g}, {COMFORT_HIGH_C:g}] C)",
        flush=True,
    )
    grid = run_grid(ach, lights)
    scipy_df, scipy_status = run_scipy(ach, lights, HEAT_SETPOINT_C, COOL_SETPOINT_C)
    winner = pick_best(pd.concat([grid, scipy_df], ignore_index=True))
    write_g36_results(grid, scipy_df, winner, scipy_status)
    print(
        f"\nPASS: feasible setpoints heat={winner['heat_setpoint_c']:g} C, "
        f"cool={winner['cool_setpoint_c']:g} C, "
        f"comfort_hours={winner['comfort_hours']:.0f}, "
        f"obj={winner['objective']:.1f} ({winner.get('method')})"
    )
    if winner.get("method") == "SciPy Nelder-Mead":
        state = "converged" if scipy_status["success"] else scipy_status["termination"].replace("_", " ")
        print(f"SciPy search {state} ({scipy_status['n_evaluations']}/{MAXFEV} evaluations); feasible trial selected.")
    print(f"PASS: wrote {RESULTS / 'g36_controls.json'} in {time.perf_counter() - started:.1f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
