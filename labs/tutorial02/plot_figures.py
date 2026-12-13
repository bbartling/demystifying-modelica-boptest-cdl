"""Published open-loop figure for the CDL thermostat staircase.

OpenModelica is not required. The schedule matches ThermostatTest.mo.
No Modelica plant / heat-balance curves.
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from house_setpoint import load_house_setpoints

ROOT = Path(__file__).resolve().parent
IMAGES = ROOT / "images"
# Always house.json — unit tests must not depend on generated G36 results.
T_SET = float(load_house_setpoints()["heating_setpoint_c"])


def heating_command(offset, heating):
    """CDL hysteresis: strict inequalities, memory between the thresholds."""
    error = -offset
    if error > 0.5:
        return True
    if error < -0.5:
        return False
    return heating


def open_loop_schedule(stop=540, dt=1.0):
    """ThermostatTest.mo staircase and the heating command it produces."""
    bands = (0, -1, 0, 1, 0, -0.5, -1, 0.5, 1)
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


def plot_open_loop():
    times, temps, commands = open_loop_schedule()
    IMAGES.mkdir(exist_ok=True)
    fig, (ax_t, ax_c) = plt.subplots(2, 1, figsize=(9, 6), sharex=True)
    ax_t.plot(times, temps, "b-")
    ax_t.axhline(T_SET, color="0.4", ls="--", label="setpoint")
    ax_t.axhline(T_SET - 0.5, color="0.6", ls=":", label="deadband")
    ax_t.axhline(T_SET + 0.5, color="0.6", ls=":")
    ax_t.set_ylabel("Room temperature (C)")
    ax_t.legend(loc="upper right", fontsize=8)
    ax_t.set_title("Open-loop CDL test: scripted room temperature")
    ax_c.step(times, commands, where="post", color="C3")
    ax_c.set_ylabel("Heating command")
    ax_c.set_xlabel("Time (s)")
    ax_c.set_ylim(-0.05, 1.05)
    fig.tight_layout()
    out = IMAGES / "thermostat_open_loop.png"
    fig.savefig(out, dpi=150)
    plt.close(fig)
    print(f"Wrote {out}")
    return out


def main():
    times, temps, commands = open_loop_schedule()
    changes = []
    previous = commands[0]
    for t, command in zip(times, commands):
        if command != previous:
            changes.append(t)
            previous = command
    if changes != [60.0, 180.0, 360.0, 480.0]:
        raise SystemExit(f"Unexpected open-loop switches: {changes}")
    plot_open_loop()
    print("PASS: Lesson 2 open-loop figure")


if __name__ == "__main__":
    main()
