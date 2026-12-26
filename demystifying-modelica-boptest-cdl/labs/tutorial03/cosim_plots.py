"""Co-simulation CSV plots (gitignored results/ by default)."""
from __future__ import annotations

import shutil
from pathlib import Path

import cosim_config
from cosim_config import COSIM_PLOT_NAMES, DEADBAND_K, IMAGES, RESULTS
from cosim_parse import CosimCheckError, _fnum


def command_step_series(rows, key="heating"):
    if not rows:
        raise CosimCheckError("No co-simulation rows")
    xs = [_fnum(row, "t_start_s") / 3600.0 for row in rows]
    ys = [_fnum(row, key) for row in rows]
    xs.append(_fnum(rows[-1], "t_end_s") / 3600.0)
    ys.append(ys[-1])
    return xs, ys


def interval_heat_series(rows, key):
    xs = [_fnum(row, "t_start_s") / 3600.0 for row in rows]
    ys = [_fnum(row, key) / 1000.0 for row in rows]
    xs.append(_fnum(rows[-1], "t_end_s") / 3600.0)
    ys.append(ys[-1])
    return xs, ys


def default_plot_dir() -> Path:
    return RESULTS


def write_plots(
    rows,
    images: Path | None = None,
    *,
    update_tracked: bool = False,
):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    if not rows:
        raise RuntimeError("No co-simulation rows to plot")
    if any(not str(row.get("heat_mean_W", "")).strip() for row in rows):
        raise RuntimeError("Refusing to plot heating before SQL interval means are attached")
    out_dir = default_plot_dir() if images is None else Path(images)
    if out_dir.resolve() == IMAGES.resolve() and not update_tracked:
        raise RuntimeError(
            "Refusing to write plots into tracked images/ without update_tracked=True "
            "(use --update-images, or omit images= to write under results/)"
        )
    hours = [_fnum(row, "t_end_s") / 3600.0 for row in rows]
    out_dir.mkdir(parents=True, exist_ok=True)
    heat_x, heat_y = command_step_series(rows, "heating")
    cool_x, cool_y = command_step_series(rows, "cooling")
    breaks = [i for i in range(1, len(rows)) if rows[i].get("month") != rows[i - 1].get("month")]

    def mark_windows(ax):
        for i in breaks:
            ax.axvline(heat_x[i], color="black", linestyle="--", linewidth=1)
            ax.text(heat_x[i], 1.01, "  New weather period", transform=ax.get_xaxis_transform(), fontsize=8)

    fig, axes = plt.subplots(2, 1, figsize=(12, 7), sharex=True)
    axes[0].plot(hours, [_fnum(row, "outdoor_C") for row in rows], color="gray", linestyle="--", label="Outdoor at t_end")
    axes[0].plot(hours, [_fnum(row, "zone_C") for row in rows], color="royalblue", linewidth=1.4, label="ZONE ONE at t_end")
    heat_sp, cool_sp = cosim_config.TSET_HEAT_C, cosim_config.TSET_COOL_C
    axes[0].axhline(heat_sp - DEADBAND_K, color="black", linestyle="--", linewidth=0.8, label=f"{heat_sp:g}/{cool_sp:g} C setpoints ±{DEADBAND_K} K")
    axes[0].axhline(heat_sp + DEADBAND_K, color="black", linestyle="--", linewidth=0.8)
    axes[0].axhline(cool_sp - DEADBAND_K, color="teal", linestyle=":", linewidth=0.8)
    axes[0].axhline(cool_sp + DEADBAND_K, color="teal", linestyle=":", linewidth=0.8)
    axes[0].set_ylabel("Temperature (C)")
    axes[0].set_title("Lesson 01 house, CDL calls → packaged heat pump actuators")
    axes[0].grid(alpha=0.3)
    axes[0].legend(loc="best")
    axes[1].step(heat_x, heat_y, where="post", color="darkorange", label="CDL heating call")
    axes[1].step(cool_x, [y + 0.05 for y in cool_y], where="post", color="steelblue", label="CDL cooling call")
    mark_windows(axes[1])
    axes[1].set_yticks([0, 1], ["OFF", "ON"])
    axes[1].set_ylabel("CDL command")
    axes[1].set_xlabel("Hours from co-sim start (interval start, step held to the next start)")
    axes[1].grid(alpha=0.3)
    axes[1].legend(loc="best")
    fig.tight_layout()
    jan_path = out_dir / COSIM_PLOT_NAMES[0]
    fig.savefig(jan_path, dpi=150)
    plt.close(fig)

    rate_x, rate_y = interval_heat_series(rows, "heat_mean_W")
    fig, ax = plt.subplots(figsize=(12, 4.4))
    ax.step(heat_x, heat_y, where="post", color="darkorange", label="CDL heating (Boolean)")
    ax.step(cool_x, cool_y, where="post", color="steelblue", label="CDL cooling (Boolean)")
    mark_windows(ax)
    ax.set_xlabel("Simulated hours across separate weather periods")
    ax.set_ylabel("CDL command")
    ax.set_yticks([0, 1], ["OFF", "ON"])
    ax2 = ax.twinx()
    ax2.step(rate_x, rate_y, where="post", color="firebrick", alpha=0.9, label="SQL interval-mean heating (kW)")
    if any(str(row.get("cool_mean_W", "")).strip() for row in rows):
        cool_rate_x, cool_rate_y = interval_heat_series(rows, "cool_mean_W")
        ax2.step(cool_rate_x, cool_rate_y, where="post", color="cadetblue", alpha=0.7, label="SQL interval-mean cooling (kW)")
    ax2.set_ylabel("Sensible rate (kW)")
    ax.legend(loc="upper left")
    ax2.legend(loc="upper right")
    ax.set_title("CDL calls vs SQL interval-mean heat/cool")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    heat_path = out_dir / COSIM_PLOT_NAMES[1]
    fig.savefig(heat_path, dpi=150)
    plt.close(fig)
    paths = (jan_path, heat_path)
    if update_tracked:
        IMAGES.mkdir(parents=True, exist_ok=True)
        for path in paths:
            shutil.copy2(path, IMAGES / path.name)
        print(f"PASS: refreshed tracked images under {IMAGES}", flush=True)
    return paths