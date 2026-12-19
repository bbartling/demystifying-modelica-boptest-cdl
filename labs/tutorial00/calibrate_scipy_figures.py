"""Comparison figures for grid search vs SciPy (Lesson 0)."""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from calibrate import CVRMSE_LIMIT, NMBE_LIMIT, RESULTS, ROOT
from calibrate_scipy_table import GRID_LABEL, METHOD_LABEL, run_label, short
from make_idf import BASELINE_ACH, BASELINE_LIGHTS_W_M2, TRUTH_ACH, TRUTH_LIGHTS_W_M2
from run_energyplus import monthly_from_hourly


def make_figure(grid_cases, table, history, best_scipy, winner, *, bounds, x0, gl14_text, gl14_limits):
    fig, axes = plt.subplots(2, 2, figsize=(15, 10.5))
    space, conv, cv_ax, nmbe_ax = axes[0, 0], axes[0, 1], axes[1, 0], axes[1, 1]
    rows = table.set_index("method")
    grid_row, scipy_row = rows.loc[f"{GRID_LABEL} (best)"], rows.loc[f"{METHOD_LABEL} (best)"]
    win_name = short(table.loc[winner, "method"])
    h = pd.DataFrame(history)
    sim = h[~h["reused"]]

    space.scatter(grid_cases["ach"], grid_cases["lights_w_m2"], marker="s", s=120,
                  facecolor="#c9d6ea", edgecolor="#1f4e9a", linewidth=1.5,
                  label=f"{GRID_LABEL} points ({len(grid_cases)} runs)", zorder=3)
    space.plot(h["ach"], h["lights_w_m2"], "-", color="#e07b00", linewidth=1.0, alpha=0.7, zorder=2)
    space.scatter(sim["ach"], sim["lights_w_m2"], s=30, color="#e07b00",
                  label=f"{METHOD_LABEL} trials ({len(sim)} runs)", zorder=4)
    space.scatter([x0[0]], [x0[1]], marker="o", s=190, facecolor="none", edgecolor="black",
                  linewidth=2, label=f"Start x0 = baseline ({x0[0]:.2f} ACH, {x0[1]:.1f} W/m2)", zorder=5)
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
    space.set_xlim(bounds[0][0] - 0.05, bounds[0][1] + 0.05)
    space.set_ylim(bounds[1][0] - 1.0, bounds[1][1] + 1.0)
    space.set_xlabel("Infiltration (ACH)")
    space.set_ylabel("Lighting power density (W/m2)")
    space.set_title("(a) Parameter space: grid points vs SciPy search path")
    space.grid(alpha=0.3)
    space.legend(loc="upper right", fontsize=8, framealpha=0.95, markerscale=0.7)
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
    conv.set_ylabel("Best score so far: electricity CV(RMSE), % (log)")
    conv.set_title("(b) Convergence: how many simulations each method needed")
    conv.set_xlim(0.5, max(len(sim), len(grid_cases)) + 0.5)
    conv.grid(alpha=0.3, which="both")
    conv.legend(loc="upper right", fontsize=8.5)

    labels = []
    for idx, row in table.iterrows():
        lab = run_label(row).replace(" (", "\n(")
        labels.append(lab + ("\nWINNER" if idx == winner else ""))
    xs = np.arange(len(table))
    w = 0.5
    for ax, kind, limit, ylabel, title in (
        (cv_ax, "cvrmse", CVRMSE_LIMIT, "Monthly CV(RMSE) % (log)", "(c) Electricity CV(RMSE)"),
        (nmbe_ax, "nmbe", NMBE_LIMIT, "Monthly |NMBE| % (log)", "(d) Electricity |NMBE|"),
    ):
        elec = table[f"elec_{kind}"].abs().to_numpy()
        signed_e = table[f"elec_{kind}"].to_numpy()
        fmt = "{:.2f}" if kind == "cvrmse" else "{:+.2f}"
        b1 = ax.bar(xs, elec, w, color="#1f77b4", label="Electricity")
        ax.bar_label(b1, labels=[fmt.format(v) for v in signed_e], fontsize=8, padding=2)
        ax.axhline(limit, color="red", linestyle="--", linewidth=1.3,
                   label=f"GL14 monthly limit {limit:g}% (hourly {gl14_limits['hourly'][kind + '_pct']:g}%)")
        ax.set_yscale("log")
        lo = max(elec.min() / 3, 0.01)
        ax.set_ylim(lo, max(elec.max(), limit) * 4)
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
        f"Winner: {win_name}\n{gl14_text} on electricity (12 synthetic monthly bills)",
        fontsize=13,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    out = RESULTS / "grid_vs_scipy.png"
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


def make_monthly_figure(bills, grid_best, best_scipy_row, monthly_by_key, table, winner, *, gl14_text):
    bills_df = bills.rename(columns={"electricity_kwh": "bill_kwh"})
    grid_tag = f"ach{grid_best['ach']:.2f}_lights{grid_best['lights_w_m2']:.0f}"
    grid_month = monthly_from_hourly(ROOT / "energyplus" / grid_tag / "output" / "eplusout.csv")
    base_month = monthly_from_hourly(ROOT / "energyplus" / "ach1.20_lights14" / "output" / "eplusout.csv")
    key = (round(float(best_scipy_row["ach"]), 6), round(float(best_scipy_row["lights_w_m2"]), 6))
    scipy_month = monthly_by_key[key]

    out_csv = bills_df[["month", "bill_kwh"]].copy()
    for name, frame in (("baseline", base_month), ("grid", grid_month), ("scipy", scipy_month)):
        out_csv[f"{name}_kwh"] = frame["electricity_kwh"].to_numpy()
    out_csv.round(3).to_csv(RESULTS / "monthly_fuel_comparison.csv", index=False)

    win_name = short(table.loc[winner, "method"])
    methods = (("Baseline", "baseline", "s:", "0.35"),
               (f"{GRID_LABEL} (best)", "grid", "^--", "#1f4e9a"),
               (f"{METHOD_LABEL} (best)", "scipy", "o-", "#d62728"))
    months = out_csv["month"].to_numpy()
    fig, ax = plt.subplots(1, 1, figsize=(13, 5.5))
    ax.bar(months, out_csv["bill_kwh"], color="0.82",
           label=f"Synthetic bills (annual {out_csv['bill_kwh'].sum():,.1f})", zorder=1)
    lines = [gl14_text]
    for method, name, style, color in methods:
        r = table[table["method"] == method].iloc[0]
        tag = run_label(r)
        if method == "Baseline":
            tag = f"Baseline ({r['best_ach']:.2f} ACH, {r['best_lights_w_m2']:.0f} W/m2)"
        else:
            tag += f": {r['best_ach']:.3f} ACH, {r['best_lights_w_m2']:.2f} W/m2"
        if short(method) == win_name:
            tag += " - WINNER"
        ax.plot(months, out_csv[f"{name}_kwh"], style, color=color, label=tag, zorder=3)
        nmbe, cv = r["elec_nmbe"], r["elec_cvrmse"]
        ok = abs(nmbe) <= NMBE_LIMIT and cv <= CVRMSE_LIMIT
        lines.append(f"{short(method)}: NMBE {nmbe:+.2f}%, CV(RMSE) {cv:.2f}% -> {'pass' if ok else 'FAIL'}")
    ax.set_ylabel("Electricity (kWh)")
    ax.grid(alpha=0.3)
    ax.text(0.5, 0.97, "\n".join(lines), transform=ax.transAxes, ha="center", va="top",
            fontsize=8.5, family="monospace",
            bbox=dict(boxstyle="round", facecolor="white", edgecolor="0.6", alpha=0.95), zorder=5)
    ax.set_ylim(0, out_csv[["bill_kwh", "baseline_kwh"]].to_numpy().max() * 1.6)
    ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=8.5, frameon=False)
    ax.set_xlabel("Month")
    ax.set_xticks(list(range(1, 13)))
    fig.suptitle("Lesson 00: monthly electricity, synthetic bills vs baseline vs grid vs SciPy\n"
                 f"Winner written to best_model.json: {win_name}", fontsize=13)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    out = RESULTS / "monthly_fuel_comparison.png"
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out