"""Hours ahead: from the readings that had arrived at one moment, what each sensor will show in 1, 5, 15, 30, 60 minutes and later.

EnergyPlus can not be copied in the middle of a run. So a look ahead is a run of its own: it repeats the recorded weather and commands up to the
moment of issue, which gives the walls and floors their heat, and then goes on without any reading. What nobody knows then is assumed, and the
answer says how:

  weather   `yesterday`   the newest value, moved as it moved at the same hours the day before; the sun as it was the day before.
            `persistence` the newest values stay.
            A weather forecast that had arrived by the moment of issue comes first where the points have one.
  commands  `held`        what was in force stays in force.
            a plan        [{"at": time, "twin": name, "value": number or null}], for setpoints that change by schedule.
            a thermostat  {"point", "band", "setpoints": [{"at", "heat", "cool"}]}: on and off with a dead band, by the predicted temperature, as the
                          edge controller will do by the measured one. Only for the profile of the bundled house.

The result never controls anything. It is a prediction, and nothing in here can write a command.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Mapping, Sequence

from . import blend, forecast, profiles, telemetry
from .forecast import STEP, iso

HORIZONS = (1, 5, 15, 30, 60, 120, 240)
MOST_AHEAD = 1440
DAY = dt.timedelta(days=1)
SUN = ("direct_w_m2", "diffuse_w_m2")
NEAR_S = 900.0  # a value of the day before counts for a minute when it is at most this old then
WEATHER = ("yesterday", "persistence")


class _Until:
    """A source that ends at the moment of issue."""

    def __init__(self, source: Any, issue: dt.datetime):
        self._source, self._issue = source, issue
        self.header, self.per_point, self.refused = source.header, source.per_point, source.refused

    def poll(self, until: dt.datetime) -> list[dict[str, Any]]:
        return self._source.poll(min(until, self._issue))


class Thermostat:
    def __init__(self, doc: Mapping[str, Any]):
        self.point, self.band = str(doc["point"]), float(doc.get("band", 0.5))
        self.steps = sorted((telemetry.clock.parse_utc(s["at"]), float(s["heat"]), float(s["cool"])) for s in doc["setpoints"])
        if not self.steps or not 0 < self.band <= 5 or any(not h < c for _, h, c in self.steps):
            raise ValueError("a thermostat needs a band above 0 and up to 5 K, and setpoints with heat below cool")

    def __call__(self, t: dt.datetime, value: float, before: Mapping[str, float | None]) -> dict[str, float]:
        _, heat, cool = [s for s in self.steps if s[0] <= t][-1] if self.steps[0][0] <= t else self.steps[0]
        on, up = bool(before.get("unit_enable")), (before.get("heating_setpoint_c") or 0) > value
        heating = value < heat - self.band or (on and up and value < heat + self.band)
        cooling = value > cool + self.band or (on and not up and value > cool - self.band)
        return {"heating_setpoint_c": 30.0 if heating else 10.0, "cooling_setpoint_c": 14.0 if cooling else 40.0, "unit_enable": float(heating or cooling)}


class Ahead(forecast.Forecaster):
    def __init__(self, adapter: Any, text: str, epw: bytes, source: Any, issue: dt.datetime, minutes: int = 240, lead_in: int = 2880,
                 weather: str = "yesterday", commands: Any = "held", targets: Sequence[str] | None = None):
        if weather not in WEATHER:
            raise ValueError(f"weather must be one of {', '.join(WEATHER)}")
        if not 1 <= minutes <= MOST_AHEAD:
            raise ValueError(f"minutes must be 1 to {MOST_AHEAD}")
        self.issue, self.minutes, self.assume = issue, minutes, weather
        self.thermostat = Thermostat(commands) if isinstance(commands, Mapping) else None
        self.planned = sorted(((telemetry.clock.parse_utc(c["at"]), c["twin"], c["value"]) for c in commands), key=lambda c: c[0]) if isinstance(commands, (list, tuple)) else []
        if isinstance(commands, str) and commands != "held":
            raise ValueError("commands must be held, a plan or a thermostat")
        super().__init__(adapter, text, epw, _Until(source, issue), {"first_issue_at": iso(issue), "lead_in_minutes": lead_in, "intervals": minutes, "targets": list(targets) if targets else None,
                                                                     "weather": "forecast", "weather_max_age_s": 3600, "correction": blend.RULE})
        if self.thermostat and (self.table.profile != profiles.HOUSE or self.thermostat.point not in self.plan["targets"]):
            raise ValueError("a thermostat needs the heat pump of the bundled house and a predicted temperature")
        for _, twin, value in self.planned:
            if twin not in self.commands:
                raise ValueError(f"{twin} is no command of these points")
            if value is not None:
                self.table.check({twin: value})
        self._held: dict[str, Any] | None = None

    def _then(self, point: str, t: dt.datetime) -> float | None:
        row = self.known.newest(point, t, max_age_s=NEAR_S)
        return row["value"] if row else None

    def weather(self, t: dt.datetime) -> tuple[dict[str, dict[str, Any]], list[str]]:
        out, stale = super().weather(t)
        if t < self.issue:
            return out, stale
        for name, entry in out.items():
            point = self.plan["weather_points"]["observation"].get(name)
            if self.assume != "yesterday" or point is None or entry["rule"].startswith("forecast") or "event" not in entry:
                continue
            days = (t + STEP - self.issue) // DAY + 1  # the last whole day that is known for this minute
            then = self._then(point, t + STEP - days * DAY)
            if then is None:
                continue
            if name in SUN:
                value, rule = then, "as the day before"
            elif name == "dry_bulb_c" and (start := self._then(point, self.issue - days * DAY)) is not None:
                value, rule = entry["value"] + then - start, "newest value, moved as the day before"
            else:
                continue
            low, high = forecast.DRIVERS[name][2]
            out[name] = {**entry, "value": round(min(max(value, low), high), 4), "rule": rule}
        return out, stale

    def requests(self, t: dt.datetime, sample: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        if t < self.issue or self._held is None:
            self._held = super().requests(t, sample)
            if t < self.issue:
                return self._held
        out = {k: dict(v) for k, v in self._held.items()}
        for at, twin, value in self.planned:
            if self.issue <= at <= t:
                out[twin] = {"requested": value, "used": value, "rule": "planned"}
        if self.thermostat:
            now = len(self.simulated[self.thermostat.point]) - 1
            b = self.blends[self.thermostat.point]
            found = b.predict(self.simulated[self.thermostat.point], now)
            value = found[0] if found else b.measured.get(b.newest)
            if value is not None:
                for twin, v in self.thermostat(t, value, {k: e["used"] for k, e in out.items()}).items():
                    out[twin] = {"requested": v, "used": v, "rule": "thermostat, by the predicted temperature"}
        self._held = {**self._held, **out} if self.thermostat else self._held
        return out


def look_ahead(run: Ahead, horizons: Sequence[int] = HORIZONS, stop: Any = None) -> dict[str, Any]:
    """The predictions, each beside the last reading, and what was assumed."""
    records: list[dict[str, Any]] = []
    run.run(lambda k, r, c, ms: records.append(r) if k >= run.lead_in else None, stop)
    wanted, targets = [h for h in horizons if h <= run.minutes], {}
    for name in run.plan["targets"]:
        rows = [r["predictions"][name] for r in records]
        targets[name] = {"last": rows[0]["last"], "last_age_s": rows[0]["last_age_s"],
                         "ahead": [{"minutes": h, "at": records[h - 1]["target"], "value": rows[h - 1]["value"], "simulated": rows[h - 1]["simulated"], **({"weights": rows[h - 1]["learned"]["weights"], "pairs": rows[h - 1]["learned"]["pairs"]} if "learned" in rows[h - 1] else {})} for h in wanted],
                         "values": [r["value"] for r in rows]}
    rules = lambda key: {n: sorted({r[key][n]["rule"] for r in records if n in r[key]}) for n in records[0][key]}
    return {"issue_at": iso(run.issue), "minutes": run.minutes, "lead_in_minutes": run.lead_in, "rule": blend.RULE, "assumed": {"weather": rules("weather"), "commands": rules("commands")}, "targets": targets, "units": {n: run.bound[n]["twin_unit"] for n in targets},
            "said": "A prediction under these assumptions. It controls nothing."}
