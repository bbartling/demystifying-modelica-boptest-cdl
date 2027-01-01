"""Recorded building data as this service reads it: who measured what, when it happened, and when anybody could know it.

A trace is a header with the points and a list of readings. A file holds one JSON object per line, the header first. Nothing here writes to a building or knows a building system; a program that talks
to one makes readings of this form and nothing else.

Two times are kept for each reading. `event` is when the value was true. `receipt` is when it arrived. A question asked at time t sees
only what had arrived by t. A mean value is true at the END of its interval, also when its sender stamps the beginning.
A reading without `receipt` is taken to have arrived at its event time and is marked `receipt_assumed`, because nobody recorded it.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import heapq
import json
import math
import re
from bisect import bisect_right
from typing import Any, Iterable, Mapping, Sequence

from . import clock

FORMAT = "twin-telemetry/v1"
KINDS = {"observation": "an independent measurement", "command": "what a controller asked for", "feedback": "what the device reports about itself", "forecast": "a prediction by somebody else, known before its event"}
INTERVALS = {"instant": "true at the event time", "mean_end": "mean of the interval that ends at the event time", "mean_begin": "mean of the interval that begins at the event time"}
ORIGINS = ("synthetic", "recorded")
MAX_READINGS = 500_000
MAX_HEADER = 1_000_000  # characters
LONGEST_INTERVAL_S = 86400 * 31
OUTSIDE = "outside the range of the sensor"
SKEW_S = 2.0  # an arrival may lie this much before its event, because two clocks never agree exactly
# (from, to): value * a + b
UNITS = {("degF", "degC"): (5 / 9, -160 / 9), ("K", "degC"): (1, -273.15), ("kW", "W"): (1000, 0), ("%", "1"): (0.01, 0), ("1", "%"): (100, 0), ("mph", "m/s"): (0.44704, 0), ("kt", "m/s"): (0.514444, 0),
         ("km/h", "m/s"): (1 / 3.6, 0), ("Btu/h", "W"): (0.29307107, 0), ("g/kg", "kg/kg"): (0.001, 0), ("lb/min", "kg/s"): (0.45359237 / 60, 0), ("kW/m2", "W/m2"): (1000, 0)}
UTC = dt.timezone.utc
WEB = "web"  # the source of a reading that a weather service gave. Nobody measured it at this building
SETTLE = 30  # minutes after a change of what the model controls
AT_SETPOINT = 0.1  # K from the setpoint within which the model is taken to hold it
WEB_MAX_AGE_S = 3600.0  # such a service has a new value only every 15 minutes, and a sensor has one every minute


def max_age(row: Mapping[str, Any], of_a_sensor: float) -> float:
    """How old this reading of the weather may be. An hour from a weather service, and never longer for a sensor because of it."""
    return max(of_a_sensor, WEB_MAX_AGE_S) if row.get("source") == WEB else of_a_sensor


def convert(value: float, unit: str | None, wanted: str | None) -> float:
    """A value in the unit of the model. A pair that needs more knowledge, such as an air density, is refused."""
    if unit == wanted:
        return value
    if (unit, wanted) not in UNITS:
        raise ValueError(f"no conversion from {unit or 'no unit'} to {wanted or 'no unit'}")
    a, b = UNITS[unit, wanted]
    return value * a + b


def _finite(v: Any) -> bool:
    try:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    except OverflowError:  # a whole number with hundreds of digits
        return False


def judge(point: Mapping[str, Any], row: Mapping[str, Any], wanted: str | None) -> tuple[Any, str | None]:
    """The value of a reading in the unit `wanted`, and why it does not count; None when it does. The model and the answer to a sender use this one rule.
    A command that is given back has no value and counts."""
    value, unit, quality = row.get("value"), row.get("unit") or point["unit"], row.get("quality") or "good"
    if quality != "good":
        return value, f"quality {quality}"
    if value is None and point["kind"] == "command":
        return None, None
    if not _finite(value):
        return value, "no finite number"
    try:
        value = convert(float(value), unit, wanted)
        low, high = (convert(float(v), point["unit"], wanted) for v in point["range"]) if point.get("range") else (-math.inf, math.inf)
    except ValueError as exc:
        return value, str(exc)
    return value, None if low <= value <= high else OUTSIDE


def units_of(header: Mapping[str, Any]) -> dict[str, str | None]:
    """The unit of EnergyPlus for every point, as far as the points themselves tell it. What belongs to no place in the model keeps its own."""
    return {p["point"]: next((b for a, b in UNITS if a == p["unit"] and a not in ("%", "1") and p.get("twin")), p["unit"]) for p in header["points"]}


def _occupied(doc: Any, tz: str | None) -> dict[str, Any]:
    """The hours of use, checked before anything is computed with them."""
    if not isinstance(doc, Mapping):
        raise ValueError("occupied must be an object with from and to")
    out = {"tz": tz, "days": list(range(7)), **doc}
    if not isinstance(out["tz"], str) or not out["tz"]:
        raise ValueError("occupied needs a time zone: tz here or in the header")
    clock.zone(out["tz"])
    for key in ("from", "to"):
        if not isinstance(out.get(key), str) or not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]|24:00", out[key]):
            raise ValueError(f"occupied: {key} must be a time such as 07:00")
    if not isinstance(out["days"], list) or any(isinstance(d, bool) or d not in range(7) for d in out["days"]):
        raise ValueError("occupied: days are numbers from 0, Monday, to 6")
    return out


class Header:
    """The points of a trace. `twin` names a point of the model, or 'weather.<driver>'."""

    def __init__(self, doc: Mapping[str, Any]):
        if doc.get("format") != FORMAT:
            raise ValueError(f"the first object must have format {FORMAT}")
        if doc.get("origin") not in ORIGINS:
            raise ValueError("origin must be synthetic or recorded, so that nobody takes one for the other")
        if len(json.dumps(doc)) > MAX_HEADER:
            raise ValueError(f"the header has more than {MAX_HEADER} characters")
        self.tz = doc.get("tz") or None
        if self.tz is not None and not isinstance(self.tz, str):
            raise ValueError("tz must be the name of a time zone")
        if self.tz:
            clock.zone(self.tz)
        self.points: dict[str, dict[str, Any]] = {}
        for p in doc.get("points") or ():
            name = p.get("point")
            if not isinstance(name, str) or not name or name in self.points:
                raise ValueError(f"every point needs its own name; {name!r} has none or is there twice")
            if any(p.get(k) is not None and not isinstance(p[k], str) for k in ("kind", "twin", "unit", "interval")):
                raise ValueError(f"{name}: kind, twin, unit and interval are texts")
            if p.get("kind") not in KINDS:
                raise ValueError(f"{name}: kind must be one of {', '.join(KINDS)}")
            if p.get("interval", "instant") not in INTERVALS:
                raise ValueError(f"{name}: interval must be one of {', '.join(INTERVALS)}")
            if p.get("interval", "instant") != "instant" and not (_finite(p.get("interval_s")) and 0 < p["interval_s"] <= LONGEST_INTERVAL_S):
                raise ValueError(f"{name}: a mean value needs interval_s, at most {LONGEST_INTERVAL_S}")
            if p.get("expires_s") is not None and not (_finite(p["expires_s"]) and 0 <= p["expires_s"] <= LONGEST_INTERVAL_S):
                raise ValueError(f"{name}: expires_s is a number of seconds, at most {LONGEST_INTERVAL_S}")
            if (span := p.get("range")) is not None and not (isinstance(span, list) and len(span) == 2 and all(map(_finite, span)) and span[0] < span[1]):
                raise ValueError(f"{name}: range is two numbers in the unit of the point, the lower one first")
            if p.get("optional") is not None and not (p["optional"] is True and str(p.get("twin")).startswith("weather.") and p["twin"] != "weather.dry_bulb_c"):
                raise ValueError(f"{name}: only weather other than the outdoor temperature can be optional")
            self.points[name] = {"twin": None, "unit": None, "interval": "instant", **p}
        if not self.points:
            raise ValueError("the trace has no points")
        self.doc = {**doc, "points": list(self.points.values())}
        if doc.get("occupied") is not None:
            self.doc["occupied"] = _occupied(doc["occupied"], self.tz)


def read_row(row: Mapping[str, Any], header: Header) -> dict[str, Any]:
    """One reading with both times in UTC. ValueError says why it can not be used."""
    name = row.get("point")
    p = header.points.get(name)
    if p is None:
        raise ValueError("unknown point")

    if row.get("fold") not in (None, 0, 1):
        raise ValueError("fold is 0 for the first or 1 for the second time")
    if any(row.get(k) is not None and not isinstance(row[k], str) for k in ("unit", "quality")):
        raise ValueError("unit and quality are texts")

    def instant(key: str) -> dt.datetime:
        text = row.get(key)
        if not isinstance(text, str):
            raise ValueError(f"no {key} time")
        try:
            if dt.datetime.fromisoformat(text.replace("Z", "+00:00")).tzinfo is None:
                if not header.tz:
                    raise ValueError(f"{key} time without offset, and the trace names no time zone")
                return clock.from_site_time(text, header.tz, row.get("fold"))
            return clock.parse_utc(text)
        except OverflowError as exc:
            raise ValueError(f"{key} time out of range") from exc

    event = instant("event")
    receipt = instant("receipt") if row.get("receipt") is not None else event
    if p["interval"] == "mean_begin":
        try:
            event += dt.timedelta(seconds=p["interval_s"])
        except OverflowError as exc:
            raise ValueError("event time out of range") from exc
        if row.get("receipt") is None:
            receipt = event
    if p["kind"] != "forecast" and (event - receipt).total_seconds() > SKEW_S:
        raise ValueError("arrived before it happened")
    revision = row.get("revision", 0)
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
        raise ValueError("revision must be a whole number")
    return {**({"receipt_assumed": True} if row.get("receipt") is None else {}), "point": name, "event": event, "receipt": receipt, "value": row.get("value"), "unit": row.get("unit") or p["unit"], "quality": row.get("quality") or "good", "source": row.get("source"), "revision": revision}


class MemorySource:
    """Readings that somebody adds. poll(t) gives those that had arrived by t and were not given before, in order of arrival."""

    def __init__(self, header: Mapping[str, Any], rows: Iterable[Mapping[str, Any]] = ()):
        self.header = Header(header)
        self._waiting: list[tuple[dt.datetime, int, dict[str, Any]]] = []
        self.refused: list[dict[str, Any]] = []
        self.per_point: dict[str, list[int]] = {}  # point -> readings, and those without a receipt time
        self.count, self._hash = 0, hashlib.sha256(json.dumps(self.header.doc, sort_keys=True).encode())
        self.add(rows)

    def add(self, rows: Iterable[Mapping[str, Any]]) -> None:
        for row in rows:
            self.count += 1
            if self.count > MAX_READINGS:
                raise ValueError(f"a trace has at most {MAX_READINGS} readings")
            self._hash.update(json.dumps(row, sort_keys=True).encode())
            try:
                reading = read_row(row, self.header)
            except (ValueError, TypeError) as exc:
                self.refused.append({"number": self.count, "point": str(row.get("point"))[:200], "event": str(row.get("event"))[:60], "why": str(exc)[:200]})
                continue
            counts = self.per_point.setdefault(reading["point"], [0, 0])
            counts[0] += 1
            counts[1] += reading.get("receipt_assumed", False)
            heapq.heappush(self._waiting, (reading["receipt"], self.count, reading))

    def poll(self, until: dt.datetime) -> list[dict[str, Any]]:
        out = []
        while self._waiting and self._waiting[0][0] <= until:
            out.append(heapq.heappop(self._waiting)[2])
        return out

    @property
    def sha256(self) -> str:
        return self._hash.hexdigest()

    def span(self) -> tuple[dt.datetime, dt.datetime] | None:
        events = [r["event"] for _, _, r in self._waiting]
        return (min(events), max(events)) if events else None


def parse_lines(text: str) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    """Header, rows and notes. A last line that was cut off while it was written is left out and named; any other bad line is an error."""
    lines = [(n, line) for n, line in enumerate(text.splitlines(), 1) if line.strip()]
    docs, notes = [], []
    for at, (number, line) in enumerate(lines):
        try:
            doc = json.loads(line, parse_constant=lambda _: None)
            if not isinstance(doc, dict):
                raise ValueError("not an object")
        except ValueError as exc:
            if at and at == len(lines) - 1 and not text.endswith("\n"):
                notes.append(f"line {number} is incomplete and was left out")
                break
            raise ValueError(f"line {number} is not a JSON object: {exc}") from exc
        docs.append(doc)
    if not docs:
        raise ValueError("the trace is empty")
    return docs[0], docs[1:], notes


class Known:
    """Everything that has arrived so far. Readings only come in; an answer given earlier can not change what is stored here, nor the reverse."""

    def __init__(self, header: Header, units: Mapping[str, str | None]):
        self.header, self.units = header, dict(units)  # units: point -> unit of the model
        self.rows: dict[str, dict[dt.datetime, list[dict[str, Any]]]] = {}
        self.order: dict[str, list[dt.datetime]] = {}
        self.excluded: dict[str, int] = {}
        self.changed: dict[str, dt.datetime] = {}  # the first event of a point that got another version; whoever built on it takes it out

    def exclude(self, why: str) -> None:
        self.excluded[why] = self.excluded.get(why, 0) + 1

    def accept(self, readings: Iterable[Mapping[str, Any]]) -> None:
        for r in readings:
            name, row = r["point"], dict(r)
            row["value"], row["why"] = judge(self.header.points[name], row, self.units.get(name, row["unit"]))
            row["good"] = row["why"] is None
            if not row["good"]:
                self.exclude(row["why"])
            same = self.rows.setdefault(name, {}).setdefault(row["event"], [])
            if any((s["revision"], s["value"], s["good"]) == (row["revision"], row["value"], row["good"]) for s in same):
                self.exclude("duplicate")
                continue
            if same:
                self.exclude("replaced by a later revision")
                self.changed[name] = min(self.changed.get(name, row["event"]), row["event"])
            else:
                order = self.order.setdefault(name, [])
                if order and row["event"] < order[-1]:
                    self.exclude("out of order, put in its place")
                    at = next(i for i in range(len(order), -1, -1) if i == 0 or order[i - 1] < row["event"])
                    order.insert(at, row["event"])
                else:
                    order.append(row["event"])
            same.append(row)

    def at(self, name: str, event: dt.datetime) -> dict[str, Any]:
        """The version of one event that counts: highest revision, then latest arrival, then the last one given."""
        return max(reversed(self.rows[name][event]), key=lambda r: (r["revision"], r["receipt"]))

    def newest(self, name: str, until: dt.datetime, after: dt.datetime | None = None, max_age_s: float | None = None) -> dict[str, Any] | None:
        """The newest good reading with after < event <= until. Bad ones on the way are counted in `passed`."""
        passed = 0
        for event in reversed(self.order.get(name, ())):
            if event > until:
                continue
            if after is not None and event <= after or max_age_s is not None and (until - event).total_seconds() > max_age_s:
                return None
            row = self.at(name, event)
            if row["good"]:
                return {**row, "age_s": (until - event).total_seconds(), "passed": passed}
            passed += 1
        return None

    def forecast_for(self, name: str, target: dt.datetime, max_gap_s: float) -> dict[str, Any] | None:
        """The forecast nearest to a future time, from those that have arrived."""
        near = sorted((abs((e - target).total_seconds()), e) for e in self.order.get(name, ()) if abs((e - target).total_seconds()) <= max_gap_s)
        return next(({**self.at(name, e), "gap_s": gap} for gap, e in near if self.at(name, e)["good"]), None)


# --- the reading that counts ----------------------------------------------------------------------
HOUSE = "zone_temp_c"  # the points of the little house carry no zone
LIMITS_C = (-40.0, 60.0)  # of a room sensor, when the recording gives no range. Ours
MINUTE = dt.timedelta(minutes=1)


def minute_of(event: dt.datetime) -> dt.datetime:
    """The end of the minute in which a reading was made: the target it is compared with. Each reading has exactly one."""
    whole = event.astimezone(dt.timezone.utc).replace(second=0, microsecond=0)
    return whole if whole == event else whole + MINUTE


def truth(known: Known, name: str, target: dt.datetime) -> dict[str, Any] | None:
    """The reading that counts for a target: the newest usable one of its minute."""
    order = known.order.get(name, ())
    at, about = bisect_right(order, target), known.header.points[name]
    while at and order[at - 1] > target - MINUTE:
        row = known.at(name, order[at - 1])
        if row["good"]:
            twin = str(about.get("twin") or "")
            room = twin == HOUSE or twin.endswith(".temp_c")
            return row if not room or about.get("range") or LIMITS_C[0] <= row["value"] <= LIMITS_C[1] else None
        at -= 1
    return None


# --- which point of the model a point of the trace stands for --------------------------------------
def bind(header: Header, points: Iterable[Mapping[str, Any]], graph: Mapping[str, Any] | None = None, unavailable: Iterable[str] = ()) -> list[dict[str, Any]]:
    """Each point of the trace with its place in the model, or why it has none. Nothing is guessed and no other building stands in.

    unavailable: points that the loaded engine did not find.
    """
    table, gone = {p["name"]: p for p in points}, set(unavailable)
    items = {e["id"]: e for e in (graph or {}).get("equipment", ())}
    zones = {z["id"]: z for z in (graph or {}).get("zones", ())}
    users: dict[tuple[str, str], list[str]] = {}
    for p in header.points.values():
        if p["twin"] and not p.get("secondary"):
            users.setdefault((p["twin"], p["kind"]), []).append(p["point"])
    out = []
    for p in header.points.values():
        twin = table.get(p["twin"]) if p["twin"] else None
        row = {"point": p["point"], "kind": p["kind"], "twin": p["twin"], "unit": p["unit"], "twin_unit": twin.get("unit") if twin else None, "status": "ok", "why": "", "candidates": [],
               "node": twin.get("key") if twin else None, "variable": twin.get("variable") if twin else None, "actuator": twin.get("actuator") if twin else None, "object": twin.get("object") if twin else None, "equipment": [], "zones": []}
        place = items.get(row["object"])
        while place:  # the terminal of a coil, then the air loop
            row["equipment"].append(place["id"])
            row["zones"] = row["zones"] or list(place.get("serves", ()))
            place = items.get(place.get("parent"))
        if row["object"] in zones:
            row["zones"] = [row["object"]]
            row["equipment"] = [e["id"] for e in items.values() if e.get("serves") == [row["object"]]]
        state = None
        if not p["twin"]:
            state = "unmapped", "the trace does not say which point of the model this is"
            row["candidates"] = [n for n, t in table.items() if t.get("unit") == p["unit"] and t["direction"] == ("input" if p["kind"] == "command" else "output")][:20]
        elif twin is None:
            state = "missing", f"the model has no point {p['twin']}"
            last = p["twin"].rpartition(".")[2]
            row["candidates"] = [n for n in table if n.rpartition(".")[2] == last][:20]
        elif p["twin"] in gone:
            state = "unavailable", "the loaded EnergyPlus model does not offer this variable or actuator"
        elif p["kind"] == "command" and not twin.get("writable"):
            state = "wrong direction", "a command needs a writable point"
        elif p["kind"] in ("observation", "feedback") and twin.get("writable") and not p["twin"].startswith("weather."):
            state = "wrong direction", f"an actuator is no measurement; compare with {twin.get('senses') or 'an output'}"
        elif len(users.get((p["twin"], p["kind"]), ())) > 1 and not p.get("secondary"):
            state = "ambiguous", f"{', '.join(users[p['twin'], p['kind']])} all name {p['twin']}; mark all but one as secondary"
        elif p["unit"] != twin.get("unit") and (p["unit"], twin.get("unit")) not in UNITS:
            state = "unit", f"no conversion from {p['unit'] or 'no unit'} to {twin.get('unit') or 'no unit'}"
        elif p.get("secondary"):
            state = "secondary", "kept for reading, not used"
        if state:
            row["status"], row["why"] = state
        out.append(row)
    return out


def _part_of(twin: str) -> str:
    return twin.rsplit(".", 1)[0]


def _zone_of(owner: str, zones: Iterable[str]) -> str | None:
    return next((z for z in sorted(zones, key=len, reverse=True) if owner == z or owner.startswith(z + "_")), None)


def states_of(kept: Sequence[Mapping[str, Any]], twins: Mapping[str, str]) -> dict[str, list[str]]:
    """What the model controls at each minute, for every point: does it hold a setpoint of the zone and of the supply air, or does the
    temperature float? The model errs by little where a setpoint is held and by much where nothing is controlled."""
    point_of = {t: n for n, t in twins.items()}
    zones = sorted({_part_of(t) for t in point_of if t.endswith(".temp_c")})
    supplies = sorted(_part_of(t) for t in point_of if t.endswith(".supply_temp_c"))

    def series(point: str, cooling: str, heating: str | None) -> list[str]:
        out, before, since = [], None, SETTLE
        for r in kept:
            v = (r["predictions"].get(point) or {}).get("simulated")
            cool, heat = ((r["commands"].get(c) or {}).get("used") if c else None for c in (cooling, heating))
            if v is None or cool is None and heat is None:
                now = "?"
            elif cool is not None and v >= cool - AT_SETPOINT:
                now = "cooling" if v <= cool + AT_SETPOINT else "too warm"
            else:
                now = "heating" if heat is not None and v <= heat + AT_SETPOINT else "free"
            since = 1 if before is not None and now != before else since + 1
            before = now
            out.append("turning" if since <= SETTLE else now)
        return out
    zone = {z: series(point_of[f"{z}.temp_c"], f"{z}.cooling_setpoint_c", f"{z}.heating_setpoint_c") for z in zones}
    supply = {a: series(point_of[f"{a}.supply_temp_c"], f"{a}.cooling_supply_setpoint_c", None) for a in supplies}
    out = {}
    for n, t in twins.items():
        z = _zone_of(_part_of(t), zones)
        own = [zone[z]] if z else [] if t.endswith(".supply_temp_c") else list(zone.values())
        air = supply.values() if t.endswith((".supply_temp_c", ".outlet_temp_c")) else ()
        out[n] = ["turning" if "turning" in x else " / ".join(x) for x in zip(*own, *air)] or ["?"] * len(kept)
    return out
