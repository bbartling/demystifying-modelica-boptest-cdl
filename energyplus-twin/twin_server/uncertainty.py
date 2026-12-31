"""How far may a measurement and a simulation differ before the difference means something?

A simulated node temperature is an instant value without error. A sensor is slow, late, rounded and a little wrong, and the model has errors of
its own. This module puts numbers on both and compares the difference with them. It names what could explain a difference; it never names a fault.
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any, Iterable, Mapping, Sequence

from . import clock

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
            "causes": CAUSES, "verdicts": VERDICTS, "interval_states": STATES,
            "rule": "A difference is a finding only when it is larger than its uncertainty in every interval for a set time. A missing, late or bad reading ends the count. The cause stays open until a test decides."}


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


def best_shift(measured: Sequence[float | None], expected: Sequence[float | None], most: int) -> dict[str, Any]:
    """Whole steps by which the measurement is later than expected, from the smallest spread of the difference. It looks back over the whole
    series, so it helps to explain an episode and takes no part in the decision about it. Gaps stay gaps: only pairs with both values count."""
    n = len(measured)
    most = min(most, (n - 2) // 3)
    if most < 1:
        return {"steps": 0, "spread_now": None, "spread_best": None}
    rows = [i for i in range(most, n - most) if measured[i] is not None and all(v is not None for v in expected[i - most:i + most + 1])]
    if len(rows) < 3:
        return {"steps": 0, "spread_now": None, "spread_best": None}

    def spread(k: int) -> float:
        gap = [measured[i] - expected[i - k] for i in rows]
        mean = math.fsum(gap) / len(gap)
        return math.sqrt(math.fsum((g - mean) ** 2 for g in gap) / len(gap))

    table = {k: spread(k) for k in range(-most, most + 1)}
    k = min(table, key=lambda s: (table[s], abs(s)))
    return {"steps": k, "spread_now": round(table[0], 5), "spread_best": round(table[k], 5)}


STATES = {
    "over": "larger than the uncertainty", "within": "inside the uncertainty", "missing": "no reading for this interval", "not_arrived": "a reading exists and had not arrived at known_at",
    "invalid": "the source marked the reading as not good, or it is no number", "held": "an older reading stood in; it is no new evidence", "future": "the interval ends after known_at",
    "no_simulation": "no simulated value", "settling": "the state of the modelled sensor is not known yet, at the start and after a gap in the simulation",
}
VERDICTS = {
    "sustained exceedance": "The difference was larger than its uncertainty in every interval for at least the set time.",
    "pending exceedance": "The difference is larger than its uncertainty now, and not yet for the set time. Wait for more intervals.",
    "brief exceedance": "The difference was larger than its uncertainty for a while, and never for the set time.",
    "within uncertainty": "The data do not show a difference. That does not prove that there is none: a large uncertainty hides small faults.",
    "insufficient data": "There are too few good readings in a row to decide. This is no sign that the building and the model agree.",
}


def regular(values: Sequence[float | None], what: str) -> list[float | None]:
    for v in values:
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)):
            raise ValueError(f"{what} must hold finite numbers, and null for every interval without one")
    return list(values)


def residuals(measured: Sequence[float | None], simulated: Sequence[float | None], dt_s: float, budget: Mapping[str, Any], sensor: Mapping[str, float] | None = None, clock_s: float = 0.0,
              hold_s: float = 900.0, max_shift_s: float = 600.0) -> dict[str, Any]:
    """For series with one place for every interval. None marks a gap; leaving an interval out would join what was apart."""
    m, s = regular(measured, "measured"), regular(simulated, "simulated")
    return {**_judge(m, s, ["ok" if v is not None else "missing" for v in m], dt_s, budget, sensor, clock_s, hold_s, max_shift_s), "basis": "regular series: one value or null for every interval, none left out", "known_at": None}


def residuals_at(measured: Iterable[Mapping[str, Any]], simulated: Iterable[Mapping[str, Any]], start: dt.datetime, dt_s: int, count: int, budget: Mapping[str, Any], sensor: Mapping[str, float] | None = None,
                 clock_s: float = 0.0, hold_s: float = 900.0, max_shift_s: float = 600.0, known_at: dt.datetime | None = None, max_age_s: float = 0) -> dict[str, Any]:
    """For readings with times. clock.align puts them into the intervals of the run; known_at leaves out what had not arrived by then."""
    m = clock.align(measured, start, dt_s, count, known_at, max_age_s)
    s = clock.align(simulated, start, dt_s, count)
    future = [known_at is not None and clock.parse_utc(row["end"]) > known_at for row in m]
    states = ["future" if f else "not_arrived" if row["quality"] == "missing" and row["not_yet_arrived"] else row["quality"] for f, row in zip(future, m)]
    # A simulated value after known_at was not known either.
    out = _judge([None if q != "ok" else row["value"] for q, row in zip(states, m)], [None if f or row["quality"] != "ok" else row["value"] for f, row in zip(future, s)], states,
                 dt_s, budget, sensor, clock_s, hold_s, max_shift_s)
    for row, a in zip(out["series"], m):
        row["end"] = a["end"]
    for e in (*out["episodes"], *out["spans"]):
        e["from"], e["to"] = (m[e["from_step"]]["end"], m[e["to_step"]]["end"])
    return {**out, "basis": "readings with times, put into intervals (start, end]", "known_at": known_at.isoformat() if known_at else None,
            "readings": {"duplicates": sum(r["duplicates"] for r in m), "not_yet_arrived": sum(r["not_yet_arrived"] for r in m)}}


def _judge(m: list[float | None], s: list[float | None], quality: list[str], dt_s: float, budget: Mapping[str, Any], sensor: Mapping[str, float] | None, clock_s: float, hold_s: float,
           max_shift_s: float) -> dict[str, Any]:
    n = len(m)
    if n != len(s) or n < 3:
        raise ValueError("both series need the same number of intervals, three or more")
    if dt_s <= 0 or clock_s < 0 or hold_s < 0:
        raise ValueError("the step must be larger than zero; clock uncertainty and holding time can not be negative")
    base = combine(budget)
    # The sensor follows the simulated air without a break as long as the simulation has none, also where measurements are missing.
    expected: list[float | None] = [None] * n
    settle = [False] * n
    wait = 3 * float((sensor or {}).get("time_constant_s") or 0) + float((sensor or {}).get("delay_s") or 0)
    observe([], dt_s, sensor)  # refuses unknown properties, also when there is nothing to simulate
    i = 0
    while i < n:
        if s[i] is None:
            i += 1
            continue
        j = i
        while j < n and s[j] is not None:
            j += 1
        expected[i:j] = observe(s[i:j], dt_s, sensor)
        for k in range(i, min(j, i + math.ceil(wait / dt_s))):
            settle[k] = True
        i = j
    rows, sign = [], [0] * n
    for i in range(n):
        x, before = expected[i], expected[i - 1] if i else None
        state, gap, u = quality[i], None, None
        if state in ("ok",):
            if x is None:
                state = "no_simulation"
            elif settle[i] or (clock_s and before is None):
                state = "settling"  # without the value before, the effect of a clock error is not known either
            else:
                slope = (x - before) / dt_s if before is not None else 0.0  # from the past only
                u = math.hypot(base["standard"], abs(slope) * clock_s / math.sqrt(3))  # a fast change makes a small clock error large
                gap = m[i] - x
                state = "over" if abs(gap) > COVERAGE * u else "within"
                sign[i] = (1 if gap > 0 else -1) if state == "over" else 0
        rows.append({"state": state, "expected": None if x is None else round(x, 5), "residual": None if gap is None else round(gap, 5),
                     "expanded_uncertainty": None if u is None else round(COVERAGE * u, 5), "ratio": round(gap / u, 3) if u else None})
    evidence = [r["state"] in ("over", "within") for r in rows]
    last = max((i for i in range(n) if rows[i]["state"] != "future"), default=-1)
    episodes, begin = [], None
    for i in range(n + 1):
        now = sign[i] if i < n else 0
        if begin is not None and now != sign[begin]:
            part, lasted = [r["residual"] for r in rows[begin:i]], (i - begin) * dt_s
            ended = i > last
            episodes.append({"from_step": begin, "to_step": i - 1, "duration_s": lasted, "mean": round(math.fsum(part) / len(part), 5), "largest": max(part, key=abs),
                             "state": "sustained" if lasted >= hold_s else "pending" if ended else "brief", "ended_by": None if ended else rows[i]["state"]})
            begin = None
        if begin is None and now:
            begin = i
    longest = run = 0
    for good in evidence:
        run = run + 1 if good else 0
        longest = max(longest, run)
    kinds = {e["state"] for e in episodes}
    enough = longest * dt_s >= hold_s and longest > 0
    verdict = ("sustained exceedance" if "sustained" in kinds else "pending exceedance" if "pending" in kinds else "insufficient data" if not enough else "brief exceedance" if kinds else "within uncertainty")
    gaps = [r["residual"] for r in rows if r["residual"] is not None]
    mean = math.fsum(gaps) / len(gaps) if gaps else None
    spread = math.sqrt(math.fsum((g - mean) ** 2 for g in gaps) / len(gaps)) if gaps else None
    shift = best_shift([v if e else None for v, e in zip(m, evidence)], expected, int(max_shift_s // dt_s))
    spans = [e for e in episodes if e["state"] == "sustained"]
    hints = []
    if spans:
        if shift["steps"] and shift["spread_now"] and shift["spread_best"] < 0.7 * shift["spread_now"]:
            hints += ["clock error", "sensor response or transport delay"]
        if abs(mean) > 3 * spread:
            hints += ["measurement error", "model parameter error"]
        if not hints:
            hints = ["model parameter error", "different control sequence", "mechanical degradation", "air balance"]
        if "solver" not in budget:
            hints.append("numerical error")
    return {"verdict": verdict, "meaning": VERDICTS[verdict], "attribution": None, "hold_s": hold_s, "spans": spans, "episodes": episodes,
            "coverage": {"intervals": n, "with_evidence": sum(evidence), "share": round(sum(evidence) / n, 4), "longest_in_a_row_s": longest * dt_s, "states": {k: c for k in STATES if (c := sum(r["state"] == k for r in rows))}},
            "share_over": round(sum(map(bool, sign)) / sum(evidence), 4) if any(evidence) else None, "mean": None if mean is None else round(mean, 5), "spread": None if spread is None else round(spread, 5),
            "budget": base, "shift": {**shift, "seconds": shift["steps"] * dt_s, "note": "from the whole series, afterwards"}, "possible_causes": [c for c in CAUSES if c["cause"] in hints], "series": rows,
            "note": "This is a decision about size and time, not a proof. No fault is named here. A cause needs a test of its own."}
