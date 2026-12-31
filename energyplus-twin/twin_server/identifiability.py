"""Which parameters can the available measurements really determine? Asked before fitting, so that nobody fits thirty numbers to twelve bills.

Every parameter is moved a little, the model is simulated, and the response is divided by the uncertainty of the measurement. Two parameters
with the same response can not be told apart, whatever the optimizer says.
"""
from __future__ import annotations

import math
import threading
from typing import Any, Callable, Iterable, Mapping, Sequence

from . import idf, model, study

MAX_PARAMETERS = 12
NOTICEABLE = 2.0  # response of one prior standard deviation, in units of the measurement uncertainty
TOO_ALIKE = 0.95
MAX_CONDITION = 30.0
PER_PARAMETER = 5  # independent observations for each fitted parameter

TIERS = [
    {"tier": 0, "name": "Monthly bills", "data": ["monthly electricity", "monthly gas"], "most_parameters": 2, "eligible": ["one constant electric load", "one weather-dependent term, such as infiltration"],
     "fixed": ["all schedules", "all setpoints", "capacities", "U-values", "convection and solver settings"], "next_measurement": "Hourly electricity from the utility meter. It separates a night load from a day load."},
    {"tier": 1, "name": "Hourly building electricity", "data": ["interval electricity", "monthly gas"], "most_parameters": 4, "eligible": ["night and day electric load", "start and stop of operation", "one weather-dependent term"],
     "fixed": ["terminal flows", "coil capacities", "thermal mass"], "next_measurement": "Zone air temperatures and local outdoor temperature."},
    {"tier": 2, "name": "Weather and zone temperatures", "data": ["outdoor temperature", "zone temperatures"], "most_parameters": 6, "eligible": ["effective thermal mass", "envelope heat loss or infiltration, not both", "solar gain of one orientation"],
     "fixed": ["equipment efficiency", "terminal flows"], "next_measurement": "Setpoints and equipment status, so that a temperature can be traced to a command."},
    {"tier": 3, "name": "Schedules, setpoints and status", "data": ["setpoints", "equipment status"], "most_parameters": 8, "eligible": ["schedules read from trends", "thermostat offset", "heating or cooling capacity in saturated hours"],
     "fixed": ["coil curves", "duct leakage"], "next_measurement": "Supply air temperature and air flow."},
    {"tier": 4, "name": "Air side trends", "data": ["supply air temperature", "valve and damper positions", "air flow"], "most_parameters": 12, "eligible": ["coil capacity or UA", "minimum terminal flows", "outdoor air fraction", "fan power curve"],
     "fixed": ["manufacturer curves without a measured load"], "next_measurement": "Heat meters or electric submeters of one unit."},
    {"tier": 5, "name": "Heat meters and submeters", "data": ["thermal energy", "submetered electricity"], "most_parameters": 12, "eligible": ["efficiency at several part loads", "pump and fan power", "loads by end use"],
     "fixed": ["whatever has been audited"], "next_measurement": "A season that was not used for fitting, for the final check."},
]


def gate(tier: int, observations: int, parameters: int) -> dict[str, Any]:
    """How many parameters may be fitted at all. A limit of the data, not of the optimizer."""
    if not 0 <= tier < len(TIERS):
        raise ValueError(f"tier must be from 0 to {len(TIERS) - 1}")
    allowed = min(TIERS[tier]["most_parameters"], observations // PER_PARAMETER)
    return {"tier": tier, "observations": observations, "requested": parameters, "allowed": allowed, "ok": parameters <= allowed,
            "reason": f"{observations} observations of tier {tier} support at most {allowed} parameters: {PER_PARAMETER} independent observations each, and {TIERS[tier]['most_parameters']} for this kind of data"}


# --- small linear algebra, because the service has no numpy -------------------------------------------
def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return math.fsum(x * y for x, y in zip(a, b))


def eigenvalues(matrix: list[list[float]]) -> list[float]:
    """Of a symmetric matrix, by Jacobi rotations, largest first."""
    a, n = [row[:] for row in matrix], len(matrix)
    for _ in range(100):
        off = max(((abs(a[i][j]), i, j) for i in range(n) for j in range(i)), default=(0.0, 0, 0))
        if off[0] <= 1e-14 * max(1e-300, max(abs(a[i][i]) for i in range(n))):
            break
        _, p, q = off
        theta = (a[q][q] - a[p][p]) / (2 * a[p][q])
        t = math.copysign(1, theta) / (abs(theta) + math.hypot(theta, 1))
        c = 1 / math.hypot(t, 1)
        s = t * c
        for k in range(n):
            a[k][p], a[k][q] = c * a[k][p] - s * a[k][q], s * a[k][p] + c * a[k][q]
        for k in range(n):
            a[p][k], a[q][k] = c * a[p][k] - s * a[q][k], s * a[p][k] + c * a[q][k]
    return sorted((a[i][i] for i in range(n)), reverse=True)


def inverse(matrix: list[list[float]]) -> list[list[float]]:
    n = len(matrix)
    a = [row[:] + [float(i == j) for j in range(n)] for i, row in enumerate(matrix)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(a[r][i]))
        a[i], a[p] = a[p], a[i]
        d = a[i][i]
        a[i] = [v / d for v in a[i]]
        for r in range(n):
            if r != i and a[r][i]:
                f = a[r][i]
                a[r] = [v - f * w for v, w in zip(a[r], a[i])]
    return [row[n:] for row in a]


def condition(columns: Sequence[Sequence[float]]) -> float:
    """Of the columns after each is scaled to length one. 1 is ideal; a large value means that some combination is invisible."""
    size = [math.sqrt(_dot(c, c)) for c in columns]
    if not columns or min(size) == 0:
        return math.inf
    values = eigenvalues([[_dot(a, b) / (x * y) for b, y in zip(columns, size)] for a, x in zip(columns, size)])
    return math.sqrt(values[0] / values[-1]) if values[-1] > 1e-14 * values[0] else math.inf


def analyse(names: Sequence[str], columns: Sequence[Sequence[float]], tier: int, observations: int | None = None) -> dict[str, Any]:
    """columns: response of every observation to one prior standard deviation of a parameter, divided by the measurement uncertainty."""
    if len(names) != len(columns) or not names or len({len(c) for c in columns}) != 1 or not columns[0]:
        raise ValueError("every parameter needs one response for each observation")
    if not all(math.isfinite(v) for c in columns for v in c):
        raise ValueError("responses must be finite")
    n = len(names)
    size = [math.sqrt(_dot(c, c)) for c in columns]
    cosine = [[_dot(a, b) / (x * y) if x and y else 0.0 for b, y in zip(columns, size)] for a, x in zip(columns, size)]
    # With the prior as one more observation of each parameter, the matrix always has an inverse.
    spread = inverse([[_dot(a, b) + (i == j) for j, b in enumerate(columns)] for i, a in enumerate(columns)])
    left = [math.sqrt(max(spread[i][i], 0.0)) for i in range(n)]
    limit = gate(tier, observations if observations is not None else len(columns[0]), n)
    chosen: list[int] = []
    rest = [list(c) for c in columns]
    why: dict[int, str] = {}
    while True:
        open_ = [i for i in range(n) if i not in chosen and i not in why]
        if not open_:
            break
        best = max(open_, key=lambda i: _dot(rest[i], rest[i]))
        new = math.sqrt(_dot(rest[best], rest[best]))
        if size[best] < NOTICEABLE:
            why[best] = f"too weak: one prior standard deviation moves the data by {size[best]:.2g} measurement uncertainties"
        elif chosen and (new < NOTICEABLE or max(abs(cosine[best][i]) for i in chosen) > TOO_ALIKE):
            twin = max(chosen, key=lambda i: abs(cosine[best][i]))
            why[best] = f"looks like {names[twin]} (similarity {abs(cosine[best][twin]):.3f})" if abs(cosine[best][twin]) > 0.8 else "looks like a combination of the chosen parameters"
        elif chosen and condition([columns[i] for i in (*chosen, best)]) > MAX_CONDITION:
            why[best] = "the chosen parameters together already imitate it"
        elif len(chosen) >= limit["allowed"]:
            why[best] = f"more parameters than the data support ({limit['allowed']})"
        else:
            chosen.append(best)
            length = math.sqrt(_dot(rest[best], rest[best]))
            unit = [v / length for v in rest[best]]
            rest = [[v - _dot(r, unit) * u for v, u in zip(r, unit)] for r in rest]
    grade = lambda i: "good" if left[i] < 0.2 else "partial" if left[i] < 0.6 else "none"
    return {"tier": TIERS[tier], "gate": limit, "condition_all": _finite(condition(columns)), "condition_chosen": _finite(condition([columns[i] for i in chosen])) if chosen else None,
            "parameters": [{"id": names[i], "eligible": i in chosen, "reason": why.get(i, "its effect is visible and its own"), "response": round(size[i], 3), "remaining_uncertainty": round(left[i], 4), "confidence": grade(i)} for i in range(n)],
            "similarity": [[round(v, 4) for v in row] for row in cosine],
            "correlation": [[round(spread[i][j] / (left[i] * left[j]), 4) for j in range(n)] for i in range(n)],
            "fit": [names[i] for i in chosen], "keep_fixed": [names[i] for i in range(n) if i not in chosen],
            "how_to_read": {"response": "Change of the data for one prior standard deviation of the parameter, in measurement uncertainties. Below 2 the data can not see it.",
                            "remaining_uncertainty": "Part of the prior uncertainty that is left after a perfect fit of all parameters together. 1: nothing was learned.",
                            "similarity": "Cosine of two responses. Close to 1 or -1: the data can not tell the two apart.",
                            "limits": "Local: valid near the starting values. Structural errors of the model are not in it, so real confidence is lower."}}


def _finite(v: float) -> float | None:
    return round(v, 2) if math.isfinite(v) else None


# --- with real simulations ----------------------------------------------------------------------------
def _slot(m: idf.Model, p: Mapping[str, Any]) -> tuple[idf.Item, int, float]:
    item = m.one(p["object"], p["name"])
    if item is None:
        raise ValueError(f"{p['id']}: the model has no {p['object']} named {p['name']}")
    kind = m.sch.name(item.kind)
    try:
        index = m.sch.index_of(kind, p["field"])
    except (KeyError, ValueError) as exc:
        raise ValueError(f"{p['id']}: {kind} has no field {p['field']}") from exc
    try:
        return item, index, float(item.get(index))
    except ValueError as exc:
        raise ValueError(f"{p['id']}: the field holds {item.get(index)!r}, not a number") from exc


def plan(text: str, sch: Any, parameters: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    """A base case and two moved cases for each parameter."""
    if not 1 <= len(parameters) <= MAX_PARAMETERS:
        raise ValueError(f"give 1 to {MAX_PARAMETERS} parameters")
    if len({p["id"] for p in parameters}) != len(parameters):
        raise ValueError("every parameter needs its own id")
    m, rows, cases = idf.Model(text, sch), [], [("base", study.period_text(text))]
    for p in parameters:
        item, index, now = _slot(m, p)
        low, high = float(p["low"]), float(p["high"])
        if not (math.isfinite(low) and math.isfinite(high) and low < high and low <= now <= high):
            raise ValueError(f"{p['id']}: the value {now:g} is not inside {low:g} to {high:g}")
        prior = float(p.get("prior_sd") or (high - low) / math.sqrt(12))
        step = min(0.1 * (high - low), prior)
        a, b = max(low, now - step), min(high, now + step)
        rows.append({"id": p["id"], "value": now, "low": low, "high": high, "prior_sd": prior, "points": [a, b]})
        for side, v in (("low", a), ("high", b)):
            cases.append((f"{p['id']}|{side}", study.period_text(m.set(item, index, repr(v)).text)))
    return rows, cases


def observations(result: Mapping[str, Any], tier: int, relative: float, temperature_k: float) -> tuple[list[float], list[float], int]:
    """Values, their uncertainty, and how many of them are independent. A day of hourly values counts as one, because hours resemble each other."""
    fuels = [f for f in ("electricity", "gas") if f in result["monthly_kwh"] and sum(result["monthly_kwh"][f]) > 0]
    if tier == 0:
        y = [v for f in fuels for v in result["monthly_kwh"][f]]
        return y, [relative * max(sum(result["monthly_kwh"][f]) / 12, 1e-9) for f in fuels for _ in range(12)], len(y)
    inflate = math.sqrt(24)
    y = list(result["hourly"]["electricity"])
    sigma = [relative * max(sum(y) / len(y), 1e-9) * inflate] * len(y)
    if tier >= 2:
        for name in result["series"]:
            if name.startswith("zone_temperature_k|"):
                y += result["hourly"][name]
                sigma += [temperature_k * inflate] * len(result["hourly"][name])
    independent = len(y) // 24
    if "gas" in fuels:  # gas is still read once a month
        gas = result["monthly_kwh"]["gas"]
        y += gas
        sigma += [relative * sum(gas) / len(gas)] * len(gas)
        independent += len(gas)
    return y, sigma, independent


def run(text: str, weather: bytes, adapter: Any, parameters: Sequence[Mapping[str, Any]], tier: int, relative: float, temperature_k: float, workers: int,
        stop: threading.Event | None = None, progress: Callable[..., None] | None = None) -> dict[str, Any]:
    rows, cases = plan(text, idf.schema(adapter.root), parameters)
    results = study.run_cases(cases, weather, adapter, workers, stop, progress)
    failed = next((f"{n}: {r['error']}" for n, r in results.items() if "error" in r), None)
    if failed:
        raise RuntimeError(f"a case failed: {failed}")
    base, sigma, independent = observations(results["base"], tier, relative, temperature_k)
    columns = []
    for row in rows:
        (a, b), scale = row["points"], row["prior_sd"]
        low, high = (observations(results[f"{row['id']}|{side}"], tier, relative, temperature_k)[0] for side in ("low", "high"))
        slope = [(h - l) / (b - a) for l, h in zip(low, high)]
        columns.append([s * scale / u for s, u in zip(slope, sigma)])
        middle = a < row["value"] < b
        part = (row["value"] - a) / (b - a)  # a bound can make the two steps unequal
        bend = 2 * math.sqrt(math.fsum((l + part * (h - l) - m) ** 2 for l, h, m in zip(low, high, base)) / max(math.fsum((h - l) ** 2 for l, h in zip(low, high)), 1e-300)) if middle else None
        row["nonlinearity"] = round(bend, 4) if bend is not None else None
    return {**analyse([r["id"] for r in rows], columns, tier, independent), "steps": rows, "simulations": len(cases), "model_sha256": model.sha256(text), "assumed_uncertainty": {"energy_fraction": relative, "temperature_k": temperature_k},
            "engine": adapter.build(), "case_sha256": {n: r["case_sha256"] for n, r in results.items()}}


def multistart(rows: Iterable[Mapping[str, Any]], count: int = 5) -> list[dict[str, float]]:
    """Starting points spread evenly over the ranges, the same every time. A fit that ends elsewhere from another start is not determined."""
    rows = list(rows)
    primes = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37)

    def halton(i: int, base: int) -> float:
        out, f = 0.0, 1.0
        while i:
            f /= base
            out += f * (i % base)
            i //= base
        return out

    return [{r["id"]: r["low"] + halton(k + 1, primes[j]) * (r["high"] - r["low"]) for j, r in enumerate(rows)} for k in range(count)]
