"""Published figures for the CDL thermostat and the closed-loop house.

OpenModelica is not required. The open-loop staircase is the input in
ThermostatTest.mo. The heating command is the hysteresis the lesson checks:
error = setpoint - room, turn on only when error > 0.5 K, turn off only when
error < -0.5 K, and start off. The closed-loop curves are the exact solution
of HouseClosedLoop.mo using Lesson 02's envelope UA and C and the 5 kW heater.
SciPy is not used, and EnergyPlus is not called.
"""
import math
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "tutorial02"))
from house_rc import HOUSE, capacitance, envelope  # noqa: E402

IMAGES = ROOT / "images"
# Weather-file cold 0.4th percentile quoted throughout Lesson 04. The heater
# size below is the same 500 W round-up house_rc.py applies to UA * (21 - T).
T_DESIGN = -20.0
T_SET = HOUSE["heating_setpoint_c"]
Q_HEATER = 5000.0
LOWER, UPPER = T_SET - 0.5, T_SET + 0.5


def house_ua_c():
    rows, _attic = envelope()
    ua = sum(row[3] for row in rows)
    c = sum(value for _name, value in capacitance())
    return ua, c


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


def stroke_seconds(tau, start, end, equilibrium):
    return tau * math.log((start - equilibrium) / (end - equilibrium))


def closed_loop_trace(ua, c, t_out, hours):
    """Exact pieces of C dT/dt = UA (T_out - T) + Q, with the thermostat memory."""
    tau = c / ua
    eq_on = t_out + Q_HEATER / ua
    stop = hours * 3600.0
    t = 0.0
    temp = 18.0
    heating = True
    times = [0.0]
    temps = [18.0]
    commands = [1.0]
    switches = []
    while t < stop - 1e-9:
        if heating:
            target = UPPER if temp >= LOWER - 1e-9 else LOWER
            eq = eq_on
        else:
            target = LOWER
            eq = t_out
        duration = stroke_seconds(tau, temp, target, eq)
        t_end = min(stop, t + duration)
        # A few samples per stroke keep the exponential visible without a solver.
        steps = max(2, int(math.ceil((t_end - t) / 60.0)))
        for i in range(1, steps + 1):
            ti = t + (t_end - t) * i / steps
            value = eq + (temp - eq) * math.exp(-(ti - t) / tau)
            times.append(ti)
            temps.append(value)
            commands.append(1.0 if heating else 0.0)
        reached = t_end >= t + duration - 1e-6
        t = t_end
        if not reached:
            break
        temp = target
        if heating and target == LOWER:
            continue
        heating = not heating
        switches.append(t)
    return {"time": times, "temp": temps, "heating": commands, "switches": switches, "tau": tau, "eq_on": eq_on}


def reference_metrics(ua, c):
    """Recovery, cycle and duty the Lesson 04 README quotes for both outdoor cases."""
    tau = c / ua
    rows = {}
    for label, t_out, hours in (("mild", 0.0, 48.0), ("cold", T_DESIGN, 96.0)):
        eq = t_out + Q_HEATER / ua
        heat_s = stroke_seconds(tau, LOWER, UPPER, eq)
        coast_s = stroke_seconds(tau, UPPER, LOWER, t_out)
        recovery = stroke_seconds(tau, 18.0, LOWER, eq)
        # The runner reports the first one-minute sample inside the band.
        sample = math.ceil(recovery / 60.0 - 1e-9) * 60.0
        trace = closed_loop_trace(ua, c, t_out, hours)
        # i=0 is the first arrival at the upper threshold (heater turns off).
        # Odd indices are the later turn-on edges. Full cycles sit between those.
        cycle_starts = [t for i, t in enumerate(trace["switches"]) if i % 2 == 1]
        cycles = max(0, len(cycle_starts) - 1)
        span = cycle_starts[-1] - cycle_starts[0] if cycles else float("nan")
        rows[label] = {
            "recovery_h": sample / 3600.0,
            "continuous_recovery_h": recovery / 3600.0,
            "cycle_h": (heat_s + coast_s) / 3600.0,
            "duty": heat_s / (heat_s + coast_s),
            "cycles": cycles,
            "span_h": span / cycles / 3600.0 if cycles else float("nan"),
            "heat_loss_W": ua * (T_SET - t_out),
        }
    return rows


def assert_reference(ua, c, metrics):
    if abs(ua - 116.033582) > 1e-4 or abs(c - 15_288_480) > 1:
        raise SystemExit(f"Envelope UA/C changed: {ua}, {c}")
    if abs(ua * (T_SET - T_DESIGN) - 4757.377) > 0.01:
        raise SystemExit("Design load no longer matches the 4,757 W lesson value")
    mild, cold = metrics["mild"], metrics["cold"]
    checks = (
        (mild["recovery_h"], 3.85, 0.011),
        (mild["cycle_h"], 3.40, 0.011),
        (mild["duty"], 0.487, 0.001),
        (mild["cycles"], 11, 0),
        (cold["recovery_h"], 24.73, 0.011),
        (cold["cycle_h"], 18.74, 0.011),
        (cold["duty"], 0.952, 0.001),
        (cold["cycles"], 2, 0),
        (round(cold["heat_loss_W"]), 4757, 0),
    )
    for got, want, tol in checks:
        if abs(got - want) > tol:
            raise SystemExit(f"Closed-loop metric {got} != {want} (tol {tol})")


def save(fig, name):
    IMAGES.mkdir(exist_ok=True)
    fig.savefig(IMAGES / name, dpi=150)
    plt.close(fig)


def plot():
    ua, c = house_ua_c()
    metrics = reference_metrics(ua, c)
    assert_reference(ua, c, metrics)

    times, temps, commands = open_loop_schedule()
    fig, axes = plt.subplots(2, 1, figsize=(11, 6.2), sharex=True)
    axes[0].step(times, temps, where="post", color="royalblue", label="Room (test input)")
    axes[0].axhline(T_SET, color="black", label=f"Setpoint {T_SET:.0f} C")
    axes[0].axhline(LOWER, color="gray", linestyle="--", label="20.5 / 21.5 C deadband")
    axes[0].axhline(UPPER, color="gray", linestyle="--")
    axes[0].set_ylabel("Temperature (C)")
    axes[0].set_title("Open-loop CDL thermostat test (ThermostatTest input, hysteresis output)")
    axes[0].legend(loc="lower right")
    axes[0].grid(alpha=0.3)
    axes[1].step(times, commands, where="post", color="darkorange")
    axes[1].set_yticks([0, 1], ["OFF", "ON"])
    axes[1].set_xlabel("Seconds")
    axes[1].set_ylabel("Heating")
    axes[1].set_title("Heating command: switches at 60, 180, 360 and 480 s")
    axes[1].grid(alpha=0.3)
    fig.tight_layout()
    save(fig, "thermostat_open_loop.png")

    fig, axes = plt.subplots(2, 1, figsize=(11, 7.2), sharey=False)
    for ax, (label, t_out, hours, title) in zip(axes, (
        ("mild", 0.0, 48.0, "Mild day, outdoor 0 C"),
        ("cold", T_DESIGN, 96.0, "Cold sizing case, outdoor -20.0 C"),
    )):
        trace = closed_loop_trace(ua, c, t_out, hours)
        row = metrics[label]
        ax.plot([t / 3600 for t in trace["time"]], trace["temp"], color="royalblue", label="Room")
        ax.axhline(LOWER, color="gray", linestyle="--", label="20.5 / 21.5 C")
        ax.axhline(UPPER, color="gray", linestyle="--")
        ax.set_title(
            f"{title}: recovery {row['recovery_h']:.2f} h, "
            f"cycle {row['cycle_h']:.2f} h, duty {row['duty']:.3f}"
        )
        ax.set_ylabel("Temperature (C)")
        ax.grid(alpha=0.3)
        ax.legend(loc="lower right")
    axes[1].set_xlabel("Hours")
    fig.tight_layout()
    save(fig, "closed_loop.png")
    print("PASS: Lesson 4 figures")
    for label, row in metrics.items():
        print(f"  {label}: recovery {row['recovery_h']:.2f} h, "
              f"{row['cycles']} cycles of {row['cycle_h']:.2f} h, duty {row['duty']:.3f}")
    return metrics


if __name__ == "__main__":
    plot()
