"""One-minute-ahead predictions: at time t say what a sensor will show at t + 60 s, store that, and only then look at the sensor.

The order of one step is fixed: take the readings that had arrived by t, choose weather and commands from them, let EnergyPlus simulate
one minute, store the prediction, go to t + 60 s. What a prediction may use is only what `Known` holds, and the reading of t + 60 s is
added there after the prediction is stored. In a replay the source holds the whole recording and gives out each reading when it arrives. Stored steps are only added. Each carries the hash of the one before it, so a changed or missing step shows.

EnergyPlus has no actuator for air pressure, sky temperature, ground or rain. For a forecast these come from a weather file that is
made here and holds the same constants in every hour, because the real file of the model knows the future.
"""
from __future__ import annotations

import bisect
import datetime as dt
import hashlib
import json
import math
import time
import uuid
import zlib
from typing import Any, Callable, Iterable, Mapping

from adapter_contract import RunConfig

from . import blend, graph, idf, model, profiles, telemetry
from .telemetry import Known, MemorySource

FORMAT = "twin-forecast/v2"
UTC, STEP = dt.timezone.utc, dt.timedelta(seconds=60)
MAX_INTERVALS, MAX_LEAD_IN = 2880, 2880
STEPS = (1, 2, 3, 5, 10, 15, 20, 30)  # minutes of one step
# A repeated minute may differ from the stored one by this share of the value, or by this much in its own unit if that is more.
REPEAT_TOLERANCE = 1e-3
MAX_STORED_MB = 2000
# name: actuator, unit, limits, output that shows what EnergyPlus used, value when nobody measures it
DRIVERS = {
    "dry_bulb_c": ("Outdoor Dry Bulb", "degC", (-60, 60), "Site Outdoor Air Drybulb Temperature", None),
    "relative_humidity_pct": ("Outdoor Relative Humidity", "%", (1, 100), "Site Outdoor Air Relative Humidity", 50.0),
    "direct_w_m2": ("Direct Solar", "W/m2", (0, 1400), "Site Direct Solar Radiation Rate per Area", 0.0),
    "diffuse_w_m2": ("Diffuse Solar", "W/m2", (0, 1400), "Site Diffuse Solar Radiation Rate per Area", 0.0),
    "wind_speed_m_s": ("Wind Speed", "m/s", (0, 60), "Site Wind Speed", 3.0),
    "wind_direction_deg": ("Wind Direction", "deg", (0, 360), "Site Wind Direction", 0.0),
}
FIXED = {"air pressure": "standard atmosphere at the elevation of the site", "sky temperature": "computed by EnergyPlus from the constants of the made weather file", "ground temperature": "from the model, or the monthly normals in the header of its weather file", "rain and snow": "none"}
MODES = {
    "persistence": {"claim": "causal", "text": "The newest measured weather that had arrived by the decision time stays for one more minute."},
    "forecast": {"claim": "causal", "text": "A weather forecast that had arrived by the decision time, and persistence where there is none."},
    "retrospective": {"claim": "retrospective", "text": "Weather measured during the predicted minute. It was not known at the decision time, so this is no forecast."},
    "weather_file": {"claim": "conditional", "text": "The weather file of the model. It holds later hours, so this is a simulation under assumed weather and no forecast."},
}
DEFAULTS = {"weather": "persistence", "lead_in_minutes": 720, "intervals": 60, "weather_max_age_s": 3600, "correction_minutes": 5.0, "targets": None}
# How a prediction leans on the readings. Not named in the settings: the rule of the versions before, so that what they stored stays what it is.
CORRECTIONS = {"recent": "EnergyPlus, moved by the usual difference of the last minutes (correction_minutes)", blend.RULE: "the last reading, and as much of the change that EnergyPlus computes as past minutes say (blend.py)"}


def availability(counts: Mapping[str, tuple[int, int]]) -> dict[str, Any]:
    """counts: point -> readings used, and how many of them have no receipt time and are taken to have arrived at their event time."""
    used, assumed = (sum(c[i] for c in counts.values()) for i in (0, 1))
    return {"availability": f"assumed for {assumed} of {used} readings" if assumed else "recorded", "assumed_receipts": {name: c[1] for name, c in sorted(counts.items()) if c[1]}}


def readings_of(record: Mapping[str, Any]) -> Iterable[tuple[str, str, bool]]:
    """Point, event time and whether the arrival was assumed, for each reading one stored step looked at."""
    for entry in (*record.get("weather", {}).values(), *record.get("commands", {}).values()):
        for origin in (entry, entry.get("accepted", {})):
            if "point" in origin:
                yield origin["point"], origin["event"], origin.get("receipt_assumed", False)
    for name, p in record.get("predictions", {}).items():
        if p.get("last_event"):
            yield name, p["last_event"], p.get("last_receipt_assumed", False)


CONDITION = "causal only if every reading without a receipt time had arrived by its event time; the recording does not show this"


class Interrupted(Exception):
    pass


class Overfull(Exception):
    pass


def iso(t: dt.datetime) -> str:
    return t.astimezone(UTC).isoformat()


def made_weather(epw: bytes, values: Mapping[str, float]) -> bytes:
    """A weather file with the header of the model's own file and the same constants in all 8760 hours."""
    lines = epw.decode("latin-1").splitlines()
    head = lines[:8]
    elevation = float(head[0].split(",")[9])
    pressure = 101325 * (1 - 2.25577e-5 * elevation) ** 5.25588
    db, rh = values["dry_bulb_c"], max(1.0, values["relative_humidity_pct"])
    gamma = math.log(rh / 100) + 17.625 * db / (243.04 + db)
    dew = 243.04 * gamma / (17.625 - gamma)
    # 9999 lets EnergyPlus compute the infrared radiation of the sky from half cloud cover.
    tail = f"{db:.1f},{dew:.1f},{rh:.0f},{pressure:.0f},0,0,9999,0,0,0,0,0,0,0,{values['wind_direction_deg']:.0f},{values['wind_speed_m_s']:.1f},5,5,20,7000,9,999999999,20,0,0,99,0.2,0,0"
    rows = []
    day = dt.date(2025, 1, 1)
    while day.year == 2025:
        rows += [f"2025,{day.month},{day.day},{h},60,made,{tail}" for h in range(1, 25)]
        day += dt.timedelta(days=1)
    head[5] = "COMMENTS 1,made for a forecast: constant values in every hour"
    head[6] = "COMMENTS 2,no value of a later time is in this file"
    return ("\r\n".join(head + rows) + "\r\n").encode("latin-1")


def point_table(text: str, root: Any) -> dict[str, Any]:
    """The points of the model, with the weather as inputs and with what EnergyPlus used as outputs."""
    table = profiles.for_model(text, root)
    points = [dict(p) for p in table["points"]]
    for name, (control, unit, (low, high), variable, _) in DRIVERS.items():
        points.append({"name": f"weather.{name}", "direction": "input", "unit": unit, "value_type": "number", "writable": True, "actuator": ["Weather Data", control, "Environment"], "low": low, "high": high, "required": True})
        points.append({"name": f"weather_used.{name}", "direction": "output", "unit": unit, "value_type": "number", "writable": False, "variable": variable, "key": "Environment", "required": True})
    points.append({"name": "weather_used.sky_temp_c", "direction": "output", "unit": "degC", "value_type": "number", "writable": False, "variable": "Site Sky Temperature", "key": "Environment", "required": False})
    return {**table, "points": points}


def settings(body: Mapping[str, Any]) -> dict[str, Any]:
    out = {**DEFAULTS, **{k: v for k, v in body.items() if v is not None}}
    if out["weather"] not in MODES:
        raise ValueError(f"weather must be one of {', '.join(MODES)}")
    if out.get("correction", "recent") not in CORRECTIONS:
        raise ValueError(f"correction must be one of {', '.join(CORRECTIONS)}")
    if out.get("correction") == "recent":
        del out["correction"]
    if not 1 <= out["intervals"] <= MAX_INTERVALS or not 0 <= out["lead_in_minutes"] <= MAX_LEAD_IN:
        raise ValueError(f"intervals must be 1 to {MAX_INTERVALS} and lead_in_minutes 0 to {MAX_LEAD_IN}")
    step = out.pop("step_minutes", 1)
    if step not in STEPS:
        raise ValueError(f"step_minutes must be one of {', '.join(map(str, STEPS))}")
    if step > 1:  # said only then, so that what was stored with one minute stays what it was
        if out["intervals"] % step or out["lead_in_minutes"] % step or "correction" not in out:
            raise ValueError("steps of more than a minute need intervals and lead_in_minutes that are full steps, and the learned correction")
        out["step_minutes"] = step
    return out


def longest_step(text: str, wanted: int) -> int:
    """The step that this model can take. Walls that are computed by finite differences or with moisture need 3 minutes or less."""
    m = idf.Model(text)
    ways = [i.get(0) for i in m.all("HeatBalanceAlgorithm")] + [f for i in m.items if i.kind.casefold().startswith("surfaceproperty:heattransferalgorithm") for f in i.fields[1:]]
    fine = any("finitedifference" in w.casefold() or "combinedheatandmoisture" in w.casefold() for w in ways)
    return min(wanted, 3) if fine else wanted


def plan(adapter: Any, text: str, epw: bytes, source: MemorySource, body: Mapping[str, Any]) -> dict[str, Any]:
    """Everything a forecast needs, fixed before it starts. ValueError names what is missing."""
    cfg = settings(body)
    header = source.header
    offset = model.location(epw)[2]
    local = dt.timezone(dt.timedelta(hours=offset))
    first = telemetry.clock.parse_utc(cfg["first_issue_at"])
    if first.second or first.microsecond:
        raise ValueError("first_issue_at must be a whole minute")
    step = cfg.get("step_minutes", 1) * STEP
    begin = (first - cfg["lead_in_minutes"] * STEP).astimezone(local)
    if begin.minute % (step // STEP):
        raise ValueError(f"first_issue_at must be a full step of {step // STEP} minutes")
    if (begin.hour, begin.minute) == (0, 0):
        if not cfg["lead_in_minutes"]:
            raise ValueError("a forecast can not begin at midnight of local standard time without lead_in_minutes: EnergyPlus gives no value before the end of its first minute")
        begin += step
    end = (first + (cfg["intervals"]) * STEP).astimezone(local)
    if begin.year != end.year:
        raise ValueError("a forecast must stay in one year of local standard time")
    if any((begin.date() + dt.timedelta(days=i)).timetuple()[1:3] == (2, 29) for i in range((end.date() - begin.date()).days + 1)):
        raise ValueError("29 February is not supported: the weather year has no leap day")
    table = point_table(text, adapter.root)
    built = graph.build(idf.Model(text, idf.schema(adapter.root)))
    bound = telemetry.bind(header, table["points"], built)
    usable = {b["point"]: b for b in bound if b["status"] == "ok"}
    weather = {}
    for b in usable.values():
        if b["twin"].startswith("weather."):
            weather.setdefault("forecast" if b["kind"] == "forecast" else "observation", {})[b["twin"][8:]] = b["point"]
    seen = weather.get("observation", {})
    if cfg["weather"] != "weather_file" and "dry_bulb_c" not in seen:
        raise ValueError("this trace has no usable outdoor temperature (twin weather.dry_bulb_c); choose weather_file for a conditional simulation")
    wanted = cfg["targets"] or [b["point"] for b in usable.values() if b["kind"] == "observation" and not b["twin"].startswith("weather")]
    wanted = list(dict.fromkeys(wanted))  # a name given twice would be learned from twice
    if unknown := [t for t in wanted if t not in usable or usable[t]["kind"] not in ("observation", "feedback")]:
        raise ValueError(f"not usable as a target: {', '.join(unknown[:5])}. " + "; ".join(f"{b['point']}: {b['why']}" for b in bound if b["point"] in unknown[:5]))
    if not wanted:
        raise ValueError("no point of the trace can be predicted by this model: " + "; ".join(f"{b['point']}: {b['why']}" for b in bound if b["status"] != "ok")[:600])
    arrival = availability({name: tuple(source.per_point.get(name, (0, 0))) for name in usable})
    if arrival["assumed_receipts"] and MODES[cfg["weather"]]["claim"] == "causal":
        arrival["claim_condition"] = CONDITION
    return {**arrival, "config": cfg, "begin": iso(begin), "first": iso(first), "last_target": iso(end), "utc_offset_h": offset, "table": table, "graph": built, "bindings": bound, "targets": list(wanted), "weather_points": weather,
            "assumed": {k: d[4] for k, d in DRIVERS.items() if k not in seen and cfg["weather"] != "weather_file"}}


class Forecaster:
    """One forecast. `keep(k, record)` stores a step before the next readings are taken; `stored` are the steps of an earlier, interrupted try."""

    def __init__(self, adapter: Any, text: str, epw: bytes, source: MemorySource, body: Mapping[str, Any], planned: Mapping[str, Any] | None = None):
        self.adapter, self.text, self.epw, self.source = adapter, text, epw, source
        self.plan = p = planned or plan(adapter, text, epw, source, body)
        self.cfg = p["config"]
        self.table = profiles.Table(p["table"])
        self.bound = {b["point"]: b for b in p["bindings"] if b["status"] == "ok"}
        self.commands = {b["twin"]: b["point"] for b in self.bound.values() if b["kind"] == "command"}
        self.known = Known(source.header, {n: b["twin_unit"] for n, b in self.bound.items()})
        self.begin, self.first = (dt.datetime.fromisoformat(p[k]) for k in ("begin", "first"))
        self.step_minutes = self.cfg.get("step_minutes", 1)
        self.step = self.step_minutes * STEP
        self.lead_in = round((self.first - self.begin).total_seconds() / 60)
        self.accepted: dict[str, dict[str, Any]] = {}
        self.offsets: dict[str, tuple[float, dt.datetime]] = {}
        self.learned: dict[str, list[tuple[dt.datetime, int, Any]]] = {}  # per target: event, minute and the correction after it, oldest first
        self.simulated: dict[str, list[float | None]] = {t: [] for t in p["targets"]}
        self.blends = {t: blend.Blend() for t in p["targets"]} if self.cfg.get("correction") == blend.RULE else {}
        self._new: dict[str, set[dt.datetime]] = {t: set() for t in self.blends}  # events of readings that arrived and are not in the blend yet
        self._why: dict[str, str] = {}  # why the last reading that was taken back is not used
        self.oracle: Known | None = None
        self.chain = hashlib.sha256(json.dumps([FORMAT, p["config"], p["begin"], model.sha256(text), hashlib.sha256(epw).hexdigest()], sort_keys=True).encode()).hexdigest()
        self.latency: list[float] = []

    # --- choosing inputs -----------------------------------------------------------------------
    def weather(self, t: dt.datetime) -> tuple[dict[str, dict[str, Any]], list[str]]:
        mode, out, stale = self.cfg["weather"], {}, []
        if mode == "weather_file":
            return {}, []
        points = self.plan["weather_points"]
        for name, (_, _, (low, high), _, neutral) in DRIVERS.items():
            row = rule = None
            if mode == "retrospective" and name in points["observation"]:
                row, rule = self.oracle.newest(points["observation"][name], t + self.step, t), "measured during the predicted minute"
            if mode == "forecast" and name in points.get("forecast", {}):
                row, rule = self.known.forecast_for(points["forecast"][name], t + self.step, 1800), "forecast that had arrived"
            if row is None and name in points["observation"]:
                row, rule = self.known.newest(points["observation"][name], t), "persistence"
                if row is None or row["age_s"] > telemetry.max_age(row, self.cfg["weather_max_age_s"]):
                    if self.known.header.points[points["observation"][name]].get("optional"):
                        out[name] = {"value": neutral, "rule": "assumed constant, because nothing has arrived" if row is None else "assumed constant, because the last reading is too old"}
                        continue
                    stale.append(f"weather.{name}")
                    rule = "too old, still used"
            if row is None:
                out[name] = {"value": neutral if name not in points["observation"] or neutral is not None else self.start_values["dry_bulb_c"], "rule": "nothing measured has arrived" if name in points["observation"] else "assumed constant"}
                continue
            value = min(max(row["value"], low), high)
            out[name] = {"value": round(value, 4), "rule": rule + ("" if value == row["value"] else f", limited from {row['value']:g}"), **self._origin(row)}
        return out, stale

    @staticmethod
    def _origin(row: Mapping[str, Any]) -> dict[str, Any]:
        return {"point": row["point"], "event": iso(row["event"]), "receipt": iso(row["receipt"]), **({"receipt_assumed": True} if row.get("receipt_assumed") else {}), "revision": row["revision"], **({"source": telemetry.WEB} if row.get("source") == telemetry.WEB else {}), **({"age_s": row["age_s"], "passed": row["passed"]} if "age_s" in row else {"gap_s": row["gap_s"]})}

    def _offers(self, twin: str, point: str, t: dt.datetime, expires: float | None) -> list[tuple[dt.datetime, dict[str, Any] | None]]:
        """What may take the place of the command in force, newest first: (event, command), or None for a release, which ends the list.
        Refused commands on the way are passed over. The event of the command in force is read again, because it may have been corrected."""
        old, out = self.accepted.get(twin), []
        begin = dt.datetime.fromisoformat(old["event"]) if old else None
        for event in reversed(self.known.order.get(point, ())):
            if event > t:
                continue
            if begin is not None and event < begin or expires is not None and (t - event).total_seconds() > expires:
                break
            row = self.known.at(point, event)
            if not row["good"]:
                continue
            if row["value"] is None:
                return [*out, (event, None)]
            if event == begin and row["value"] == old["value"] and row["revision"] == old["revision"]:
                break
            try:
                self.table.check({twin: row["value"]})
            except (ValueError, KeyError):
                continue
            out.append((event, {"value": row["value"], **self._origin({**row, "age_s": 0, "passed": 0}), "expires_at": iso(event + dt.timedelta(seconds=expires)) if expires is not None else None}))
            for key in ("age_s", "passed"):
                del out[-1][1][key]
        return out

    def requests(self, t: dt.datetime, sample: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        """What the controller had asked for by t, and which command of each point is in force: the newest one, by event time, that was not refused.

        An accepted command ends by its own event time, whatever came after it: it is used while its age is at most expires_s.
        A refused command changes nothing, also not what an earlier release or correction said. Of values that depend on each other
        the newest are refused first.
        """
        out, offers, held = {}, {}, self.accepted
        refusal = lambda exc: f"refused: {str(exc).strip(chr(34) + chr(39))}"
        for twin, point in self.commands.items():
            expires = self.source.header.points[point].get("expires_s")
            if old := held.get(twin):
                event = dt.datetime.fromisoformat(old["event"])
                if expires is not None and (t - event).total_seconds() > expires or not self.known.at(point, event)["good"]:
                    del held[twin]
            row = self.known.newest(point, t)
            if row is None:
                out[twin] = {"requested": None, "rule": "no command yet"}
                continue
            out[twin] = entry = {"requested": row["value"], **self._origin(row), "rule": "used"}
            if expires is not None and row["age_s"] > expires:
                entry["rule"] = f"older than {expires:g} s: given back to the model"
            elif row["value"] is None:
                entry["rule"] = "released by the controller"
            else:
                try:
                    self.table.check({twin: row["value"]})
                except (ValueError, KeyError) as exc:
                    entry["rule"] = refusal(exc)
            if found := self._offers(twin, point, t, expires):
                group = "house" if self.table.profile == profiles.HOUSE else self.table.inputs[twin].get("below", twin)
                offers.setdefault(group, {})[twin] = found
        for group in offers.values():
            while True:
                picked = {twin: found[0] for twin, found in group.items() if found}
                after = {k: c for k, c in held.items() if k not in picked} | {k: c for k, (_, c) in picked.items() if c}
                changed = [k for k, (_, c) in picked.items() if c and (k not in held or held[k]["value"] != c["value"])]  # the same value only renews its own command
                try:
                    if changed:
                        together = {k: c["value"] for k, c in after.items()}
                        self.table.check(together)
                        self.table.check_together(together, sample)
                except (ValueError, KeyError) as exc:
                    newest = max(picked[k][0] for k in changed)
                    for k in changed:
                        if picked[k][0] == newest:
                            group[k].pop(0)
                            if out[k]["rule"] == "used":
                                out[k]["rule"] = refusal(exc)
                    continue
                held.clear()
                held.update(after)
                break
        for twin, entry in out.items():
            command = held.get(twin)
            entry["used"] = command["value"] if command else None
            if command:
                entry["accepted"] = {**command, "age_s": (t - dt.datetime.fromisoformat(command["event"])).total_seconds()}
        return out

    def accept(self, t: dt.datetime) -> None:
        got = self.source.poll(t)
        self.known.accept(got)
        for r in got:
            if r["point"] in self._new:
                self._new[r["point"]].add(r["event"])

    def _blend(self, t: dt.datetime) -> None:
        """Hand each sensor's new, corrected and withdrawn readings over. Of several in one minute the newest good one counts."""
        minute = lambda event: math.ceil((event - self.begin).total_seconds() / 60 - 1e-9)
        for name, b in self.blends.items():
            self.known.changed.pop(name, None)
            for event in sorted(e for e in self._new[name] if e <= t):
                self._new[name].discard(event)
                m = minute(event)
                if not 0 <= m < len(self.simulated[name]):
                    continue
                order, value = self.known.order[name], None
                at = bisect.bisect_right(order, self.begin + m * STEP)
                while at and minute(order[at - 1]) == m:
                    if (row := self.known.at(name, order[at - 1]))["good"]:
                        value = row["value"]
                        break
                    self._why[name] = row["why"]
                    at -= 1
                b.put(m, value)

    def learn(self, t: dt.datetime) -> None:
        """Move each correction towards the newest difference between a sensor and the simulation of the same minute."""
        if self.blends:
            return self._blend(t)
        for name in self.plan["targets"]:
            used = self.learned.setdefault(name, [])
            again = None
            if (first := self.known.changed.pop(name, None)) is not None:  # a reading that was used got another value or was withdrawn
                again = next((n for n, u in enumerate(used) if u[0] >= first), None)
            row = self.known.newest(name, t)
            if row is not None:
                index = math.ceil((row["event"] - self.begin).total_seconds() / 60 - 1e-9)
                now = self.offsets.get(name) if again is None else self._fold(name, used, again)
                again = None
                if 0 <= index < len(self.simulated[name]) and self.simulated[name][index] is not None and (now is None or row["event"] > now[1]):
                    place = next((n + 1 for n in range(len(used) - 1, -1, -1) if used[n][0] < row["event"]), 0)  # later ones may be there that were withdrawn
                    used.insert(place, (row["event"], index, None))
                    again = place
            if again is not None:
                self._fold(name, used, again)

    def _fold(self, name: str, used: list[tuple[dt.datetime, int, Any]], start: int) -> tuple[float, dt.datetime] | None:
        """The correction from the readings that were used, with what is known about them now, from one of them on. What was issued before stays as it was."""
        old = used[start - 1][2] if start else None
        for n in range(start, len(used)):
            event, index, _ = used[n]
            row = self.known.at(name, event)
            if row["good"]:
                error = row["value"] - self.simulated[name][index]
                gain = 1 - math.exp(-(event - old[1]).total_seconds() / 60 / self.cfg["correction_minutes"]) if old and self.cfg["correction_minutes"] else 1.0
                old = (error if old is None else old[0] + gain * (error - old[0]), event)
            used[n] = (event, index, old)
        if old is None:
            self.offsets.pop(name, None)
        else:
            self.offsets[name] = old
        return old

    # --- the loop ------------------------------------------------------------------------------
    def start(self, stop: Any = None) -> Any:
        self.accept(self.begin)
        if self.cfg["weather"] == "retrospective":
            self.oracle = Known(self.source.header, self.known.units)
            self.oracle.accept(r for _, _, r in sorted(self.source._waiting, key=lambda w: w[:2]))
        weather = self.epw
        if self.cfg["weather"] != "weather_file":
            self.start_values = {k: d[4] for k, d in DRIVERS.items()}
            for name, point in self.plan["weather_points"]["observation"].items():
                if row := self.known.newest(point, self.begin):
                    self.start_values[name] = row["value"]
            if self.start_values["dry_bulb_c"] is None:
                raise ValueError(f"no outdoor temperature had arrived by {iso(self.begin)}, when the lead-in starts")
            weather = made_weather(self.epw, self.start_values)
        local = self.begin.astimezone(dt.timezone(dt.timedelta(hours=self.plan["utc_offset_h"])))
        doc = self.plan["table"]
        self.artifacts = {"model.idf": self.text.encode(), "effective.idf": model.live_idf(self.text, local.date(), **({"minutes": self.step_minutes} if self.step_minutes > 1 else {})).encode(), "weather.epw": weather, "points.json": (json.dumps(doc, indent=1) + "\n").encode()}
        return self.adapter.start(RunConfig(str(uuid.uuid4()), "forecast", self.adapter.engine, self.adapter.engine_version, 60 * self.step_minutes, config={"start_at": local.strftime("%m-%dT%H:%M"), **({"engine_minutes": self.step_minutes} if self.step_minutes > 1 else {})}, artifacts=self.artifacts), **({"stop": stop} if getattr(self.adapter, "start_can_stop", False) else {}))

    def note(self, values: Mapping[str, Any]) -> None:
        """One value a minute, so that every reading finds the one of its time. Within a longer step they lie on a line."""
        for name in self.plan["targets"]:
            row, now = self.simulated[name], values.get(self.bound[name]["twin"])
            last = row[-1] if row else None
            between = range(1, self.step_minutes) if row else ()
            row += [None if last is None or now is None else last + (now - last) * n / self.step_minutes for n in between]
            row.append(now)

    def run(self, keep: Callable[[int, dict[str, Any], str, float], None], stop: Any = None, stored: Iterable[Mapping[str, Any]] = (), progress: Callable[[int, int], None] = lambda *_: None) -> dict[str, Any]:
        stored = {s["k"]: s for s in stored}
        if any(s.get("format") != FORMAT for s in stored.values()):
            raise RuntimeError("these steps were stored by an earlier version, which did not keep where each command and reading came from, so they can not be continued; start the forecast again")
        counts, read = {"lead-in": 0, "issued": 0, "withheld": 0}, {}
        try:
            state = self.start(stop)
        except RuntimeError:
            if stop is not None and stop.is_set():
                raise Interrupted from None
            raise
        total, began = (self.lead_in + self.cfg["intervals"]) // self.step_minutes, time.perf_counter()
        repeated, largest = 0, 0.0
        try:
            sample = dict(self.adapter.read_points(state))
            self.note(sample)
            missing = set(state.data.get("missing", ()))
            for k in range(total):
                if stop is not None and stop.is_set():
                    raise Interrupted
                t = self.begin + k * self.step
                self.accept(t)
                self.learn(t)
                old = stored.get(k)
                if old:  # what was decided then is repeated, also when a reading has come in since
                    weather, asked, stale = old["weather"], old["commands"], old["stale"]
                    self.accepted = {n: {key: v for key, v in c["accepted"].items() if key != "age_s"} for n, c in asked.items() if "accepted" in c}
                else:
                    weather, stale = self.weather(t)
                    asked = self.requests(t, sample)
                inputs = {f"weather.{n}": w["value"] for n, w in weather.items()} | {n: c["used"] for n, c in asked.items()}
                clocked = time.perf_counter()
                sample = dict(self.adapter.advance(state, 60 * self.step_minutes, inputs).points)
                spent = (time.perf_counter() - clocked) * 1000
                self.latency.append(spent)
                self.note(sample)
                if old:
                    repeated += 1
                    for name, p in old["predictions"].items():
                        now = self.simulated[name][-1]
                        if (p["simulated"] is None) != (now is None):
                            raise RuntimeError(f"step {k} can not be repeated: {name} was {p['simulated']} and is {now}")
                        if now is not None:
                            largest = max(largest, off := abs(now - p["simulated"]))
                            if off > REPEAT_TOLERANCE * max(1.0, abs(now)):
                                raise RuntimeError(f"step {k} can not be repeated: {name} was {p['simulated']:g} and is {now:g}")
                    record = {key: old[key] for key in old if key != "chain"}
                else:
                    record = self.record(k, t, weather, asked, stale, sample, dict(self.adapter.applied(state)), missing)
                self.chain = hashlib.sha256((self.chain + json.dumps(record, sort_keys=True)).encode()).hexdigest()
                if old and old["chain"] != self.chain:
                    raise RuntimeError(f"the stored step {k} does not fit to the ones before it")
                if not old:
                    keep(k, record, self.chain, spent)
                counts[record["status"]] += 1
                for point, event, assumed in readings_of(record):
                    read[point, event] = read.get((point, event), False) or assumed
                progress(k + 1, total)
        finally:
            self.adapter.stop(state)
        ms = sorted(self.latency)
        at = lambda q: round(ms[min(len(ms) - 1, int(q * len(ms)))], 2)
        per_point: dict[str, list[int]] = {}
        for (point, _), assumed in read.items():
            c = per_point.setdefault(point, [0, 0])
            c[0] += 1
            c[1] += assumed
        arrival = availability(per_point)
        if arrival["assumed_receipts"] and MODES[self.cfg["weather"]]["claim"] == "causal":
            arrival["claim_condition"] = CONDITION
        judged = counts["issued"] + counts["withheld"]
        return {**arrival, "steps": total, "lead_in": counts["lead-in"], "issued": counts["issued"], "withheld": counts["withheld"], "coverage": round(counts["issued"] / judged, 4) if judged else None, "repeated_after_interruption": repeated, "largest_repeat_difference": round(largest, 6) if repeated else None, "wall_s": round(time.perf_counter() - began, 2),
                "step_ms": {"p50": at(0.5), "p95": at(0.95), "p99": at(0.99), "max": round(ms[-1], 2)}, "excluded_readings": dict(self.known.excluded), "refused_readings": len(self.source.refused), "chain": self.chain,
                "engine_missing": sorted(missing)}

    def record(self, k: int, t: dt.datetime, weather: Mapping, asked: Mapping, stale: list[str], sample: Mapping, applied: Mapping, missing: set[str]) -> dict[str, Any]:
        predictions = {}
        for name in self.plan["targets"]:
            twin = self.bound[name]["twin"]
            now, last = sample.get(twin), self.known.newest(name, t)
            shift, learned = self.offsets.get(name), None
            if (b := self.blends.get(name)) and now is not None and (found := b.predict(self.simulated[name], len(self.simulated[name]) - 1)):
                shift, learned = (found[0] - now, None), found[1]
            predictions[name] = {"simulated": now, "correction": round(shift[0], 4) if shift else None, "value": round(now + (shift[0] if shift else 0.0), 4) if now is not None else None,
                                 "last": round(last["value"], 4) if last else None, "last_event": iso(last["event"]) if last else None, "last_age_s": last["age_s"] if last else None,
                                 **({"last_receipt_assumed": True} if last and last.get("receipt_assumed") else {}),
                                 **({"no_correction": f"every reading it was made from was withdrawn, the last one because: {self.known.at(name, self.learned[name][-1][0])['why']}"} if shift is None and self.learned.get(name) else {}),
                                 **({"no_correction": f"every reading it was made from was withdrawn, the last one because: {self._why[name]}"} if name in self._why and b and shift is None else {}),
                                 **({"learned": learned} if learned else {})}
        why = [f"{x} is older than {telemetry.max_age(weather[x[8:]], self.cfg['weather_max_age_s']):g} s" for x in stale]
        gone = [n for n in self.plan["targets"] if self.bound[n]["twin"] in missing]
        return {"format": FORMAT, "k": k, "issue_at": iso(t), "cutoff": iso(t), "target": iso(t + self.step), "status": "lead-in" if k * self.step_minutes < self.lead_in else "withheld" if why else "issued", "why": why + [f"EnergyPlus has no {self.bound[n]['twin']}" for n in gone],
                "stale": list(stale), "weather": dict(weather), "weather_used": {n: sample.get(f"weather_used.{n}") for n in (*DRIVERS, "sky_temp_c")}, "commands": dict(asked),
                "applied": {n: applied.get(n) for n in asked}, "predictions": predictions}


# --- scores --------------------------------------------------------------------------------------
def _errors(rows: list[tuple[str, float]]) -> dict[str, Any] | None:
    if not rows:
        return None
    e = [x for _, x in rows]
    return {"n": len(e), "mae": round(sum(map(abs, e)) / len(e), 4), "rmse": round(math.sqrt(sum(x * x for x in e) / len(e)), 4), "bias": round(sum(e) / len(e), 4),
            "worst": [{"target": t, "error": round(x, 4)} for t, x in sorted(rows, key=lambda r: -abs(r[1]))[:5]]}


def period_of(t: dt.datetime, occupied: Mapping[str, Any] | None) -> str | None:
    """transition: the half hour after occupancy begins or ends, on the building's own clock."""
    if not occupied:
        return None
    here = t.astimezone(telemetry.clock.zone(occupied["tz"]))
    minute = here.hour * 60 + here.minute
    start, end = (int(occupied[k][:2]) * 60 + int(occupied[k][3:5]) for k in ("from", "to"))
    if here.weekday() not in occupied.get("days", range(7)):
        return "unoccupied"
    if any(edge < minute <= edge + 30 for edge in (start, end)):
        return "transition"
    return "occupied" if start < minute <= end else "unoccupied"


def measured(records: Iterable[Mapping[str, Any]], known: Known, name: str) -> list[float | None]:
    out = []
    for r in records:
        row = telemetry.truth(known, name, dt.datetime.fromisoformat(r["target"]))
        out.append(row["value"] if row else None)
    return out


def score(records: Iterable[Mapping[str, Any]], known: Known, targets: Iterable[str], units: Mapping[str, str | None], occupied: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Errors against the measurement of the target minute, and against saying that nothing changes. All three use the same minutes."""
    records = [r for r in records if r["status"] != "lead-in"]
    out = {}
    for name in targets:
        truth = measured(records, known, name)
        rows, lost = [], {"withheld": 0, "no measurement": 0, "no earlier measurement": 0, "no prediction": 0}
        for r, y in zip(records, truth):
            p = r["predictions"].get(name) or {}
            reason = "withheld" if r["status"] == "withheld" else "no prediction" if p.get("value") is None else "no measurement" if y is None else "no earlier measurement" if p.get("last") is None else None
            if reason:
                lost[reason] += 1
            else:
                rows.append((r["target"], p["value"] - y, p["simulated"] - y, p["last"] - y))
        parts = {"all": rows}
        for row in rows:
            if part := period_of(dt.datetime.fromisoformat(row[0]), occupied):
                parts.setdefault(part, []).append(row)
        out[name] = {"unit": units.get(name), "intervals": len(records), "scored": len(rows), "coverage": round(len(rows) / len(records), 4) if records else None, "not_scored": {k: v for k, v in lost.items() if v},
                     "periods": {part: {"prediction": _errors([(r[0], r[1]) for r in rs]), "simulation_alone": _errors([(r[0], r[2]) for r in rs]), "nothing_changes": _errors([(r[0], r[3]) for r in rs])} for part, rs in parts.items()}}
        whole = out[name]["periods"]["all"]
        if whole["prediction"]:
            out[name]["better_than_nothing_changes"] = whole["prediction"]["rmse"] < whole["nothing_changes"]["rmse"]
    return out


# --- storage -------------------------------------------------------------------------------------
class Store:
    """Traces, forecasts and their steps, in the database of the runs. Steps are only added."""

    def __init__(self, repo: Any):
        self.repo = repo
        with repo.lock:
            for sql in ("CREATE TABLE IF NOT EXISTS traces (trace_id TEXT PRIMARY KEY, created_at TEXT, doc TEXT, body BLOB)",
                        "CREATE TABLE IF NOT EXISTS forecasts (forecast_id TEXT PRIMARY KEY, created_at TEXT, state TEXT, doc TEXT)",
                        "CREATE TABLE IF NOT EXISTS forecast_files (sha256 TEXT PRIMARY KEY, data BLOB)",
                        "CREATE TABLE IF NOT EXISTS forecast_steps (forecast_id TEXT, k INTEGER, target TEXT, chain TEXT, doc BLOB, stored_at TEXT, step_ms REAL, PRIMARY KEY (forecast_id, k))"):
                repo.db.execute(sql)
            for (key, doc) in repo._all("SELECT forecast_id, doc FROM forecasts WHERE state IN ('queued', 'running')"):
                self._write(key, {**json.loads(doc), "state": "interrupted", "error": "the server stopped; POST /api/forecasts/{forecast_id}/resume continues it"})

    def _write(self, key: str, doc: Mapping[str, Any]) -> None:
        self.repo._all("UPDATE forecasts SET state = ?, doc = ? WHERE forecast_id = ?", (doc["state"], json.dumps(doc), key))

    def add_trace(self, text: str, doc: Mapping[str, Any]) -> dict[str, Any]:
        """The same bytes are one trace, so sending it twice is harmless."""
        sha = hashlib.sha256(text.encode()).hexdigest()
        for t in self.traces():
            if t["file_sha256"] == sha:
                return {**t, "already_stored": True}
        row = {"trace_id": str(uuid.uuid4()), "created_at": iso(dt.datetime.now(UTC)), "file_sha256": sha, **doc}
        self.repo._all("INSERT INTO traces VALUES (?, ?, ?, ?)", (row["trace_id"], row["created_at"], json.dumps(row), zlib.compress(text.encode())))
        return row

    def traces(self) -> list[dict[str, Any]]:
        return [json.loads(d) for (d,) in self.repo._all("SELECT doc FROM traces ORDER BY created_at")]

    def trace(self, key: str) -> tuple[dict[str, Any], str]:
        rows = self.repo._all("SELECT doc, body FROM traces WHERE trace_id = ?", (key,))
        if not rows:
            raise KeyError("no such trace")
        return json.loads(rows[0][0]), zlib.decompress(rows[0][1]).decode()

    def add(self, doc: Mapping[str, Any], files: Mapping[str, bytes]) -> dict[str, Any]:
        row = {"forecast_id": str(uuid.uuid4()), "created_at": iso(dt.datetime.now(UTC)), "state": "queued", "error": None, "result": None, **doc, "files": {n: hashlib.sha256(b).hexdigest() for n, b in files.items()}}
        with self.repo._transaction():
            for data in files.values():
                self.repo.db.execute("INSERT OR IGNORE INTO forecast_files VALUES (?, ?)", (hashlib.sha256(data).hexdigest(), zlib.compress(data)))
            self.repo.db.execute("INSERT INTO forecasts VALUES (?, ?, ?, ?)", (row["forecast_id"], row["created_at"], row["state"], json.dumps(row)))
        return row

    def file(self, sha: str) -> bytes:
        data = zlib.decompress(self.repo._all("SELECT data FROM forecast_files WHERE sha256 = ?", (sha,))[0][0])
        if hashlib.sha256(data).hexdigest() != sha:
            raise RuntimeError("a stored input of this forecast is damaged")
        return data

    def get(self, key: str) -> dict[str, Any]:
        rows = self.repo._all("SELECT doc FROM forecasts WHERE forecast_id = ?", (key,))
        if not rows:
            raise KeyError("no such forecast")
        return json.loads(rows[0][0])

    def all(self) -> list[dict[str, Any]]:
        return [json.loads(d) for (d,) in self.repo._all("SELECT doc FROM forecasts ORDER BY created_at")]

    def update(self, key: str, **changes: Any) -> dict[str, Any]:
        with self.repo.lock:
            doc = {**self.get(key), **changes}
            self._write(key, doc)
        return doc

    def room(self) -> None:
        """Nothing is deleted to make room, because stored predictions are evidence."""
        used = sum(self.repo._all(f"SELECT COALESCE(SUM(LENGTH({c})), 0) FROM {t}")[0][0] for t, c in (("traces", "body"), ("traces", "doc"), ("forecasts", "doc"), ("forecast_files", "data"), ("forecast_steps", "doc")))
        if used > MAX_STORED_MB * 1_000_000:
            raise Overfull(f"traces and forecasts already use {used // 1_000_000} MB of {MAX_STORED_MB} MB")

    def keep(self, key: str, k: int, record: Mapping[str, Any], chain: str, step_ms: float) -> None:
        """Add one step. The same step again changes nothing; another content for a stored step is refused."""
        with self.repo._transaction():
            old = self.repo.db.execute("SELECT chain FROM forecast_steps WHERE forecast_id = ? AND k = ?", (key, k)).fetchone()
            if old:
                if old[0] != chain:
                    raise RuntimeError(f"step {k} is already stored with another content")
                return
            self.repo.db.execute("INSERT INTO forecast_steps VALUES (?, ?, ?, ?, ?, ?, ?)", (key, k, record["target"], chain, zlib.compress(json.dumps(record).encode()), iso(dt.datetime.now(UTC)), step_ms))

    def steps(self, key: str, first: int = 0, limit: int = 1_000_000) -> list[dict[str, Any]]:
        return [{**json.loads(zlib.decompress(d)), "chain": c} for d, c in self.repo._all("SELECT doc, chain FROM forecast_steps WHERE forecast_id = ? AND k >= ? ORDER BY k LIMIT ?", (key, first, limit))]

    def count(self, key: str) -> int:
        return self.repo._all("SELECT COUNT(*) FROM forecast_steps WHERE forecast_id = ?", (key,))[0][0]
