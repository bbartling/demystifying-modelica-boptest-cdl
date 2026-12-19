"""Grid-vs-SciPy comparison table and best_model.json for Lesson 0."""
from __future__ import annotations

import json
import numpy as np
import pandas as pd

from calibrate import CVRMSE_LIMIT, NMBE_LIMIT, RESULTS, passes
from selection import best_pass_then_score

METHOD_LABEL = "SciPy Nelder-Mead"
GRID_LABEL = "Grid Search"
GRID_RUNTIME_FILE = RESULTS / "grid_runtime_s.txt"
SELECTION_RULE = "Guideline 14 monthly pass first, then lowest electricity CV(RMSE)"


def grid_summary():
    grid = pd.read_csv(RESULTS / "grid.csv")
    cases = []
    for (ach, lights), frame in grid.groupby(["ach", "lights_w_m2"], sort=False):
        f = frame.set_index("fuel")
        row = {
            "ach": ach, "lights_w_m2": lights,
            "elec_nmbe": f.loc["electricity_kwh", "nmbe_pct"],
            "elec_cvrmse": f.loc["electricity_kwh", "cvrmse_pct"],
            "score": float(f.loc["electricity_kwh", "cvrmse_pct"]),
        }
        row["meets_gl14_monthly"] = passes(row["elec_nmbe"], row["elec_cvrmse"])
        cases.append(row)
    cases = pd.DataFrame(cases)
    cases.insert(0, "run", np.arange(1, len(cases) + 1))
    runtime = float(GRID_RUNTIME_FILE.read_text().strip()) if GRID_RUNTIME_FILE.exists() else float("nan")
    best = cases.loc[best_pass_then_score(cases)]
    return cases, best, runtime


def first_pass_run(runs, flags):
    hits = [int(r) for r, ok in zip(runs, flags) if ok]
    return hits[0] if hits else None


def row_for(method, runs, runtime, best, first_pass=None):
    elec_ok = passes(best["elec_nmbe"], best["elec_cvrmse"])
    return {
        "method": method, "runs": runs,
        "runtime_s": round(runtime, 1),
        "s_per_run": round(runtime / runs, 2) if runs and not pd.isna(runtime) else float("nan"),
        "best_ach": float(best["ach"]),
        "best_lights_w_m2": float(best["lights_w_m2"]),
        "elec_nmbe": float(best["elec_nmbe"]),
        "elec_cvrmse": float(best["elec_cvrmse"]),
        "total_score": float(best["score"]),
        "gl14_monthly_nmbe_limit_pct": NMBE_LIMIT,
        "gl14_monthly_cvrmse_limit_pct": CVRMSE_LIMIT,
        "elec_meets_gl14_monthly": bool(elec_ok),
        "meets_gl14": bool(elec_ok),
        "first_gl14_pass_run": first_pass,
    }


def pick_winner(table):
    candidates = table[table["method"] != "Baseline"]
    candidates = candidates.sort_values(["meets_gl14", "total_score"], ascending=[False, True])
    return candidates.index[0]


def short(method):
    return str(method).replace(" (best)", "")


def run_label(row):
    n = int(row["runs"])
    return f"{short(row['method'])} ({n} run{'s' if n != 1 else ''})"


def write_best_model(table, winner, *, method: str, optimizer_status: dict, gl14_limits: dict):
    win = table.loc[winner]
    candidates = []
    for _, r in table[table["method"] != "Baseline"].iterrows():
        candidates.append({
            "method": short(r["method"]),
            "n_runs": int(r["runs"]),
            "elapsed_s": None if pd.isna(r["runtime_s"]) else float(r["runtime_s"]),
            "infiltration_ach": float(r["best_ach"]),
            "lighting_w_per_m2": float(r["best_lights_w_m2"]),
            "total_cvrmse_score": float(r["total_score"]),
            "gl14_pass": bool(r["meets_gl14"]),
            "first_gl14_pass_run": None if pd.isna(r["first_gl14_pass_run"]) else int(r["first_gl14_pass_run"]),
        })
    best = {
        "method": short(win["method"]),
        "infiltration_ach": float(win["best_ach"]),
        "lighting_w_per_m2": float(win["best_lights_w_m2"]),
        "elec_nmbe_pct": float(win["elec_nmbe"]),
        "elec_cvrmse_pct": float(win["elec_cvrmse"]),
        "total_cvrmse_score": float(win["total_score"]),
        "gl14_pass": bool(win["meets_gl14"]),
        "gl14_basis": "monthly",
        "gl14_monthly_nmbe_limit_pct": NMBE_LIMIT,
        "gl14_monthly_cvrmse_limit_pct": CVRMSE_LIMIT,
        "gl14_hourly_nmbe_limit_pct": gl14_limits["hourly"]["nmbe_pct"],
        "gl14_hourly_cvrmse_limit_pct": gl14_limits["hourly"]["cvrmse_pct"],
        "n_runs": int(win["runs"]),
        "elapsed_s": None if pd.isna(win["runtime_s"]) else float(win["runtime_s"]),
        "selection_rule": SELECTION_RULE,
        "scipy_method": method,
        "optimizer": optimizer_status,
        "candidates": candidates,
    }
    path = RESULTS / "best_model.json"
    path.write_text(json.dumps(best, indent=2) + "\n", encoding="utf-8")
    return path, best