"""Utility bills as they really are: read on odd days, sometimes estimated, sometimes twice, sometimes missing.

Nothing is repaired here. A record that can not be used is kept, named and left out. The simulated energy of a bill is the sum of the
simulated hours between its two readings, so no month is ever scaled. A reading is taken at midnight of the building's own clock.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from typing import Any, Iterable, Mapping, Sequence

from . import clock

MAX_RECORDS = 2000
FUELS = {"electricity": "electricity", "natural_gas": "gas"}  # name in a bill -> name of the meter in study.py
KWH = {"kWh": 1.0, "MWh": 1000.0, "GJ": 1e9 / 3.6e6, "MMBtu": 1055.05585262e6 / 3.6e6, "therm": 1.054804e8 / 3.6e6}  # MMBtu: international table Btu; therm: U.S. therm. NIST SP 811
M3 = {"m3": 1.0, "ccf": 100 * 0.3048 ** 3}
HEAT = {"kWh/m3": 1.0, "MJ/m3": 1 / 3.6, "Btu/ft3": 1055.05585262 / 3.6e6 / 0.3048 ** 3}
UNITS = (*KWH, *M3)
HOUR = dt.timedelta(hours=1)
EDGE_H = 1.01  # a reading at the edge of the simulated years may lie one hour outside, because of daylight saving


def digest(doc: Any) -> str:
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def factor(unit: str, fuel: str, heating_value: Mapping[str, Any] | None = None) -> float:
    """kWh in one unit. A volume of gas has no energy until somebody says how much is in it."""
    if unit in KWH:
        return KWH[unit]
    if unit not in M3:
        raise ValueError(f"unknown unit {unit!r}; use one of {', '.join(UNITS)}")
    if fuel != "natural_gas":
        raise ValueError(f"{unit} is a volume, and electricity has none")
    if not heating_value:
        raise ValueError(f"{unit} is a volume. Give the heating value of the supplier for this period as heating_value {{value, unit: {' or '.join(HEAT)}, basis: higher or lower}}; none is assumed")
    if heating_value["unit"] not in HEAT:
        raise ValueError(f"the heating value needs the unit {' or '.join(HEAT)}")
    out = heating_value["value"] * HEAT[heating_value["unit"]]
    if not 4 <= out <= 16:
        raise ValueError(f"a heating value of {heating_value['value']:g} {heating_value['unit']} is {out:.3g} kWh/m3, which is not natural gas")
    return M3[unit] * out


MOST_KWH = 1e12  # in one bill; a country uses about that much in a year


def day(text: str) -> dt.date:
    try:
        found = dt.date.fromisoformat(text)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{text!r} is not a date such as 2025-01-31") from exc
    if not 1900 <= found.year <= 2200:
        raise ValueError(f"{text} is not between the years 1900 and 2200")
    return found


def standard_offsets(tz: str, years: Iterable[int]) -> set[float]:
    """Hours from UTC without daylight saving, in each of these years."""
    out = set()
    for y in years:
        ends = [dt.datetime(y, m, 1, 12, tzinfo=clock.zone(tz)) for m in (1, 7)]
        out.add(min(t.utcoffset().total_seconds() for t in ends) / 3600)
    return out


def midnight(d: dt.date, tz: str) -> dt.datetime:
    """The instant at which this day begins. Where the clock skips midnight, the first instant of the day."""
    local = dt.datetime.combine(d, dt.time(), clock.zone(tz))
    return local.astimezone(clock.UTC)


def finding(code: str, message: str, records: Sequence[int] = (), severity: str = "warning") -> dict[str, Any]:
    return {"code": code, "severity": severity, "message": message, "records": list(records)}


def name_of(fuel: str, start: str, end: str) -> str:
    return f"{fuel}:{start}:{end}"


def read(body: Mapping[str, Any]) -> dict[str, Any]:
    """Every record in kWh, what is odd about it, and the observations that a model can be compared with. ValueError: a record without a meaning."""
    given, tz = body["records"], body["tz"]
    clock.zone(tz)
    if not 1 <= len(given) <= MAX_RECORDS:
        raise ValueError(f"give 1 to {MAX_RECORDS} records")
    rows: list[dict[str, Any]] = []
    fuel_of: dict[str, str] = {}
    for i, r in enumerate(given):
        try:
            start, end = day(r["start"]), day(r["end"])
            if end <= start:
                raise ValueError("the end is the day of the next reading and has to be later than the start")
            if r["fuel"] not in FUELS:
                raise ValueError(f"unknown fuel {r['fuel']!r}")
            if fuel_of.setdefault(r["meter"], r["fuel"]) != r["fuel"]:
                raise ValueError(f"meter {r['meter']} has two fuels")
            if not math.isfinite(r["value"]):
                raise ValueError("the value is not a number")
            heat = r.get("heating_value") or body.get("heating_value")
            by = factor(r["unit"], r["fuel"], heat)
            if abs(r["value"] * by) > MOST_KWH:
                raise ValueError(f"{r['value']:g} {r['unit']} is more than any building uses")
        except ValueError as exc:
            raise ValueError(f"record {i}: {exc}") from exc
        hours = (midnight(end, tz) - midnight(start, tz)).total_seconds() / 3600
        rows.append({"index": i, "meter": r["meter"], "fuel": r["fuel"], "start": start.isoformat(), "end": end.isoformat(), "days": (end - start).days, "hours": hours, "value": r["value"], "unit": r["unit"],
                     "kwh_per_unit": by, "kwh": r["value"] * by, "estimated": bool(r.get("estimated")), "joined": [], "left_out": [], "codes": []})
        if r["unit"] in M3:
            rows[-1]["heating_value"] = dict(heat)
    notes = _judge(rows, bool(body.get("join_estimated")))
    observations = _observations(rows, bool(body.get("add_meters")), notes)
    if any((r.get("heating_value") or {}).get("basis") == "lower" for r in rows):
        notes.append(finding("lower-heating-value", "the energy of these gas bills is by the lower heating value, about 10 % less than by the higher one. The burner efficiency of the model has to be by the lower value as well", [r["index"] for r in rows if (r.get("heating_value") or {}).get("basis") == "lower"]))
    return {"rows": rows, "observations": observations, "findings": notes}


def _judge(rows: list[dict[str, Any]], join: bool) -> list[dict[str, Any]]:
    """Reasons to leave a record out. They are written to the record; the record itself stays as it came."""
    notes: list[dict[str, Any]] = []

    def out(found: Iterable[dict[str, Any]], code: str, message: str) -> None:
        found = list(found)
        for r in found:
            r["left_out"].append(message)
            r["codes"].append(code)
        notes.append(finding(code, message, [r["index"] for r in found]))

    meters: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        meters.setdefault(r["meter"], []).append(r)
        if r["value"] < 0:
            out([r], "negative", "the value is below zero: a credit, a correction or an export, not the use of this period")
        elif r["value"] == 0 and r["fuel"] == "electricity":
            out([r], "zero", "no electricity at all in a building in use is more likely a missing reading")
        elif r["value"] == 0:
            notes.append(finding("zero", "no gas in this period; used as it is", [r["index"]], "info"))
        if any(day(r["start"]) <= dt.date(y, 2, 29) < day(r["end"]) for y in range(int(r["start"][:4]), int(r["end"][:4]) + 1) if leap(y)):
            notes.append(finding("leap-day", "29 February is in this period; it counts as one of its days", [r["index"]], "info"))
        if r["hours"] != 24 * r["days"]:
            notes.append(finding("clock-change", f"the clock changed in this period, so it has {r['hours']:g} hours and not {24 * r['days']}", [r["index"]], "info"))
    for meter, own in meters.items():
        own.sort(key=lambda r: (r["start"], r["end"], r["index"]))
        same: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for r in own:
            same.setdefault((r["start"], r["end"]), []).append(r)
        for copies in same.values():
            if len(copies) > 1 and len({(round(r["kwh"], 6), r["estimated"]) for r in copies}) == 1:
                out(copies[1:], "duplicate", f"the same bill as record {copies[0]['index']}")
            elif len(copies) > 1:
                out(copies, "contradiction", f"{len(copies)} bills of meter {meter} for the same days have different values; say which one is right and send only that one")
        single = [c[0] for c in same.values()]
        for a, b in ((a, b) for i, a in enumerate(single) for b in single[i + 1:]):
            if b["start"] < a["end"]:
                out([a, b], "overlap", f"records {a['index']} and {b['index']} of meter {meter} share days")
        reach = None
        for r in single:
            if reach and r["start"] > reach:
                notes.append(finding("gap", f"meter {meter} has no bill from {reach} to {r['start']}. The days are left out and not filled", [r["index"]]))
            reach = max(reach or r["end"], r["end"])
        for i, r in enumerate(single):
            if not r["estimated"]:
                continue
            later = next((x for x in single[i + 1:] if x["start"] == r["end"]), None)
            if join and later and not r["left_out"] and not later["left_out"]:  # a chain of estimates ends at the next real reading
                later["joined"] = [*r["joined"], r["index"]]
                later["span_start"], later["span_kwh"] = r.get("span_start", r["start"]), r.get("span_kwh", r["kwh"]) + later["kwh"]
                r["left_out"].append(f"its reading was estimated; it is counted together with record {later['index']}, as asked")
                r["codes"].append("joined")
                notes.append(finding("joined", f"records {[*later['joined'], later['index']]} are one observation, because the reading between them was estimated", [*later["joined"], later["index"]], "info"))
                continue
            out([r], "estimated", "the reading was estimated, so this is the guess of the supplier and no measurement. Joined with the next one (join_estimated) it counts up to the next real reading")
            if later and not later["estimated"]:
                out([later], "after-estimate", f"it begins at the estimated reading of the bill before, so it holds the error of that estimate with the opposite sign")
    seen: dict[str, str] = {}
    for meter, own in meters.items():
        mark = digest([own[0]["fuel"], [(r["start"], r["end"], round(r["kwh"], 6)) for r in own]])
        if mark in seen and len(own) > 1:
            out(own, "duplicate-meter", f"every bill is the same as that of meter {seen[mark]}, so it is most likely the same meter under two names")
        seen.setdefault(mark, meter)
    return notes


def _observations(rows: list[dict[str, Any]], add: bool, notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What the whole building used between two readings. Bills of several meters count only together, and only when that was said."""
    out = []
    for fuel in FUELS:
        meters: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            if r["fuel"] == fuel and "duplicate-meter" not in r["codes"]:
                meters.setdefault(r["meter"], []).append(r)
        if len(meters) > 1 and not add:
            raise ValueError(f"there are {len(meters)} {fuel} meters ({', '.join(sorted(meters))}). Set add_meters to true when they add up to the whole building; leave out a submeter that is counted by another one")
        periods: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
        for meter, own in meters.items():
            for r in own:
                key = (r.get("span_start", r["start"]), r["end"])
                if {"joined", "duplicate"} & set(r["codes"]):  # another record stands for it
                    continue
                old = periods.setdefault(key, {}).get(meter)
                if old is None or old["left_out"]:
                    periods[key][meter] = r
        for (start, end), parts in sorted(periods.items()):
            why = [w for r in parts.values() for w in r["left_out"]]
            if absent := sorted(set(meters) - set(parts)):
                why.append(f"meter {', '.join(absent)} has no bill of the same days")
                notes.append(finding("unmatched", why[-1], [r["index"] for r in parts.values()]))
            out.append({"id": name_of(fuel, start, end), "fuel": fuel, "start": start, "end": end, "days": (day(end) - day(start)).days, "kwh": round(math.fsum(r.get("span_kwh", r["kwh"]) for r in parts.values()), 6),
                        "records": sorted(i for r in parts.values() for i in (*r["joined"], r["index"])), "usable": not why, "reasons": list(dict.fromkeys(why))})
    return out


# --- the same days of a simulation ------------------------------------------------------------------
def pieces(start: str, end: str, tz: str, utc_offset_h: float) -> dict[int, tuple[float, float]]:
    """year -> (first hour, last hour) of the period in local standard time of the weather file, counted from the begin of that year."""
    a, b = (midnight(day(d), tz).replace(tzinfo=None) + dt.timedelta(hours=utc_offset_h) for d in (start, end))
    out = {}
    for year in range(a.year, b.year + 1):
        first, last = dt.datetime(year, 1, 1), dt.datetime(year + 1, 1, 1)
        x, y = max(a, first), min(b, last)
        if y > x:
            out[year] = ((x - first) / HOUR, (y - first) / HOUR)
    return out


def leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def coverage(start: str, end: str, tz: str, years: Mapping[int, Mapping[str, Any]]) -> tuple[list[int], str | None]:
    """The simulated years that hold this period, or why they do not. years: year -> {utc_offset_h, hours}."""
    if not years:
        return [], "no weather was given"
    offset = next(iter(years.values()))["utc_offset_h"]
    need = pieces(start, end, tz, offset)
    use = [y for y in need if y in years]
    lost = {y: b - a for y, (a, b) in need.items() if y not in years}
    if not use or sum(lost.values()) > EDGE_H:
        return [], f"there is no weather for {', '.join(map(str, sorted(lost)))}"
    for y in use:
        a, b = need[y]
        if leap(y) and years[y]["hours"] < 8784 and a < 60 * 24 and b > 59 * 24:
            return [], f"the weather of {y} has no 29 February, so that day of the bill can not be simulated"
    return use, None


def energy(hourly: Sequence[float], year: int, first: float, last: float) -> float:
    """Energy between two hours of a year, from hourly sums. A part of an hour gets its part of the energy."""
    size = len(hourly)
    if size not in (8760, 8784):
        raise ValueError(f"a whole simulated year was expected, not {size} hours")
    if leap(year) and size == 8760:  # the simulated year goes from 28 February to 1 March
        first, last = (h - 24 if h >= 60 * 24 else h for h in (first, last))
    first, last = max(first, 0.0), min(last, float(size))
    a, b = math.floor(first), math.floor(last)
    total = math.fsum(hourly[a:b])
    if first > a:
        total -= (first - a) * hourly[a]
    if last > b:
        total += (last - b) * hourly[b]
    return total


def modelled(results: Mapping[int, Mapping[str, Any]], observations: Iterable[Mapping[str, Any]], tz: str, utc_offset_h: float) -> list[float]:
    """The simulated energy of each observation, over exactly its days. results: year -> answer of study.run_cases."""
    out = []
    for o in observations:
        need = pieces(o["start"], o["end"], tz, utc_offset_h)
        out.append(math.fsum(energy(results[y]["hourly"][FUELS[o["fuel"]]], y, a, b) for y, (a, b) in need.items() if y in results))
    return out


def year_text(text: str, year: int, steps: int | None = None) -> str:
    """The whole calendar year with its own weekdays, so that a bill with five weekends has five weekends."""
    from . import idf, study

    m = idf.Model(study.period_text(text, steps=steps))
    for index in (3, 6):  # begin and end year of the RunPeriod that study.py has just written
        m = m.set(m.one("RunPeriod"), index, year)
    return m.text


def weather_years(facts: Mapping[str, Any], kind: str, years: Sequence[int] | None, needed: Iterable[int], name: str) -> tuple[list[int], list[dict[str, Any]]]:
    """Which calendar years a weather file may stand for."""
    if facts["problems"]:
        raise ValueError(f"{name}: {facts['problems'][0]}")
    if facts["hours"] not in (8760, 8784):
        raise ValueError(f"{name} has {facts['hours']} hours; a whole calendar year is needed")
    if kind == "actual":
        if facts["typical_year"]:
            raise ValueError(f"{name} joins months of {', '.join(facts['years'][:12])}, so it is a typical year and not the weather of the bills. Declare it as typical or give the weather of the period")
        own = int(facts["years"][0])
        if years and list(years) != [own]:
            raise ValueError(f"{name} holds the weather of {own}, not of {', '.join(map(str, years))}")
        return [own], []
    return sorted(set(years or needed)), [finding("typical-weather", f"{name} is a typical year. Its July is not the July of a bill, so a difference may be the weather")]


