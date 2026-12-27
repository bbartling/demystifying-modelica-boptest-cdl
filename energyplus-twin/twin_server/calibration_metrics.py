"""Retrospective subsets of the synthetic bills used to fit the model."""
from __future__ import annotations

import math
from typing import Any

from . import model

P_PARAMETERS = 1


def _gl14(measured: list[float], modeled: list[float]) -> tuple[float, float]:
    n = len(measured)
    mean = sum(measured) / n
    if mean == 0:
        raise RuntimeError("Cannot normalize by a zero mean bill")
    error = [m - s for m, s in zip(measured, modeled)]
    nmbe = 100.0 * sum(error) / ((n - P_PARAMETERS) * mean)
    cvrmse = 100.0 * math.sqrt(sum(e * e for e in error) / (n - P_PARAMETERS)) / mean
    return nmbe, cvrmse


def holdout_months(months: list[int] | None = None) -> dict[str, Any]:
    months = months or [10, 11, 12]
    doc = model.calibration()
    rows = doc.get("months") or []
    picked = [r for r in rows if r.get("month") in months]
    if len(picked) != len(months):
        return {"scored": False, "months": months, "note": "missing monthly rows in guideline14.json"}
    bills = [r["bill_kwh"] for r in picked]
    modeled = [r["model_kwh"] for r in picked]
    nmbe, cv = _gl14(bills, modeled)
    limits = doc.get("monthly", {}).get("limits", {"nmbe_pct": 5.0, "cvrmse_pct": 15.0})
    return {
        "scored": True,
        "months": months,
        # Keep the legacy API key for clients, but disclose the training overlap.
        "independent": False,
        "label": "Q4 (used in fitting)" if months == [10, 11, 12] else "Subset used in fitting",
        "nmbe_pct": round(nmbe, 4),
        "cvrmse_pct": round(cv, 4),
        "limits": limits,
        "pass": abs(nmbe) <= limits["nmbe_pct"] and cv <= limits["cvrmse_pct"],
    }
