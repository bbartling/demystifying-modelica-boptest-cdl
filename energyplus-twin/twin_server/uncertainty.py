"""How far may a measurement and a simulation differ before the difference means something?

A simulated node temperature is an instant value without error. A sensor is slow, late, rounded and a little wrong, and the model has errors of
its own. This module puts numbers on both and compares the difference with them. It names what could explain a difference; it never names a fault.
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

COVERAGE = 2.0  # about 95 % for a normal distribution
DIVISOR = {"half_width": math.sqrt(3), "step": math.sqrt(12), "limit_95": 2.0, "standard": 1.0}
SOURCES = {
    "accuracy": ("measurement", "half_width", "Limits in the data sheet."), "resolution": ("measurement", "step", "Smallest step of the value, also the change-of-value setting."),
    "drift": ("measurement", "half_width", "Possible change since the last calibration."), "calibration": ("measurement", "limit_95", "Uncertainty on the calibration certificate."),
    "location": ("measurement", "half_width", "Difference between the place of the sensor and the simulated air: height, wall, sun, mixing in a duct."),
    "weather": ("model", "limit_95", "Effect of wrong or distant weather on this value."), "parameters": ("model", "limit_95", "Effect of uncertain model parameters, for example from the calibration residuals."),
    "equipment": ("model", "limit_95", "Effect of the difference between the equipment and its curves."), "occupancy": ("model", "limit_95", "Effect of unknown people and plug loads."),
    "schedule": ("model", "limit_95", "Effect of unknown operating times."), "solver": ("solver", "standard", "Difference between two timesteps or algorithms, from a sensitivity experiment."),
}
CAUSES = [
    {"cause": "measurement error", "looks_like": "a constant offset, also when the equipment is off", "test": "Compare with a reference instrument at the same place."},
    {"cause": "clock error", "looks_like": "the same shape earlier or later", "test": "Compare the time of a switching event in both clocks."},
    {"cause": "sensor response or transport delay", "looks_like": "a later and flatter curve after every change", "test": "Record a step change; enter time constant and delay."},
    {"cause": "model parameter error", "looks_like": "a difference that follows weather, sun or load for days", "test": "Look at periods with one driver at a time."},
    {"cause": "numerical error", "looks_like": "a difference that changes with the timestep", "test": "Repeat at half the timestep."},
    {"cause": "different control sequence", "looks_like": "a difference that starts and ends with a command", "test": "Compare requested, applied and measured commands."},
    {"cause": "mechanical degradation", "looks_like": "full command and too little effect, growing over weeks", "test": "Measure flow and entering and leaving temperatures at a steady load."},
    {"cause": "air balance", "looks_like": "one zone too warm while its neighbour is too cold, at normal commands", "test": "Measure the air flow of both terminals."},
]


def framework() -> dict[str, Any]:
    return {"schema": "twin-uncertainty/v1", "coverage_factor": COVERAGE, "sources": [{"id": k, "group": g, "given_as": d, "meaning": m} for k, (g, d, m) in SOURCES.items()],
            "given_as": {"half_width": "limits plus or minus this value, evenly likely", "step": "size of one step", "limit_95": "95 % limits", "standard": "one standard deviation"},
            "sensor_model": {"time_constant_s": "first-order response", "delay_s": "transport and sampling delay", "offset": "known correction, added to the simulated value", "resolution": "rounding step"},
            "causes": CAUSES, "rule": "A difference is a finding only when it is larger than its uncertainty for a set time. The cause stays open until a test decides."}


def combine(budget: Mapping[str, Any]) -> dict[str, Any]:
    """Standard uncertainties of independent sources, added as squares. A value is a number, or {value, given_as}."""
    rows, groups = [], {"measurement": 0.0, "model": 0.0, "solver": 0.0}
    for name, entry in budget.items():
        if name not in SOURCES:
            raise ValueError(f"unknown source of uncertainty {name}; use {', '.join(SOURCES)}")
        group, usual, _ = SOURCES[name]
        value, given = (entry["value"], entry.get("given_as") or usual) if isinstance(entry, Mapping) else (entry, usual)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0 or given not in DIVISOR:
            raise ValueError(f"{name} must be a number that is not negative, given as one of {', '.join(DIVISOR)}")
        u = value / DIVISOR[given]
        groups[group] += u * u
        rows.append({"source": name, "group": group, "value": value, "given_as": given, "standard": round(u, 6)})
    total = math.sqrt(sum(groups.values()))
    return {"sources": rows, "groups": {k: round(math.sqrt(v), 6) for k, v in groups.items()}, "standard": total, "expanded": COVERAGE * total, "missing": [k for k in SOURCES if k not in budget]}


def observe(values: Sequence[float], dt_s: float, sensor: Mapping[str, float] | None = None) -> list[float]:
    """What a sensor would report for this simulated series. The first value counts as steady before the series."""
    sensor = sensor or {}
    unknown = sorted(set(sensor) - {"time_constant_s", "delay_s", "offset", "resolution"})
    if unknown:
        raise ValueError(f"unknown sensor property {', '.join(unknown)}; known: time_constant_s, delay_s, offset, resolution")
    tau, delay, step = (float(sensor.get(k) or 0) for k in ("time_constant_s", "delay_s", "resolution"))
    if dt_s <= 0 or min(tau, delay, step) < 0:
        raise ValueError("time step, time constant, delay and resolution can not be negative, and the time step not zero")
    out, state = [], values[0] if values else 0.0
    # Exact for a value that changes linearly within a step.
    keep = math.exp(-dt_s / tau) if tau else 0.0
    ramp = (tau / dt_s) * (1 - keep) if tau else 0.0
    before = state
    for i in range(len(values)):
        at = i - delay / dt_s
        low = math.floor(at)
        x = values[0] if at <= 0 else values[low] + (at - low) * (values[min(low + 1, len(values) - 1)] - values[low])
        if tau:
            state = keep * state + (ramp - keep) * before + (1 - ramp) * x if i else x
        else:
            state = x
        before = x
        y = state + float(sensor.get("offset") or 0)
        out.append(round(y / step) * step if step else y)
    return out


def best_shift(measured: Sequence[float], expected: Sequence[float], most: int) -> dict[str, Any]:
    """Whole steps by which the measurement is later than expected, from the smallest spread of the difference."""
    n = len(measured)

    def spread(k: int) -> float:
        gap = [measured[i] - expected[i - k] for i in range(most, n - most)]
        mean = math.fsum(gap) / len(gap)
        return math.sqrt(math.fsum((g - mean) ** 2 for g in gap) / len(gap))

    most = min(most, (n - 2) // 3)
    if most < 1:
        return {"steps": 0, "spread_now": None, "spread_best": None}
    table = {k: spread(k) for k in range(-most, most + 1)}
    k = min(table, key=lambda s: (table[s], abs(s)))
    return {"steps": k, "spread_now": round(table[0], 5), "spread_best": round(table[k], 5)}


def residuals(measured: Sequence[float], simulated: Sequence[float], dt_s: float, budget: Mapping[str, Any], sensor: Mapping[str, float] | None = None, clock_s: float = 0.0,
              hold_s: float = 900.0, max_shift_s: float = 600.0) -> dict[str, Any]:
    """Difference of two aligned series with its uncertainty at every step."""
    if len(measured) != len(simulated) or len(measured) < 3:
        raise ValueError("both series need the same length, three values or more")
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (*measured, *simulated)):
        raise ValueError("both series must hold finite numbers; leave out gaps on both sides")
    if clock_s < 0 or hold_s < 0:
        raise ValueError("clock uncertainty and holding time can not be negative")
    base, expected = combine(budget), observe(simulated, dt_s, sensor)
    n = len(measured)
    rows, over = [], []
    for i in range(n):
        a, b = max(0, i - 1), min(n - 1, i + 1)
        slope = (expected[b] - expected[a]) / ((b - a) * dt_s)
        timing = abs(slope) * clock_s / math.sqrt(3)  # a fast change makes a small clock error large
        u = math.hypot(base["standard"], timing)
        gap = measured[i] - expected[i]
        rows.append({"expected": round(expected[i], 5), "residual": round(gap, 5), "expanded_uncertainty": round(COVERAGE * u, 5), "ratio": round(gap / u, 3) if u else None})
        over.append(abs(gap) > COVERAGE * u)
    need, spans, begin = max(1, math.ceil(hold_s / dt_s)), [], None
    for i, flag in enumerate((*over, False)):
        if flag and begin is None:
            begin = i
        elif not flag and begin is not None:
            if i - begin >= need:
                part = [r["residual"] for r in rows[begin:i]]
                spans.append({"from_step": begin, "to_step": i - 1, "duration_s": (i - begin) * dt_s, "mean": round(math.fsum(part) / len(part), 5), "largest": max(part, key=abs)})
            begin = None
    gaps = [r["residual"] for r in rows]
    mean = math.fsum(gaps) / n
    spread = math.sqrt(math.fsum((g - mean) ** 2 for g in gaps) / n)
    shift = best_shift(measured, expected, int(max_shift_s // dt_s))
    late = shift["steps"] and shift["spread_now"] and shift["spread_best"] < 0.7 * shift["spread_now"]
    hints = []
    if spans:
        if late:
            hints += ["clock error", "sensor response or transport delay"]
        if abs(mean) > 3 * spread:
            hints += ["measurement error", "model parameter error"]
        if not hints:
            hints = ["model parameter error", "different control sequence", "mechanical degradation", "air balance"]
        if "solver" not in budget:
            hints.append("numerical error")
    return {"verdict": "unexplained difference" if spans else "within uncertainty", "attribution": None, "spans": spans, "share_over": round(sum(over) / n, 4), "mean": round(mean, 5), "spread": round(spread, 5),
            "budget": base, "shift": {**shift, "seconds": shift["steps"] * dt_s}, "possible_causes": [c for c in CAUSES if c["cause"] in hints], "series": rows,
            "note": "No fault is named here. A cause needs a test of its own." if spans else f"Some values differ by more than the uncertainty, but never for {hold_s:g} s in a row." if any(over) else "The data do not show a difference. That does not prove that there is none: a large uncertainty hides small faults."}
