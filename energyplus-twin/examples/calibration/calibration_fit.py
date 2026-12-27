"""Offline interval calibration. Simulator returns kWh keyed by (start, end, fuel)."""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path

FUELS = {"electricity", "gas"}
SPLITS = {"train", "validation"}


@dataclass(frozen=True)
class Bill:
    start: str
    end: str
    fuel: str
    kwh: float
    split: str

    @property
    def key(self):
        return self.start, self.end, self.fuel


def read_bills(path: str | Path) -> list[Bill]:
    with open(path, encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames is None or set(reader.fieldnames) != {"start", "end", "fuel", "kwh", "split"} or len(reader.fieldnames) != 5:
            raise ValueError("CSV must contain start,end,fuel,kwh,split exactly")
        bills = []
        for line, row in enumerate(reader, 2):
            try:
                start, end = row["start"], row["end"]
                a, b = date.fromisoformat(start), date.fromisoformat(end)
                if a.isoformat() != start or b.isoformat() != end or a >= b:
                    raise ValueError("dates must be ISO dates with start < exclusive end")
                fuel, split = row["fuel"], row["split"]
                kwh = float(row["kwh"])
                if fuel not in FUELS or split not in SPLITS or not math.isfinite(kwh) or kwh < 0:
                    raise ValueError("invalid fuel, split or negative kWh")
                if None in row:
                    raise ValueError("extra CSV fields")
                bills.append(Bill(start, end, fuel, kwh, split))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"CSV line {line}: {exc}") from exc
    validate_bills(bills)
    return bills


def validate_bills(bills: list[Bill]) -> None:
    if not bills or not any(b.split == "train" for b in bills) or not any(b.split == "validation" for b in bills):
        raise ValueError("both training and validation intervals are required")
    for b in bills:
        if (date.fromisoformat(b.start).isoformat() != b.start or date.fromisoformat(b.end).isoformat() != b.end
                or b.start >= b.end or b.fuel not in FUELS or b.split not in SPLITS
                or not math.isfinite(b.kwh) or b.kwh < 0):
            raise ValueError("invalid bill")
    for fuel in FUELS:
        rows = sorted((b for b in bills if b.fuel == fuel), key=lambda b: b.start)
        if any(a.end > b.start for a, b in zip(rows, rows[1:])):
            raise ValueError(f"overlapping {fuel} intervals")
        if rows and {b.split for b in rows} != SPLITS:
            raise ValueError(f"{fuel} needs both training and validation intervals")
    if max(b.end for b in bills if b.split == "train") > min(b.start for b in bills if b.split == "validation"):
        raise ValueError("validation must follow all training intervals to prevent holdout leakage")


def metrics(observed, predicted, p):
    n = len(observed)
    mean = sum(observed) / n
    errors = [o - s for o, s in zip(observed, predicted)]
    dof = n - p
    return {"n": n, "p": p, "mean_kwh": mean,
            "mae_kwh": sum(abs(e) for e in errors) / n,
            "nmbe_pct": 100 * sum(errors) / (dof * mean) if dof > 0 and mean > 0 else None,
            "cvrmse_pct": 100 * math.sqrt(sum(e * e for e in errors) / dof) / mean if dof > 0 and mean > 0 else None,
            "sparse": n < 12 or dof <= 1}


def fit(bills, simulate, parameters, prior_weight=0.0, max_evaluations=200):
    """parameters maps name to (initial, lower, upper). Prior penalizes bound-scaled displacement."""
    from scipy.optimize import minimize

    validate_bills(bills)
    if not parameters or not math.isfinite(prior_weight) or prior_weight < 0:
        raise ValueError("parameters required and prior_weight must be finite and nonnegative")
    if not isinstance(max_evaluations, int) or max_evaluations < len(parameters) + 1:
        raise ValueError("max_evaluations must allow at least one simplex")
    names = list(parameters)
    for name, (x, lo, hi) in parameters.items():
        if not all(math.isfinite(v) for v in (x, lo, hi)) or not lo <= x <= hi or lo >= hi:
            raise ValueError(f"invalid bounds or initial value for {name}")
    train = {fuel: [b for b in bills if b.fuel == fuel and b.split == "train"]
             for fuel in sorted({b.fuel for b in bills})}
    scales = {fuel: sum(b.kwh for b in rows) / len(rows) for fuel, rows in train.items()}
    if any(scale <= 0 for scale in scales.values()):
        raise ValueError("each fuel needs a positive mean training bill for normalization")

    def predict(x):
        values = simulate(dict(zip(names, map(float, x))))
        for b in bills:
            if b.key not in values or not math.isfinite(values[b.key]) or values[b.key] < 0:
                raise ValueError(f"simulator missing or invalid kWh for {b.key}")
        return values

    initial = [parameters[n][0] for n in names]
    bounds = [(parameters[n][1], parameters[n][2]) for n in names]

    def objective(x):
        values = predict(x)
        loss = sum(sum(((values[b.key] - b.kwh) / scales[fuel]) ** 2 for b in rows) / len(rows)
                   for fuel, rows in train.items()) / len(train)
        penalty = sum(((v - x0) / (hi - lo)) ** 2 for v, x0, (lo, hi) in zip(x, initial, bounds))
        return loss + prior_weight * penalty

    # Optimize in unit coordinates so each initial simplex edge spans 10% of
    # its physical range. This also avoids tiny finite differences in E+ runs.
    def physical(z):
        return [lo + v * (hi - lo) for v, (lo, hi) in zip(z, bounds)]

    z0 = [(x - lo) / (hi - lo) for x, (lo, hi) in zip(initial, bounds)]
    simplex = [z0.copy()]
    for i in range(len(z0)):
        vertex = z0.copy()
        vertex[i] += 0.1 if vertex[i] <= 0.9 else -0.1
        simplex.append(vertex)
    result = minimize(lambda z: objective(physical(z)), z0, method="Nelder-Mead", bounds=[(0, 1)] * len(z0),
                      options={"initial_simplex": simplex, "maxfev": max_evaluations, "xatol": 1e-6, "fatol": 1e-12})
    best = physical(result.x)
    predictions = predict(best)
    report = {}
    for fuel in train:
        report[fuel] = {}
        for split in ("train", "validation"):
            rows = [b for b in bills if b.fuel == fuel and b.split == split]
            # Fit uses p parameters on training data; validation has no fitted degrees of freedom.
            report[fuel][split] = metrics([b.kwh for b in rows], [predictions[b.key] for b in rows],
                                         len(names) if split == "train" else 0)
    return {"parameters": dict(zip(names, map(float, best))), "success": bool(result.success), "evaluations": int(result.nfev),
            "message": str(result.message), "objective": float(result.fun), "metrics": report,
            "convention": "Error = measured - simulated. Training p = fitted parameter count, validation p = 0. "
                          "NMBE and CVRMSE divide by n-p and normalize by mean measured kWh. "
                          "Sparse means fewer than 12 intervals or n-p <= 1."}
