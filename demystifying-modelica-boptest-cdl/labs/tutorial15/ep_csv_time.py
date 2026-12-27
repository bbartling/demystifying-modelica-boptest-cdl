"""Parse EnergyPlus ReadVarsESO Date/Time column (hour-ending stamps, including 24:00:00)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

import pandas as pd

_STAMP = re.compile(
    r"^(?P<mon>\d{1,2})/(?P<day>\d{1,2})\s+"
    r"(?P<hour>\d{1,2}):(?P<min>\d{2}):(?P<sec>\d{2})$"
)


def parse_eplus_datetime(stamps: pd.Series, *, year: int = 2020) -> pd.Series:
    """Return timezone-naive timestamps for alignment and monthly grouping."""
    out: list[pd.Timestamp | pd.NaT] = []
    for raw in stamps.astype(str).str.strip().str.replace(r"\s+", " ", regex=True):
        m = _STAMP.match(raw)
        if not m:
            out.append(pd.NaT)
            continue
        mon = int(m.group("mon"))
        day = int(m.group("day"))
        hour = int(m.group("hour"))
        minute = int(m.group("min"))
        sec = int(m.group("sec"))
        base = datetime(year, mon, day, 0, minute, sec)
        if hour == 24:
            base = base + timedelta(days=1)
        else:
            base = base.replace(hour=hour)
        out.append(pd.Timestamp(base))
    return pd.Series(out, index=stamps.index, dtype="datetime64[ns]")


def hour_ending_elapsed_seconds(stamps: pd.Series, *, year: int = 2020) -> pd.Series:
    """Map EnergyPlus hour-ending Date/Time stamps to simulation elapsed seconds.

    The first hourly row (e.g. 01/01 01:00:00) is one hour after the run-period start
    (midnight on day 1), so elapsed time is 3600 s, not 0.
    """
    parsed = parse_eplus_datetime(stamps, year=year)
    if parsed.isna().all():
        return pd.Series(dtype=float)
    run_start = parsed.iloc[0] - pd.Timedelta(hours=1)
    return (parsed - run_start).dt.total_seconds()