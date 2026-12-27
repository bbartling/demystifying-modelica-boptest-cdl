"""Integrate Stage06 electricity to monthly kWh (LittleHouse, Chicago weather)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent


def month_bounds() -> list[tuple[int, float, float]]:
    # Non-leap TMY year (8759 h) aligned with Lesson 0 EnergyPlus calendar.
    days = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    bounds: list[tuple[int, float, float]] = []
    t = 0.0
    for month, nd in enumerate(days, start=1):
        start = t
        t += nd * 86400.0
        bounds.append((month, start, t - 3600.0))
    return bounds


def months_fully_covered_by_period(period_days: int) -> int:
    """Calendar months with no partial tail (90 d = Jan–Mar only)."""
    if period_days >= 365:
        return 12
    cumulative = 0
    for i, nd in enumerate([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31], start=1):
        cumulative += nd
        if cumulative >= period_days:
            return i
    return 12


def pele_key(columns: list[str]) -> str:
    for key in columns:
        if key.endswith("PeleFacility") or key.endswith(".PeleFacility"):
            return key
        if key.endswith("Pele") or key.endswith(".Pele"):
            return key
    raise KeyError(f"No PeleFacility column in {columns[:12]}...")


def monthly_kwh_from_csv(rows: list[dict[str, str]]) -> pd.DataFrame:
    frame = pd.DataFrame(rows)
    time_col = "time" if "time" in frame.columns else next(c for c in frame.columns if c.lower() == "time")
    t = pd.to_numeric(frame[time_col], errors="coerce").to_numpy(dtype=float)
    p_key = pele_key(list(frame.columns))
    p = pd.to_numeric(frame[p_key], errors="coerce").fillna(0.0).to_numpy(dtype=float)
    if len(t) < 2:
        raise RuntimeError("Modelica CSV too short for monthly integration")
    dt = np.diff(t, prepend=t[0])
    dt[0] = dt[1] if len(dt) > 1 else 3600.0
    energy_j = p * dt
    out = []
    for month, start, stop in month_bounds():
        mask = (t >= start) & (t <= stop)
        kwh = float(energy_j[mask].sum() / 3.6e6)
        out.append({"month": month, "electricity_kwh": kwh})
    return pd.DataFrame(out)


def simulate_annual_rows(
    *,
    ua_scale: float,
    gain_scale: float,
    intervals_per_day: int = 4,
    period_days: int = 365,
    variable_filter: str | None = None,
) -> list[dict[str, str]]:
    from omc_util import CALIBRATION_VARIABLE_FILTER, simulate  # noqa: WPS433

    days = period_days
    stop = days * 86400.0 - 3600.0
    vfilter = variable_filter or CALIBRATION_VARIABLE_FILTER
    if period_days >= 365 and variable_filter is None:
        vfilter = "time|plant.PeleFacility|plant.TRoomSensor"

    return simulate(
        "LittleHouse.Stage06_ModelicaOnly",
        start=0.0,
        stop=stop,
        intervals=days * intervals_per_day,
        parameters={
            "plant.uaScale": ua_scale,
            "plant.internalGainScale": gain_scale,
        },
        variable_filter=vfilter,
        tolerance=1e-4,
    )


def december_zone_frame(rows: list[dict[str, str]]) -> pd.DataFrame:
    frame = pd.DataFrame(rows)
    time_col = "time" if "time" in frame.columns else next(c for c in frame.columns if c.lower() == "time")
    t_key = next(c for c in frame.columns if c.endswith("TRoomSensor") or "heaPorAir" in c)
    t = pd.to_numeric(frame[time_col], errors="coerce")
    dec = next(b for b in month_bounds() if b[0] == 12)
    mask = (t >= dec[1]) & (t <= dec[2])
    temps = pd.to_numeric(frame.loc[mask, t_key], errors="coerce") - 273.15
    out = pd.DataFrame({"time_s": t.loc[mask].to_numpy(dtype=float), "zone_c": temps.to_numpy(dtype=float)})
    out = out.dropna()
    if out.empty:
        raise RuntimeError("No December samples in annual Modelica run")
    return out.reset_index(drop=True)


def december_zone_c(rows: list[dict[str, str]]) -> pd.Series:
    return december_zone_frame(rows)["zone_c"].reset_index(drop=True)


def simulate_monthly(
    *,
    ua_scale: float,
    gain_scale: float,
    intervals_per_day: int = 4,
    period_days: int | None = None,
) -> pd.DataFrame:
    days = period_days or 365
    rows = simulate_annual_rows(
        ua_scale=ua_scale,
        gain_scale=gain_scale,
        intervals_per_day=intervals_per_day,
        period_days=days,
    )
    return monthly_kwh_from_csv(rows)