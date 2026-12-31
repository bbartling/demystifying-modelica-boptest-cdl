"""What the times of a run mean, and how timestamped measurements line up with them.

Three clocks are kept apart:
  simulation time   seconds since the first sample of the run; 'model_time' is the same instant as a date in local standard time
  wall-clock time   when something happened on this computer, always UTC ('created_at', 'arrival')
  replay speed      how fast simulation time passes; it never changes a model time

EnergyPlus works in local standard time all year, with the fixed offset of the weather file. There is no missing and no double
hour. A building's own clock follows daylight saving; site_time() converts, and the offset it returns keeps both 01:30s apart.

A sample is the state at the END of its interval: the sample at 00:01 covers (00:00, 00:01]. EnergyPlus gives its first sample after
one zone timestep, so sample 0 of a run that starts at midnight is 00:01 and is the initial state, not a step.
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any, Iterable, Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

UTC = dt.timezone.utc
CONVENTION = {
    "sample": "end of interval", "interval": "(start, end]", "model_time": "local standard time of the weather file, fixed offset, no daylight saving",
    "first_sample": "initial state after the first zone timestep; a midnight start has its first sample at 00:01",
    "days": "1440 one-minute steps after the initial sample", "wall_clock": "UTC", "leap_day": "02-29 is refused: the model year has no leap day",
}


def parse_utc(text: str) -> dt.datetime:
    """An instant. A time without an offset is refused, because it could be two instants."""
    value = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError(f"{text} has no UTC offset")
    return value.astimezone(UTC)


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"unknown time zone {name!r}; use an IANA name such as America/Chicago") from exc


def site_time(instant: dt.datetime, tz: str) -> str:
    """The building's own clock at an instant, with the offset in force then."""
    if instant.tzinfo is None:
        raise ValueError("the instant has no UTC offset")
    return instant.astimezone(zone(tz)).isoformat()


def from_site_time(text: str, tz: str, fold: int | None = None) -> dt.datetime:
    """A reading of the building's own clock as an instant. A reading that never happened, or happened twice, is not guessed."""
    naive = dt.datetime.fromisoformat(text)
    if naive.tzinfo is not None:
        return naive.astimezone(UTC)
    first, second = (naive.replace(tzinfo=zone(tz), fold=f).astimezone(UTC) for f in (0, 1))
    if first == second:
        return first
    if first.astimezone(zone(tz)).replace(tzinfo=None) != naive:
        raise ValueError(f"{text} does not exist in {tz}: the clock went forward")
    if fold is None:
        raise ValueError(f"{text} happened twice in {tz}; give the UTC offset or fold 0 (first) or 1 (second)")
    return (first, second)[fold]


def intervals(start: dt.datetime, step_s: int, count: int) -> list[tuple[dt.datetime, dt.datetime]]:
    step = dt.timedelta(seconds=step_s)
    return [(start + i * step, start + (i + 1) * step) for i in range(count)]


def align(readings: Iterable[Mapping[str, Any]], start: dt.datetime, step_s: int, count: int, known_at: dt.datetime | None = None,
          max_age_s: float = 0) -> list[dict[str, Any]]:
    """Put measurements into the intervals of a run. Each reading: ts, value and optionally arrival, all times with an offset.

    The newest event in an interval represents its end. Order of arrival does not matter. Of two readings with the same event time the
    later arrival counts as a correction. known_at hides readings that had not arrived yet, so that a forecast can not see them. An
    interval without a reading is missing; with max_age_s an older reading may stand in, and says so. A reading may carry its own quality;
    anything but 'good' makes the interval invalid, and so does a value that is no finite number. An earlier good one is not taken instead.
    """
    events: dict[dt.datetime, list[tuple[dt.datetime, Any, bool]]] = {}
    late = set()
    for row in readings:
        ts = parse_utc(row["ts"])
        arrival = parse_utc(row["arrival"]) if row.get("arrival") else ts
        if known_at is not None and arrival > known_at:
            late.add(ts)
            continue
        value = row["value"]
        good = row.get("quality") in (None, "good") and isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
        events.setdefault(ts, []).append((arrival, value, good))
    ordered = sorted(events)
    out, i, last = [], 0, None
    for begin, end in intervals(start.astimezone(UTC), step_s, count):
        inside = []
        while i < len(ordered) and ordered[i] <= end:
            if ordered[i] > begin:
                inside.append(ordered[i])
            last = ordered[i]
            i += 1
        used = inside[-1] if inside else last if last is not None and (end - last).total_seconds() <= max_age_s else None
        same = events[used] if used else []
        _, value, good = max(same, key=lambda e: e[0]) if same else (None, None, True)
        out.append({
            "end": end.isoformat(), "value": value if good else None,
            "quality": "missing" if used is None else "invalid" if not good else "held" if not inside else "ok",
            "age_s": (end - used).total_seconds() if used else None, "readings": sum(len(events[t]) for t in inside),
            "duplicates": sum(len(events[t]) - 1 for t in inside), "not_yet_arrived": sum(begin < t <= end for t in late),
        })
    return out
