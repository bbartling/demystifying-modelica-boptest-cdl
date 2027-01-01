"""Looks ahead of the live predictions: made now or every so many minutes, kept as they were, and compared with the readings that came later.

They have a database of their own (ahead.db beside live.db). It holds the newest KEEP looks, so it can not grow without end. One look runs at a time,
in a thread of its own with an EnergyPlus of its own; the minute-by-minute prediction does not wait for it. Nothing here can command anything.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import sqlite3
import threading
import time
from typing import Any, Mapping

from . import forecast, horizon, inbox, live, telemetry
from .forecast import STEP, UTC, iso

KEEP = 2000
LEAST = 20  # looks per horizon before a score is given
GIVE_UP = dt.timedelta(hours=6)  # a reading that is still not there then is not waited for


TEMPERATURE = {"degC", "degF", "K"}


def to_celsius(value: float, unit: str) -> float:
    return (value - 32) * 5 / 9 if unit == "degF" else value - 273.15 if unit == "K" else value


def from_celsius(value: float, unit: str) -> float:
    return value * 9 / 5 + 32 if unit == "degF" else value + 273.15 if unit == "K" else value


class Busy(Exception):
    pass


class LookAhead:
    def __init__(self, service: live.Live):
        self.live, self.gate = service, threading.Lock()
        self.thread: threading.Thread | None = None
        self.stop = threading.Event()
        self.state, self.why, self.every, self.asked, self.took_s = "idle", None, 0, {}, None
        self._timer: threading.Thread | None = None

    # --- what is kept ---------------------------------------------------------------------------
    def _db(self) -> sqlite3.Connection:
        if self.live.folder is None or not self.live.settings:
            raise live.Off
        self.live.folder.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.live.folder / "ahead.db", timeout=20)
        db.execute("CREATE TABLE IF NOT EXISTS looks (id INTEGER PRIMARY KEY, setup TEXT NOT NULL, issue TEXT NOT NULL, doc TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS points (look INTEGER NOT NULL, point TEXT NOT NULL, minutes INTEGER NOT NULL, target TEXT NOT NULL, value REAL, last REAL, simulated REAL, measured REAL, judged INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (look, point, minutes))")
        db.execute("CREATE TABLE IF NOT EXISTS look_units (look INTEGER PRIMARY KEY, units TEXT NOT NULL)")
        db.execute("INSERT OR IGNORE INTO look_units SELECT id, COALESCE(json_extract(doc, '$.units'), '{}') FROM looks WHERE id NOT IN (SELECT look FROM look_units)")
        db.commit()
        return db

    def _keep(self, setup: str, got: Mapping[str, Any]) -> None:
        db = self._db()
        try:
            with db:
                look = db.execute("INSERT INTO looks (setup, issue, doc) VALUES (?, ?, ?)", (setup, got["issue_at"], json.dumps(got))).lastrowid
                db.execute("INSERT INTO look_units VALUES (?, ?)", (look, json.dumps(got.get("units", {}))))
                db.executemany("INSERT INTO points (look, point, minutes, target, value, last, simulated) VALUES (?, ?, ?, ?, ?, ?, ?)",
                               [(look, name, a["minutes"], a["at"], a["value"], t["last"], a["simulated"]) for name, t in got["targets"].items() for a in t["ahead"]])
                db.execute("DELETE FROM points WHERE look <= ?", (look - KEEP,))
                db.execute("DELETE FROM looks WHERE id <= ?", (look - KEEP,))
                db.execute("DELETE FROM look_units WHERE look <= ?", (look - KEEP,))
        finally:
            db.close()

    # --- making one -----------------------------------------------------------------------------
    def start(self, minutes: int = 240, weather: str = "yesterday", commands: Any = "held", every: int = 0) -> None:
        """ValueError when it can not be; Busy while one runs."""
        s = self.live.settings
        if not s or not s["on"] or self.live.box is None:
            raise live.Off
        with self.gate:
            if self.thread and self.thread.is_alive():
                raise Busy("a look ahead is being made")
            self._plan(minutes, weather, commands)  # what can not be is said now
            self.asked, self.every = {"minutes": minutes, "weather": weather, "commands": commands}, every
            self._begin()
            if every and not (self._timer and self._timer.is_alive()):
                self._timer = threading.Thread(target=self._again, name="ahead-timer", daemon=True)
                self._timer.start()

    def _begin(self) -> None:
        self.stop = threading.Event()
        self.state, self.why = "running", None
        self.thread = threading.Thread(target=self._make, args=(dict(self.asked), self.stop), name="ahead", daemon=True)
        self.thread.start()

    def _plan(self, minutes: int, weather: str, commands: Any) -> tuple[str, horizon.Ahead]:
        s, setup = self.live.settings, self.live.setup
        text, epw = self.live._input("model", s["model"]).decode("utf-8"), self.live._input("weather", s["model"])
        issue = self.live.base.now().astimezone(UTC).replace(second=0, microsecond=0)
        lead = self.live._lead(s["options"]["lead_in_minutes"], len(s["header"]["points"]), s["model"])
        rows = self.live._carried(issue - max(lead + 5, 1450 + minutes) * STEP)
        outdoor = {p["point"] for p in s["header"]["points"] if p.get("twin") == "weather.dry_bulb_c"}
        seen = [r for r in rows if r["point"] in outdoor and isinstance(r.get("value"), (int, float)) and (r.get("quality") or "good") == "good"]
        if not seen:
            raise ValueError("no outdoor temperature has arrived yet")
        if (issue - telemetry.clock.parse_utc(seen[-1]["event"])).total_seconds() > telemetry.max_age(seen[-1], s["options"]["weather_max_age_s"]):
            raise ValueError("the newest outdoor temperature is too old to look ahead from")
        begun = max(telemetry.clock.parse_utc(seen[0]["event"]), telemetry.clock.parse_utc(seen[0]["receipt"]))
        lead = min(lead, int((issue - begun) / STEP))
        if lead < 60:
            raise ValueError(f"there is less than an hour of readings to begin from ({max(0, lead)} minutes)")
        return setup, horizon.Ahead(self.live.adapter, text, epw, telemetry.MemorySource(s["header"], rows), issue, minutes, lead, weather, commands)

    def _make(self, asked: dict[str, Any], stop: threading.Event) -> None:
        begun = time.perf_counter()
        try:
            setup, run = self._plan(**asked)
            got = horizon.look_ahead(run, stop=stop)
            self.took_s = round(time.perf_counter() - begun, 1)
            self._keep(setup, {**got, "took_s": self.took_s, "warm": run.lead_in >= live.WARM_MINUTES})
            self.state = "idle"
        except forecast.Interrupted:
            self.state = "idle"
        except Exception as exc:  # said, not hidden; the minute-by-minute prediction goes on
            self.state, self.why = "failed", f"{type(exc).__name__}: {str(exc)[:300]}"

    def _again(self) -> None:
        last = time.monotonic()
        while self.every and self.live.settings and self.live.settings["on"]:
            time.sleep(1)
            if time.monotonic() - last >= self.every * 60:
                last = time.monotonic()
                with self.gate:
                    if self.every and not (self.thread and self.thread.is_alive()):
                        self._begin()

    def close(self) -> None:
        self.every = 0
        self.stop.set()
        if self.thread:
            self.thread.join(30)

    # --- comparing ------------------------------------------------------------------------------
    def judge(self) -> None:
        """Recheck provisional evidence only against the current matching setup."""
        with self.live.gate:
            setup, settings, box = self.live.setup, self.live.settings, self.live.box
            if not setup or not settings or box is None:
                return
            now = self.live.base.now()
            db = self._db()
            try:
                due = db.execute(
                    "SELECT p.look, p.point, p.minutes, p.target, p.measured, p.judged FROM points p "
                    "JOIN looks l ON l.id=p.look WHERE l.setup=? AND p.target<=? "
                    "AND (p.judged=0 OR p.target>=?)",
                    (setup, iso(now - live.SETTLE), iso(now - live.REVISE))).fetchall()
                if not due:
                    return
                units = {look: json.loads(doc) for look, doc in db.execute(
                    "SELECT u.look, u.units FROM look_units u JOIN looks l ON l.id=u.look WHERE l.setup=?", (setup,))}
                recent = [d for d in due if dt.datetime.fromisoformat(d[3]) >= now - live.REVISE]
                known_by_units = {}
                if recent:
                    since = dt.datetime.fromisoformat(min(d[3] for d in recent)) - 2 * STEP
                    rows = self.live._carried(since, box)
                    header = telemetry.Header(settings["header"])
                    source = telemetry.MemorySource(settings["header"], rows).poll(now)
                canonical_by_look = {look: {name: "degC" if u in TEMPERATURE else u for name, u in doc.items()}
                                     for look, doc in units.items()}
                keys_by_look = {look: tuple(sorted(doc.items())) for look, doc in canonical_by_look.items()}
                done = []
                for look, point, minutes, target, previous, was_judged in due:
                    at = dt.datetime.fromisoformat(target)
                    measured, judged = None, int(now - at > GIVE_UP)
                    if now - at <= live.REVISE and point in header.points:
                        issued = units.get(look, {})
                        unit = issued.get(point)
                        canonical = canonical_by_look[look]
                        key = keys_by_look[look]
                        if key not in known_by_units:
                            known = telemetry.Known(header, canonical)
                            known.accept(source)
                            known_by_units[key] = known
                        row = telemetry.truth(known_by_units[key], point, at)
                        if row is not None:
                            measured = round(from_celsius(row["value"], unit) if unit in TEMPERATURE else row["value"], 4)
                            judged = 1
                    if (measured, judged) != (previous, was_judged):
                        done.append((measured, judged, look, point, minutes))
                with db:
                    db.executemany("UPDATE points SET measured=?, judged=? WHERE look=? AND point=? AND minutes=?", done)
            finally:
                db.close()

    def score(self) -> list[dict[str, Any]]:
        """Report paired errors by point, compatible unit and horizon, counting distinct issue times."""
        self.judge()
        db, out = self._db(), []
        try:
            units = {look: json.loads(doc) for look, doc in db.execute(
                "SELECT u.look, u.units FROM look_units u JOIN looks l ON l.id=u.look WHERE l.setup=?", (self.live.setup,))}
            rows = db.execute(
                "SELECT l.id, l.issue, p.point, p.minutes, p.value, p.last, p.simulated, p.measured, p.judged, p.target "
                "FROM points p JOIN looks l ON l.id=p.look WHERE l.setup=? ORDER BY l.id",
                (self.live.setup,)).fetchall()
        finally:
            db.close()
        groups = {}
        now = self.live.base.now()
        for look, issue, point, h, value, last, simulated, measured, judged, target in rows:
            unit = units.get(look, {}).get(point)
            group_unit = "degC" if unit in TEMPERATURE else unit
            group = groups.setdefault((point, group_unit, h), {})
            # Repeated requests at the same issue time cannot increase coverage.
            if issue in group:
                continue
            vals = (value, last, simulated, measured)
            if unit in TEMPERATURE:
                vals = tuple(to_celsius(v, unit) if v is not None else None for v in vals)
            group[issue] = (*vals, judged, dt.datetime.fromisoformat(target) > now - live.REVISE)
        for (point, unit, h), issues in sorted(groups.items(), key=lambda x: (x[0][0], str(x[0][1]), x[0][2])):
            mine = list(issues.values())
            used = [r for r in mine if None not in r[:4] and r[4]]
            entry = {"point": point, "unit": unit, "minutes": h, "looks": len(mine),
                     "issue_times": len(mine), "waiting": sum(not r[4] for r in mine),
                     "without_reading": sum(bool(r[4]) and r[3] is None for r in mine),
                     "scored": len(used), "coverage": len(used) / len(mine),
                     "provisional": any(r[5] for r in mine)}
            if len(used) >= LEAST:
                errors = [math.sqrt(sum((r[i] - r[3]) ** 2 for r in used) / len(used)) for i in (0, 1, 2)]
                suffix = "k" if unit == "degC" else "unit"
                twin, last, alone = errors
                entry |= {f"rmse_{suffix}": round(twin, 4), f"persistence_rmse_{suffix}": round(last, 4),
                          f"energyplus_alone_rmse_{suffix}": round(alone, 4),
                          "verdict": "better than the last reading" if twin < 0.95 * last else
                          "worse than the last reading" if twin > 1.05 * last else "about as good as the last reading"}
            else:
                entry["verdict"] = f"too few to judge: {len(used)} of {LEAST} issue times"
            out.append(entry)
        return out

    def status(self) -> dict[str, Any]:
        out = {"state": self.state, "why": self.why, "repeat_minutes": self.every, "took_s": self.took_s, "newest": None, "score": [], "said": "Predictions under assumptions about weather and commands. They control nothing."}
        try:
            out["score"] = self.score()
            db = self._db()
        except live.Off:
            return out
        try:
            row = db.execute("SELECT doc FROM looks WHERE setup=? ORDER BY id DESC LIMIT 1", (self.live.setup,)).fetchone()
        finally:
            db.close()
        out["newest"] = json.loads(row[0]) if row else None
        return out
