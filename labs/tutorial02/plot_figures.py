"""Published open-loop figure for the zone-temperature deadband bench test.

OpenModelica is not required. The schedule matches ThermostatTest.mo.
No Modelica plant / heat-balance curves.

Default write path is gitignored results/. Pass --update-images to refresh
the tracked copy under images/.
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from house_setpoint import load_house_setpoints
from cdl_mo import hysteresis_band_k

HALF_WIDTH = hysteresis_band_k()

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
IMAGES = ROOT / "images"
PLOT_NAME = "thermostat_open_loop.png"
# Always house.json — unit tests must not depend on generated G36 results.
T_SET = float(load_house_setpoints()["heating_setpoint_c"])


def heating_command(offset, heating):
    """CDL hysteresis: strict inequalities, memory between the thresholds."""
    error = -offset
    if error > HALF_WIDTH:
        return True
    if error < -HALF_WIDTH:
        return False
    return heating


def open_loop_schedule(stop=540, dt=1.0):
    """ThermostatTest.mo deadband bench and the heating command it produces."""
    bands = [HALF_WIDTH * n for n in (0, -2, 0, 2, 0, -1, -2, 1, 2)]
    times, temps, commands = [], [], []
    heating = False
    t = 0.0
    while t <= stop + 1e-9:
        offset = bands[min(int(t // 60), len(bands) - 1)]
        heating = heating_command(offset, heating)
        times.append(t)
        temps.append(T_SET + offset)
        commands.append(1.0 if heating else 0.0)
        t += dt
    return times, temps, commands


def default_plot_dir() -> Path:
    return RESULTS


def plot_open_loop(*, update_tracked: bool = False) -> Path:
    times, temps, commands = open_loop_schedule()
    out_dir = default_plot_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    fig, (ax_t, ax_c) = plt.subplots(2, 1, figsize=(9, 6), sharex=True)
    ax_t.plot(times, temps, "b-")
    ax_t.axhline(T_SET, color="0.4", ls="--", label="setpoint")
    ax_t.axhline(T_SET - HALF_WIDTH, color="0.6", ls=":", label="switching thresholds")
    ax_t.axhline(T_SET + HALF_WIDTH, color="0.6", ls=":")
    ax_t.set_ylabel("Room temperature (C)")
    ax_t.legend(loc="upper right", fontsize=8)
    ax_t.set_title("Open-loop CDL test: scripted room temperature")
    ax_c.step(times, commands, where="post", color="C3")
    ax_c.set_ylabel("Heating command")
    ax_c.set_xlabel("Time (s)")
    ax_c.set_ylim(-0.05, 1.05)
    fig.tight_layout()
    out = out_dir / PLOT_NAME
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print(f"Wrote {out}")
    if update_tracked:
        IMAGES.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out, IMAGES / PLOT_NAME)
        print(f"PASS: refreshed tracked {IMAGES / PLOT_NAME}")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--update-images",
        action="store_true",
        help="Also copy the figure into tracked images/ (default: results/ only)",
    )
    args = parser.parse_args(argv)
    times, temps, commands = open_loop_schedule()
    changes = []
    previous = commands[0]
    for t, command in zip(times, commands):
        if command != previous:
            changes.append(t)
            previous = command
    if changes != [60.0, 180.0, 360.0, 480.0]:
        raise SystemExit(f"Unexpected open-loop switches: {changes}")
    plot_open_loop(update_tracked=args.update_images)
    print("PASS: Lesson 2 open-loop figure")


if __name__ == "__main__":
    main()
