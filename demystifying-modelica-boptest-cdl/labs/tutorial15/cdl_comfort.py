"""Comfort and step-to-step stability for Lesson 15 CDL traces."""
from __future__ import annotations

import numpy as np
import pandas as pd

COMFORT_LOW_C = 20.0
COMFORT_HIGH_C = 24.0
ABS_LOW_LIMIT_C = 18.0
ABS_HIGH_LIMIT_C = 26.0
MIN_IN_COMFORT_FRAC = 0.65


def trace_comfort_stats(frame: pd.DataFrame, *, dt_s: float) -> dict:
    col = "TRoom_C" if "TRoom_C" in frame.columns else "zone_C"
    temps = pd.to_numeric(frame[col], errors="coerce").dropna().to_numpy(dtype=float)
    if len(temps) < 2:
        raise RuntimeError("Too few temperature samples for comfort stats")
    step_h = dt_s / 3600.0
    in_comfort = (temps >= COMFORT_LOW_C) & (temps <= COMFORT_HIGH_C)
    return {
        "zone_min_c": float(temps.min()),
        "zone_max_c": float(temps.max()),
        "fraction_in_comfort_20_24_c": float(in_comfort.mean()),
        "hours_below_18_c": float((temps < ABS_LOW_LIMIT_C).sum() * step_h),
        "hours_above_24_5_c": float((temps > 24.5).sum() * step_h),
        "cooling_steps_on": 0,
    }


def step_oscillation_stats(frame: pd.DataFrame) -> dict:
    col = "TRoom_C" if "TRoom_C" in frame.columns else "zone_C"
    temps = pd.to_numeric(frame[col], errors="coerce").dropna().to_numpy(dtype=float)
    if len(temps) < 3:
        raise RuntimeError("Too few samples for oscillation stats")
    delta = np.abs(np.diff(temps))
    return {
        "mean_abs_step_delta_c": float(delta.mean()),
        "max_abs_step_delta_c": float(delta.max()),
        "steps_delta_over_2c": int((delta > 2.0).sum()),
        "n_steps": int(len(delta)),
    }


def cooling_steps_from_trace(ep_frame: pd.DataFrame) -> int:
    if "cooling" in ep_frame.columns:
        return int(pd.to_numeric(ep_frame["cooling"], errors="coerce").fillna(0).astype(int).sum())
    return 0