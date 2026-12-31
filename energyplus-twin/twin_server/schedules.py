"""Values of a schedule from the text of a model, for a week in the middle of every month. What can not be evaluated is None and is never guessed."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Callable

from .idf import Model, number

YEAR = 2025  # begins on a Wednesday; only the day of the week and the date count
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday")
WEEKENDS = ("saturday", "sunday")
SAMPLES = [dt.datetime(YEAR, month, day, half // 2, 30 * (half % 2)) for month in range(1, 13) for day in range(8, 15) for half in range(48)]
Reader = Callable[[dt.datetime], float]


def _until(text: str) -> int | None:
    found = re.fullmatch(r"(?:until\s*:?\s*)?(\d{1,2}):(\d{1,2})", text.strip(), flags=re.I)
    return int(found[1]) * 60 + int(found[2]) if found else None


def _date(text: str) -> tuple[int, int] | None:
    found = re.fullmatch(r"(?:through\s*:?\s*)?(\d{1,2})/(\d{1,2})", text.strip(), flags=re.I)
    return (int(found[1]), int(found[2])) if found else None


def _fits(words: str, day: str) -> bool:
    words = words.casefold().replace("for:", "").replace("for ", " ")
    return any(w in ("alldays", "allotherdays", day) or (w == "weekdays" and day in WEEKDAYS) or (w in ("weekends", "weekend") and day in WEEKENDS) for w in re.split(r"[\s,]+", words))


def _compact(fields: list[str]) -> Reader | None:
    blocks: list[tuple[tuple[int, int], list[tuple[str, list[tuple[int, float]]]]]] = []
    end = None
    for field in (f.strip() for f in fields if f.strip()):
        low = field.casefold()
        if low.startswith("through"):
            when = _date(field)
            if when is None:
                return None
            blocks.append((when, []))
        elif low.startswith("for"):
            if not blocks:
                return None
            blocks[-1][1].append((field, []))
        elif low.startswith("interpolate"):
            if not low.endswith("no"):
                return None
        elif low.startswith("until"):
            end = _until(field)
            if end is None:
                return None
        else:
            value = number(field)
            if value is None or end is None or not blocks or not blocks[-1][1]:
                return None
            blocks[-1][1][-1][1].append((end, float(value)))
    if not blocks:
        return None

    def read(at: dt.datetime) -> float:
        day, minute = at.strftime("%A").lower(), at.hour * 60 + at.minute
        for until, days in blocks:
            if (at.month, at.day) <= until:
                for words, steps in days:
                    if _fits(words, day):
                        return next(v for t, v in steps if minute < t)
                break
        raise LookupError(at)
    return read


def reader(m: Model, name: str) -> Reader | None:
    """A function from a date to the value, or None for a kind that is not read here, such as a file."""
    item = next((i for i in m.items if i.kind.casefold().startswith("schedule:") and i.get(0).casefold() == name.casefold()), None)
    if item is None:
        return None
    kind = item.kind.casefold()
    if kind == "schedule:constant":
        value = number(item.get(2, "0"))
        return None if value is None else lambda at: float(value)
    if kind == "schedule:compact":
        return _compact(item.fields[2:])
    if kind == "schedule:year":
        parts = [(item.fields[i], tuple(int(number(v) or 0) for v in item.fields[i + 3:i + 5])) for i in range(2, len(item.fields) - 4, 5)]
        weeks = {w: _week(m, w) for w, _ in parts}
        if not parts or any(v is None for v in weeks.values()):
            return None

        def read(at: dt.datetime) -> float:
            return next(weeks[w](at) for w, end in parts if (at.month, at.day) <= end)
        return read
    return None


def _week(m: Model, name: str) -> Reader | None:
    item = m.one("Schedule:Week:Daily", name)
    if item is None:
        return None
    days = [_day(m, item.get(1 + n)) for n in range(7)]  # from Sunday
    return None if any(d is None for d in days) else lambda at: days[(at.weekday() + 1) % 7](at)


def _day(m: Model, name: str) -> Reader | None:
    item = m.one("Schedule:Day:Hourly", name)
    if item is not None:
        hours = [number(item.get(2 + h, "0")) for h in range(24)]
        return None if None in hours else lambda at: float(hours[at.hour])
    item = m.one("Schedule:Day:Interval", name)
    if item is None or item.get(2, "No").casefold() != "no":
        return None
    steps = [(_until(item.get(i)), number(item.get(i + 1))) for i in range(3, len(item.fields) - 1, 2)]
    return None if not steps or any(None in s for s in steps) else lambda at: float(next(v for t, v in steps if at.hour * 60 + at.minute < t))


def week(m: Model, name: str) -> list[float] | None:
    """The values at SAMPLES. A blank name is not a schedule; who asks knows what EnergyPlus takes then."""
    read = reader(m, name)
    try:
        return [read(at) for at in SAMPLES] if read else None
    except (LookupError, StopIteration, ValueError):
        return None


def shape(values: list[float] | None) -> dict[str, Any]:
    """In words for a person: range, and the share of the hours with a value above zero."""
    if not values:
        return {"known": False}
    return {"known": True, "lowest": min(values), "highest": max(values), "share_above_zero": round(sum(v > 0 for v in values) / len(values), 3)}
