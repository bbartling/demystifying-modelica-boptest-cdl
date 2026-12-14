"""Second calibration method: SciPy minimize, then compare it with the grid search.

Same building, same synthetic bills, same objective as calibrate.py:
    score = electricity CV(RMSE) + gas CV(RMSE)

The grid search tries 6 fixed combinations. scipy.optimize.minimize starts at
the baseline (1.20 ACH, 14 W/m2) and picks each next trial from the previous
results. Every call to objective() runs one annual EnergyPlus simulation.

Powell was tried first, but ACH (about 0.1-2) and lighting (about 4-20 W/m2)
have very different scales, and even after scaling both to [0, 1] Powell
stalled on a ridge near 0.6 ACH, 12 W/m2 after 40 runs. Nelder-Mead with a
starting simplex that spans the baseline and the grid's low corners reaches
the Guideline 14 region in about 20-30 runs, so that is the method used here.

Acceptance is ASHRAE Guideline 14 against MONTHLY bills: |NMBE| <= 5% and
CV(RMSE) <= 15% for each fuel. (With hourly data the limits are 10% and 30%.)

The winner (Guideline 14 pass first, then lowest combined CV(RMSE)) is written
to results/best_model.json, which Lesson 01 reads to build its OpenStudio models.

Run make_bills.py and calibrate.py first (run_all.py does this in order).
"""
import json
import sys
import time

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import minimize

from calibrate import CVRMSE_LIMIT, NMBE_LIMIT, RESULTS, ROOT, gl14, passes
from make_idf import BASELINE_ACH, BASELINE_LIGHTS_W_M2, TRUTH_ACH, TRUTH_LIGHTS_W_M2
from run_energyplus import monthly_from_hourly, simulate
from selection import best_pass_then_score

ROOT_EP = ROOT / "energyplus"

METHOD = "Nelder-Mead"
METHOD_LABEL = "SciPy Nelder-Mead"
GRID_LABEL = "Grid Search"
X0 = [BASELINE_ACH, BASELINE_LIGHTS_W_M2]
BOUNDS = [(0.10, 2.00), (4.00, 20.00)]
# Starting simplex in physical units: baseline, low ACH, low lighting.
INITIAL_SIMPLEX = [[1.20, 14.0], [0.40, 14.0], [1.20, 8.0]]
MAXFEV = 30
GRID_RUNTIME_FILE = RESULTS / "grid_runtime_s.txt"  # written by run_all.py

# ASHRAE Guideline 14-2014 calibration limits (section 4.3.2.4 and Annex C).
# Lessons 00 and 01 calibrate to 12 monthly bills, so the monthly limits apply.
GL14_LIMITS = {
    "monthly": {"nmbe_pct": NMBE_LIMIT, "cvrmse_pct": CVRMSE_LIMIT},
    "hourly": {"nmbe_pct": 10.0, "cvrmse_pct": 30.0},
}
GL14_TEXT = f"GL14 monthly: |NMBE| <= {NMBE_LIMIT:g}%, CV(RMSE) <= {CVRMSE_LIMIT:g}%"
SELECTION_RULE = "Guideline 14 monthly pass first, then lowest elec CV(RMSE) + gas CV(RMSE)"

LO = np.array([b[0] for b in BOUNDS])
HI = np.array([b[1] for b in BOUNDS])

bills = None
history = []
cache = {}
monthly_by_key = {}  # monthly fuel totals for each simulated trial
optimizer_status = {}


def to_unit(p):
    return (np.asarray(p, dtype=float) - LO) / (HI - LO)


def from_unit(z):
    return LO + np.clip(np.asarray(z, dtype=float), 0.0, 1.0) * (HI - LO)


def objective(z):
    """Score one trial. SciPy works in [0, 1] scaled coordinates."""
    ach, lights = (float(v) for v in from_unit(z))
    key = (round(ach, 6), round(lights, 6))
    iteration = len(history) + 1
    if key in cache:  # optimizer re-checks a point it already ran: reuse it
        row = dict(cache[key], iteration=iteration, reused=True)
    else:
        monthly = simulate(f"scipy_{iteration:04d}", ach, lights)
        monthly_by_key[key] = monthly
        elec_nmbe, elec_cv = gl14(bills["electricity_kwh"], monthly["electricity_kwh"])
        gas_nmbe, gas_cv = gl14(bills["gas_therms"], monthly["gas_therms"])
        row = {
            "iteration": iteration, "ach": ach, "lights_w_m2": lights,
            "elec_nmbe": elec_nmbe, "elec_cvrmse": elec_cv,
            "gas_nmbe": gas_nmbe, "gas_cvrmse": gas_cv,
            "score": elec_cv + gas_cv,
            "meets_gl14_monthly": passes(elec_nmbe, elec_cv) and passes(gas_nmbe, gas_cv),
            "reused": False,
        }
        cache[key] = row
    history.append(row)
    note = " (reused)" if row["reused"] else ""
    print(
        f"scipy_{iteration:04d}: ach={ach:.3f}, lights={lights:.2f}, "
        f"elec_cv={row['elec_cvrmse']:.2f}, gas_cv={row['gas_cvrmse']:.2f}, "
        f"score={row['score']:.2f}, GL14={'pass' if row['meets_gl14_monthly'] else 'fail'}{note}",
        flush=True,
    )
    return row["score"]


def grid_summary():
    grid = pd.read_csv(RESULTS / "grid.csv")
    cases = []
    for (ach, lights), frame in grid.groupby(["ach", "lights_w_m2"], sort=False):
        f = frame.set_index("fuel")
        row = {
            "ach": ach, "lights_w_m2": lights,
            "elec_nmbe": f.loc["electricity_kwh", "nmbe_pct"],
            "elec_cvrmse": f.loc["electricity_kwh", "cvrmse_pct"],
            "gas_nmbe": f.loc["gas_therms", "nmbe_pct"],
            "gas_cvrmse": f.loc["gas_therms", "cvrmse_pct"],
            "score": frame["cvrmse_pct"].sum(),
        }
        row["meets_gl14_monthly"] = (passes(row["elec_nmbe"], row["elec_cvrmse"])
                                     and passes(row["gas_nmbe"], row["gas_cvrmse"]))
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
    gas_ok = passes(best["gas_nmbe"], best["gas_cvrmse"])
    return {
        "method": method, "runs": runs,
        "runtime_s": round(runtime, 1),
        "s_per_run": round(runtime / runs, 2) if runs and not pd.isna(runtime) else float("nan"),
        # Keep full precision for pass-first winner selection and the hand-off
        # to Lesson 01. Formatting/rounding happens only when displaying results.
        "best_ach": float(best["ach"]),
        "best_lights_w_m2": float(best["lights_w_m2"]),
        "elec_nmbe": float(best["elec_nmbe"]),
        "elec_cvrmse": float(best["elec_cvrmse"]),
        "gas_nmbe": float(best["gas_nmbe"]),
        "gas_cvrmse": float(best["gas_cvrmse"]),
        "total_score": float(best["score"]),
        "gl14_monthly_nmbe_limit_pct": NMBE_LIMIT,
        "gl14_monthly_cvrmse_limit_pct": CVRMSE_LIMIT,
        "elec_meets_gl14_monthly": bool(elec_ok),
        "gas_meets_gl14_monthly": bool(gas_ok),
        "meets_gl14": bool(elec_ok and gas_ok),
        "first_gl14_pass_run": first_pass,
    }


def pick_winner(table):
    """Guideline 14 monthly pass first, then the lowest combined CV(RMSE)."""
    candidates = table[table["method"] != "Baseline"]
    candidates = candidates.sort_values(["meets_gl14", "total_score"], ascending=[False, True])
    return candidates.index[0]


def short(method):
    return str(method).replace(" (best)", "")


def run_label(row):
    n = int(row["runs"])
    return f"{short(row['method'])} ({n} run{'s' if n != 1 else ''})"


def make_figure(grid_cases, table, best_scipy, winner):
    fig, axes = plt.subplots(2, 2, figsize=(15, 10.5))
    space, conv, cv_ax, nmbe_ax = axes[0, 0], axes[0, 1], axes[1, 0], axes[1, 1]
    rows = table.set_index("method")
    grid_row, scipy_row = rows.loc[f"{GRID_LABEL} (best)"], rows.loc[f"{METHOD_LABEL} (best)"]
    win_name = short(table.loc[winner, "method"])
    h = pd.DataFrame(history)
    sim = h[~h["reused"]]

    # (a) parameter space
    space.scatter(grid_cases["ach"], grid_cases["lights_w_m2"], marker="s", s=120,
                  facecolor="#c9d6ea", edgecolor="#1f4e9a", linewidth=1.5,
                  label=f"{GRID_LABEL} points ({len(grid_cases)} runs)", zorder=3)
    space.plot(h["ach"], h["lights_w_m2"], "-", color="#e07b00", linewidth=1.0, alpha=0.7, zorder=2)
    space.scatter(sim["ach"], sim["lights_w_m2"], s=30, color="#e07b00",
                  label=f"{METHOD_LABEL} trials ({len(sim)} runs)", zorder=4)
    space.scatter([X0[0]], [X0[1]], marker="o", s=190, facecolor="none", edgecolor="black",
                  linewidth=2, label=f"Start x0 = baseline ({X0[0]:.2f} ACH, {X0[1]:.1f} W/m2)", zorder=5)
    space.scatter([TRUTH_ACH], [TRUTH_LIGHTS_W_M2], marker="X", s=170, color="#2ca02c",
                  edgecolor="black", linewidth=0.6,
                  label=f"Hidden truth ({TRUTH_ACH:.2f} ACH, {TRUTH_LIGHTS_W_M2:.1f} W/m2)", zorder=5)
    space.scatter([grid_row["best_ach"]], [grid_row["best_lights_w_m2"]], marker="D", s=110,
                  facecolor="none", edgecolor="#1f4e9a", linewidth=2.2,
                  label=f"Grid best ({grid_row['best_ach']:.2f} ACH, {grid_row['best_lights_w_m2']:.1f} W/m2)"
                        + (" - WINNER" if win_name == GRID_LABEL else ""), zorder=6)
    space.scatter([best_scipy["ach"]], [best_scipy["lights_w_m2"]], marker="*", s=380,
                  color="#d62728", edgecolor="black", linewidth=0.6,
                  label=f"SciPy best ({best_scipy['ach']:.3f} ACH, {best_scipy['lights_w_m2']:.2f} W/m2)"
                        + (" - WINNER" if win_name == METHOD_LABEL else ""), zorder=7)
    space.set_xlim(BOUNDS[0][0] - 0.05, BOUNDS[0][1] + 0.05)
    space.set_ylim(BOUNDS[1][0] - 1.0, BOUNDS[1][1] + 1.0)
    space.set_xlabel("Infiltration (ACH)")
    space.set_ylabel("Lighting power density (W/m2)")
    space.set_title("(a) Parameter space: grid points vs SciPy search path")
    space.grid(alpha=0.3)
    space.legend(loc="upper right", fontsize=8, framealpha=0.95, markerscale=0.7)
    # Zoom on the calibrated corner, where the truth, grid best and SciPy best overlap.
    zoom = space.inset_axes([0.66, 0.05, 0.32, 0.38])
    zoom.scatter(sim["ach"], sim["lights_w_m2"], s=26, color="#e07b00", zorder=4)
    zoom.scatter([TRUTH_ACH], [TRUTH_LIGHTS_W_M2], marker="X", s=130, color="#2ca02c",
                 edgecolor="black", linewidth=0.6, zorder=5)
    zoom.scatter([grid_row["best_ach"]], [grid_row["best_lights_w_m2"]], marker="D", s=150,
                 facecolor="none", edgecolor="#1f4e9a", linewidth=2.2, zorder=6)
    zoom.scatter([best_scipy["ach"]], [best_scipy["lights_w_m2"]], marker="*", s=260,
                 color="#d62728", edgecolor="black", linewidth=0.6, zorder=7)
    zoom.set_xlim(0.33, 0.47)
    zoom.set_ylim(7.0, 9.0)
    zoom.tick_params(labelsize=7)
    zoom.set_title("zoom: calibrated corner", fontsize=8)
    zoom.grid(alpha=0.3)
    space.indicate_inset_zoom(zoom, edgecolor="0.4")

    # (b) convergence: best score so far vs EnergyPlus run number
    g_best = grid_cases["score"].cummin()
    s_best = sim["score"].cummin()
    conv.step(grid_cases["run"], g_best, where="post", color="#1f4e9a", linewidth=2,
              label=f"{GRID_LABEL} ({len(grid_cases)} runs), best {g_best.iloc[-1]:.2f}")
    conv.step(np.arange(1, len(sim) + 1), s_best, where="post", color="#d62728", linewidth=2,
              label=f"{METHOD_LABEL} ({len(sim)} runs), best {s_best.iloc[-1]:.2f}")
    for row, color, y in ((grid_row, "#1f4e9a", 30.0), (scipy_row, "#d62728", 150.0)):
        fp = row["first_gl14_pass_run"]
        if fp is not None and not pd.isna(fp):
            conv.axvline(fp, color=color, linestyle=":", linewidth=1.2)
            conv.text(fp + 0.3, y, f"first GL14 pass\nrun {int(fp)}", color=color, fontsize=8.5, va="top",
                      bbox=dict(facecolor="white", edgecolor="none", alpha=0.85, pad=1))
    conv.set_yscale("log")
    conv.set_xlabel("EnergyPlus run number")
    conv.set_ylabel("Best score so far: elec CV(RMSE) + gas CV(RMSE), % (log)")
    conv.set_title("(b) Convergence: how many simulations each method needed")
    conv.set_xlim(0.5, max(len(sim), len(grid_cases)) + 0.5)
    conv.grid(alpha=0.3, which="both")
    conv.legend(loc="upper right", fontsize=8.5)

    # (c) CV(RMSE) and (d) |NMBE| bars, log scale so the baseline and the fits both show
    labels = []
    for idx, row in table.iterrows():
        lab = run_label(row).replace(" (", "\n(")
        labels.append(lab + ("\nWINNER" if idx == winner else ""))
    xs = np.arange(len(table))
    w = 0.36
    for ax, kind, limit, ylabel, title in (
        (cv_ax, "cvrmse", CVRMSE_LIMIT, "Monthly CV(RMSE) % (log)", "(c) CV(RMSE) per fuel"),
        (nmbe_ax, "nmbe", NMBE_LIMIT, "Monthly |NMBE| % (log)", "(d) |NMBE| per fuel"),
    ):
        elec = table[f"elec_{kind}"].abs().to_numpy()
        gas = table[f"gas_{kind}"].abs().to_numpy()
        b1 = ax.bar(xs - w / 2, elec, w, color="#1f77b4", label=f"Electricity {'CV(RMSE)' if kind == 'cvrmse' else '|NMBE|'}")
        b2 = ax.bar(xs + w / 2, gas, w, color="#ff7f0e", label=f"Gas {'CV(RMSE)' if kind == 'cvrmse' else '|NMBE|'}")
        signed_e, signed_g = table[f"elec_{kind}"].to_numpy(), table[f"gas_{kind}"].to_numpy()
        fmt = "{:.2f}" if kind == "cvrmse" else "{:+.2f}"
        ax.bar_label(b1, labels=[fmt.format(v) for v in signed_e], fontsize=8, padding=2)
        ax.bar_label(b2, labels=[fmt.format(v) for v in signed_g], fontsize=8, padding=2)
        ax.axhline(limit, color="red", linestyle="--", linewidth=1.3,
                   label=f"GL14 monthly limit {limit:g}% (hourly {GL14_LIMITS['hourly'][kind + '_pct']:g}%)")
        ax.set_yscale("log")
        lo = max(min(elec.min(), gas.min()) / 3, 0.01)
        ax.set_ylim(lo, max(elec.max(), gas.max()) * 4)
        ax.set_xticks(xs)
        ax.set_xticklabels(labels, fontsize=9)
        ax.set_ylabel(ylabel)
        ax.set_title(title)
        ax.grid(axis="y", alpha=0.3, which="both")
        ax.legend(loc="upper right", fontsize=8.5)

    grid_t = "n/a" if pd.isna(grid_row["runtime_s"]) else f"{grid_row['runtime_s']:.0f} s"
    fig.suptitle(
        f"Lesson 00: {GRID_LABEL} ({int(grid_row['runs'])} runs, {grid_t}) vs "
        f"{METHOD_LABEL} ({int(scipy_row['runs'])} runs, {scipy_row['runtime_s']:.0f} s)  |  "
        f"Winner: {win_name}\n{GL14_TEXT} for each fuel (12 synthetic monthly bills)",
        fontsize=13,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    out = RESULTS / "grid_vs_scipy.png"
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


def make_monthly_figure(grid_best, best_scipy, table, winner):
    """Monthly fuel use: synthetic bills vs baseline vs grid best vs SciPy best."""
    bills_df = bills.rename(columns={"electricity_kwh": "bill_kwh", "gas_therms": "bill_therms"})
    grid_tag = f"ach{grid_best['ach']:.2f}_lights{grid_best['lights_w_m2']:.0f}"
    grid_month = monthly_from_hourly(ROOT_EP / grid_tag / "output" / "eplusout.csv")
    base_month = monthly_from_hourly(ROOT_EP / "ach1.20_lights14" / "output" / "eplusout.csv")
    key = (round(float(best_scipy["ach"]), 6), round(float(best_scipy["lights_w_m2"]), 6))
    scipy_month = monthly_by_key[key]

    out_csv = bills_df[["month", "bill_kwh", "bill_therms"]].copy()
    for name, frame in (("baseline", base_month), ("grid", grid_month), ("scipy", scipy_month)):
        out_csv[f"{name}_kwh"] = frame["electricity_kwh"].to_numpy()
        out_csv[f"{name}_therms"] = frame["gas_therms"].to_numpy()
    out_csv.round(3).to_csv(RESULTS / "monthly_fuel_comparison.csv", index=False)

    win_name = short(table.loc[winner, "method"])
    methods = (("Baseline", "baseline", "s:", "0.35"),
               (f"{GRID_LABEL} (best)", "grid", "^--", "#1f4e9a"),
               (f"{METHOD_LABEL} (best)", "scipy", "o-", "#d62728"))
    months = out_csv["month"].to_numpy()
    fig, axes = plt.subplots(2, 1, figsize=(13, 9), sharex=True)
    for ax, bill_col, unit, fuel, label in (
        (axes[0], "bill_kwh", "kwh", "elec", "Electricity (kWh)"),
        (axes[1], "bill_therms", "therms", "gas", "Natural gas (therms)"),
    ):
        ax.bar(months, out_csv[bill_col], color="0.82",
               label=f"Synthetic bills (annual {out_csv[bill_col].sum():,.1f})", zorder=1)
        lines = [GL14_TEXT]
        for method, name, style, color in methods:
            r = table[table["method"] == method].iloc[0]
            tag = run_label(r)
            if method == "Baseline":
                tag = f"Baseline ({r['best_ach']:.2f} ACH, {r['best_lights_w_m2']:.0f} W/m2)"
            else:
                tag += f": {r['best_ach']:.3f} ACH, {r['best_lights_w_m2']:.2f} W/m2"
            if short(method) == win_name:
                tag += " - WINNER"
            ax.plot(months, out_csv[f"{name}_{unit}"], style, color=color, label=tag, zorder=3)
            nmbe, cv = r[f"{fuel}_nmbe"], r[f"{fuel}_cvrmse"]
            ok = abs(nmbe) <= NMBE_LIMIT and cv <= CVRMSE_LIMIT
            lines.append(f"{short(method)}: NMBE {nmbe:+.2f}%, CV(RMSE) {cv:.2f}% -> {'pass' if ok else 'FAIL'}")
        ax.set_ylabel(label)
        ax.grid(alpha=0.3)
        ax.text(0.5, 0.97, "\n".join(lines), transform=ax.transAxes, ha="center", va="top",
                fontsize=8.5, family="monospace",
                bbox=dict(boxstyle="round", facecolor="white", edgecolor="0.6", alpha=0.95), zorder=5)
        ax.set_ylim(0, out_csv[[bill_col, f"baseline_{unit}"]].to_numpy().max() * 1.6)
        ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=8.5, frameon=False)
    axes[1].set_xlabel("Month")
    axes[1].set_xticks(list(range(1, 13)))
    fig.suptitle("Lesson 00: monthly fuel use, synthetic bills vs baseline vs grid search vs SciPy minimize\n"
                 f"Winner written to best_model.json: {win_name}", fontsize=13)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    out = RESULTS / "monthly_fuel_comparison.png"
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


def write_best_model(table, winner):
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
        "gas_nmbe_pct": float(win["gas_nmbe"]),
        "gas_cvrmse_pct": float(win["gas_cvrmse"]),
        "total_cvrmse_score": float(win["total_score"]),
        "gl14_pass": bool(win["meets_gl14"]),
        "gl14_basis": "monthly",
        "gl14_monthly_nmbe_limit_pct": NMBE_LIMIT,
        "gl14_monthly_cvrmse_limit_pct": CVRMSE_LIMIT,
        "gl14_hourly_nmbe_limit_pct": GL14_LIMITS["hourly"]["nmbe_pct"],
        "gl14_hourly_cvrmse_limit_pct": GL14_LIMITS["hourly"]["cvrmse_pct"],
        "n_runs": int(win["runs"]),
        "elapsed_s": None if pd.isna(win["runtime_s"]) else float(win["runtime_s"]),
        "selection_rule": SELECTION_RULE,
        "scipy_method": METHOD,
        "optimizer": optimizer_status,
        "candidates": candidates,
    }
    path = RESULTS / "best_model.json"
    path.write_text(json.dumps(best, indent=2) + "\n", encoding="utf-8")
    return path, best


def main():
    global bills, optimizer_status
    for needed in ("utility_bills.csv", "grid.csv"):
        if not (RESULTS / needed).exists():
            raise SystemExit(f"Missing {needed}. Run make_bills.py and calibrate.py first.")
    bills = pd.read_csv(RESULTS / "utility_bills.csv")

    print(f"{METHOD_LABEL} calibration: minimize elec CV(RMSE) + gas CV(RMSE)")
    print(f"x0={X0}, bounds={BOUNDS}, parameters scaled to [0, 1], "
          f"initial simplex={INITIAL_SIMPLEX}, maxfev={MAXFEV}")
    print(f"Acceptance: {GL14_TEXT} on both fuels")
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
    optimizer_status = {
        "success": bool(result.success),
        "message": str(result.message),
        "n_evaluations": int(result.nfev),
        "budget": MAXFEV,
        "termination": ("converged" if result.success else
                        "evaluation_budget" if "Maximum number of function evaluations" in str(result.message)
                        else "stopped_without_convergence"),
    }

    hist = pd.DataFrame(history)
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
    # The optimizer stopping at its evaluation budget is expected; acceptance is the GL14 check below.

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

    print(f"\n{GRID_LABEL} vs SciPy minimize (objective = elec CV(RMSE) + gas CV(RMSE); {GL14_TEXT})")
    print(f"{'method':<26}{'runs':>5}{'time s':>8}{'ACH':>7}{'W/m2':>7}"
          f"{'eNMBE':>8}{'eCV':>7}{'gNMBE':>8}{'gCV':>7}{'score':>8}{'GL14':>6}{'1st':>5}{'win':>5}")
    for r in table.itertuples(index=False):
        t = "n/a" if pd.isna(r.runtime_s) else f"{r.runtime_s:.1f}"
        fp = "-" if pd.isna(r.first_gl14_pass_run) else str(int(r.first_gl14_pass_run))
        print(f"{r.method:<26}{r.runs:>5}{t:>8}{r.best_ach:>7.3f}{r.best_lights_w_m2:>7.2f}"
              f"{r.elec_nmbe:>8.2f}{r.elec_cvrmse:>7.2f}{r.gas_nmbe:>8.2f}{r.gas_cvrmse:>7.2f}"
              f"{r.total_score:>8.2f}{('yes' if r.meets_gl14 else 'no'):>6}{fp:>5}{('*' if r.winner else ''):>5}")

    json_path, best = write_best_model(table, winner)
    print(f"\nWinning model ({SELECTION_RULE}) -> {best['method']} ({best['n_runs']} runs): "
          f"{best['infiltration_ach']} ACH, {best['lighting_w_per_m2']} W/m2, GL14 pass={best['gl14_pass']}")

    fig = make_figure(grid_cases, table, best_scipy, winner)
    monthly_fig = make_monthly_figure(grid_best, best_scipy, table, winner)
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
    print(f"PASS: {METHOD_LABEL} meets Guideline 14 monthly limits ({GL14_TEXT} on both fuels).")
    print(f"PASS: best_model.json written with the winning model ({best['method']}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
