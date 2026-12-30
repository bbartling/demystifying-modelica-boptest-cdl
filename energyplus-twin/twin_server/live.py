"""One prediction a minute that never ends: readings come in over HTTP, EnergyPlus follows them, and each prediction is judged when the
measurement of its minute arrives.

    minute t      what had arrived by t is taken; weather, commands and the correction come from it
    within t+60   the value for t + 60 s is stored, with the time it was stored. It is never changed again
    later         a reading within 30 s of the target arrives, and the difference is stored beside it

Differences are measured minus predicted: positive means that the building was warmer than predicted. Nothing here writes to a building.

EnergyPlus runs through one year and one forecast is bounded, so the service works in segments of at most a day. Each has an inbox file of
its own that begins with the readings of the last hours, from which EnergyPlus is warmed again. A restart of the server begins a new segment
in the same way. Minutes in between are not predicted and not made up for. Files are never deleted here.
"""
from __future__ import annotations

import calendar
import datetime as dt
import hashlib
import json
import math
import shutil
import sqlite3
import threading
import time
import uuid
import zlib
from pathlib import Path
from typing import Any, Mapping

from . import forecast, graph, idf, inbox, model, telemetry
from .forecast import STEP, UTC, iso

WARM_MINUTES = 720  # simulated with recorded weather and commands before a prediction counts as warm
SEGMENT_MINUTES = 1440
START_S = 40  # EnergyPlus starts and repeats the lead-in within this time; a longer start costs one missed minute more
NEAR_S = 30.0  # a reading this near to the target is the truth for it
WAIT_TRUTH = dt.timedelta(minutes=5)
SPARE_BYTES = 200_000_000
FRESH_S = 180.0  # newer than this counts as connected
DEFAULTS = {"lead_in_minutes": WARM_MINUTES, "weather_max_age_s": 900.0, "correction_minutes": 5.0}
HEADER = {
    "format": telemetry.FORMAT, "origin": "recorded", "title": "Live readings", "tz": "UTC",
    "points": [
        {"point": "zone_temp", "kind": "observation", "unit": "degC", "twin": "zone_temp_c"},
        {"point": "outdoor_temp", "kind": "observation", "unit": "degC", "twin": "weather.dry_bulb_c"},
        *({"point": name, "kind": "command", "unit": unit, "twin": name, "expires_s": 300} for name, unit in (("heating_setpoint_c", "degC"), ("cooling_setpoint_c", "degC"), ("unit_enable", None))),
    ],
}


class Off(Exception):
    """The service is stopped, or its settings changed."""


class Waiting(Exception):
    """It can not begin yet, and says why."""


class _Pushed:
    """The readings were put into the inbox by the requests that brought them, so there is nothing left to ask for."""
    header: Mapping[str, Any] = {}

    def poll(self, after_cursor: Any, limit: int) -> dict[str, Any]:
        return {"readings": [], "cursor": after_cursor, "more": False}


class _Follower(inbox.Follower):
    """The lead-in is history: it is read without waiting, and no decision is recorded for it."""

    def __init__(self, box: inbox.Inbox, first: dt.datetime, clock: Any):
        super().__init__(_Pushed(), box, clock, lead_s=0.0)
        self.first = first

    def poll(self, until: dt.datetime) -> list[dict[str, Any]]:
        if until < self.first:
            self.view.refresh()
            return self.view.poll(until)
        return super().poll(until)


class _Clock:
    """The clock of the service. Waiting ends early when the service is stopped."""

    def __init__(self, base: Any, stop: threading.Event):
        self.base, self.stop = base, stop

    def now(self) -> dt.datetime:
        return self.base.now()

    def sleep(self, seconds: float) -> None:
        if hasattr(self.base, "wait"):  # a clock of a test
            self.base.wait(seconds, self.stop)
        else:
            self.stop.wait(seconds)
        if self.stop.is_set():
            raise Off


class Book:
    """Predictions, what was measured afterwards, and the segments. Rows are only added."""

    def __init__(self, path: Path):
        self.lock, self.path = threading.RLock(), path
        self.db = sqlite3.connect(path, timeout=30, isolation_level=None, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS segments (segment TEXT PRIMARY KEY, began_at TEXT NOT NULL, doc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS steps (segment TEXT, k INTEGER, issue TEXT, target TEXT, status TEXT, warm INTEGER, doc BLOB, chain TEXT, stored_at TEXT, stored_after_s REAL, step_ms REAL, PRIMARY KEY (segment, k));
            CREATE TABLE IF NOT EXISTS truths (id INTEGER PRIMARY KEY, segment TEXT, k INTEGER, target TEXT, point TEXT, measured REAL, event TEXT, receipt TEXT, revision INTEGER, predicted REAL, simulated REAL, last_known REAL, compared_at TEXT);
            CREATE INDEX IF NOT EXISTS steps_target ON steps (target);
            CREATE INDEX IF NOT EXISTS truths_target ON truths (point, target);
        """)
        for table in ("segments", "steps", "truths"):
            for what in ("UPDATE", "DELETE"):
                self.db.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_{what.lower()} BEFORE {what} ON {table} BEGIN SELECT RAISE(ABORT, 'this table is only added to'); END")

    def add(self, table: str, *values: Any) -> None:
        with self.lock:
            self.db.execute(f"INSERT INTO {table} VALUES ({','.join('?' * len(values))})", values)

    def rows(self, sql: str, *args: Any) -> list[tuple]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def close(self) -> None:
        with self.lock:
            self.db.close()


def _write(path: Path, data: bytes) -> None:
    part = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}")
    part.write_bytes(data)
    part.replace(path)


def _quantile(values: list[float], q: float) -> float | None:
    return round(values[min(len(values) - 1, int(q * len(values)))], 3) if values else None


class Live:
    """The service. `folder` is None when the server keeps nothing on disk: then it can not be switched on."""

    def __init__(self, adapter: Any, folder: Path | None, clock: Any = None, start_s: float = START_S):
        self.adapter, self.folder, self.base, self.start_s = adapter, folder, clock or inbox.SystemClock(), start_s
        self.gate = threading.RLock()  # which inbox is the current one
        self.turn = threading.RLock()  # one change of the settings at a time
        self.stop_flag, self.thread = threading.Event(), None
        self.book: Book | None = None
        self.box: Path | None = None
        self.settings: dict[str, Any] | None = None
        self.state, self.text, self.segment = "off", "Live predictions were never switched on", None
        self.pushed: dict[str, Any] = {"at": None, "accepted": 0, "unknown": 0, "refused": 0, "clock_ahead_s": None}
        self.last: dict[str, Any] = {}
        self.failures = 0
        self.pending: list[dict[str, Any]] = []

    # --- settings ---------------------------------------------------------------------------------
    def open(self) -> None:
        """Go on after a restart of the server, when it was switched on."""
        if self.folder and (self.folder / "live.json").is_file():
            self.settings = json.loads((self.folder / "live.json").read_text(encoding="utf-8"))
            self.box = max(self.folder.glob("inbox-*.db"), default=None, key=lambda p: p.name)
            self.book = Book(self.folder / "live.db")
            self.text = "Switched off" + (f" by {self.settings['by']}" if self.settings.get("by") else "")
            if self.settings["on"]:
                self._run()

    def start(self, text: str, epw: bytes, identity: Mapping[str, Any], header: Mapping[str, Any] | None, options: Mapping[str, Any], by: str = "") -> None:
        """ValueError when this model can not follow these points. What ran before then goes on."""
        if self.folder is None:
            raise ValueError("live predictions are kept on disk; set TWIN_DB or TWIN_LIVE_DIR")
        header = dict(header or HEADER)
        options = {**DEFAULTS, **{k: v for k, v in options.items() if v is not None}}
        # Everything that would stop a segment is found now.
        source = telemetry.MemorySource(header, [])
        try:
            first, lead, count = self._span(self.base.now().replace(second=0, microsecond=0), 2, model.location(epw)[2])
        except Waiting:  # it can still be switched on today
            first, lead, count = dt.datetime(2026, 1, 5, 12, tzinfo=UTC), 2, 2
        forecast.plan(self.adapter, text, epw, source, {**options, "first_issue_at": iso(first), "lead_in_minutes": lead, "intervals": count})
        with self.turn:
            self.stop()
            self.folder.mkdir(parents=True, exist_ok=True)
            with self.gate:
                old = telemetry.Header(self.settings["header"]).doc if self.settings else None
                sha, weather_sha = model.sha256(text), hashlib.sha256(epw).hexdigest()
                _write(self.folder / f"model-{sha[:16]}.idf", text.encode())
                _write(self.folder / f"weather-{weather_sha[:16]}.epw", epw)
                self.settings = {"on": True, "by": by, "at": iso(self.base.now()), "header": header, "options": options, "model": {**identity, "sha256": sha, "weather_sha256": weather_sha}}
                if old is not None and old != telemetry.Header(header).doc:
                    self.box = None  # other points: nothing is carried over
                _write(self.folder / "live.json", json.dumps(self.settings, indent=1).encode())
                self.book = self.book or Book(self.folder / "live.db")
                if self.box is None:
                    self._new_box([])
            self._run()

    def switch_off(self, by: str = "") -> None:
        with self.turn:
            self.stop()
            if self.settings:
                self.settings = {**self.settings, "on": False, "by": by, "at": iso(self.base.now())}
                _write(self.folder / "live.json", json.dumps(self.settings, indent=1).encode())
                self.state, self.text = "off", "Switched off" + (f" by {by}" if by else "")

    def _run(self) -> None:
        self.stop_flag = threading.Event()
        self.failures = 0
        self.state, self.text = "starting", "Starting"
        self.thread = threading.Thread(target=self._work, args=(self.stop_flag,), name="live", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_flag.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(30)
        self.thread = None

    def close(self) -> None:
        self.stop()
        if self.book:
            self.book.close()
            self.book = None

    # --- readings ---------------------------------------------------------------------------------
    def _new_box(self, rows: list[dict[str, Any]]) -> Path:
        path = self.folder / f"inbox-{self.base.now().strftime('%Y%m%dT%H%M%S%f')}.db"
        with inbox.Inbox(path, self.settings["header"], clock=self.base) as box:
            for at in range(0, len(rows), inbox.MAX_POLL_ROWS):
                box.ingest({"readings": rows[at:at + inbox.MAX_POLL_ROWS]})
        self.box = path
        return path

    def _carried(self, since: dt.datetime) -> list[dict[str, Any]]:
        """The readings of the last hours with the arrival times they have. An arrival that was only seen here is written down as it was."""
        if self.box is None or not self.box.is_file():
            return []
        with inbox.Inbox(self.box, readonly=True) as box:
            return [{**doc["row"], "receipt": doc["receipt"]} for _, _, doc in box.entries("reading") if dt.datetime.fromisoformat(doc["event"]) >= since]

    def push(self, readings: list[Mapping[str, Any]], sent_at: str | None = None) -> dict[str, Any]:
        """Take readings in. They are on disk when this returns. The same reading twice counts once."""
        if not self.settings or not self.settings["on"]:
            raise Off
        now = self.base.now()
        with self.gate:
            known = {p["point"] for p in self.settings["header"]["points"]}
            rows = [dict(r) for r in readings if r.get("point") in known]
            ahead = (telemetry.clock.parse_utc(sent_at) - now).total_seconds() if sent_at else None
            with inbox.Inbox(self.box, clock=self.base) as box:
                got = box.ingest({"readings": rows, "cursor": None})
            unknown = sorted({str(r.get("point"))[:80] for r in readings} - known)[:10]
            self.pushed = {"at": now, "accepted": self.pushed["accepted"] + got["new"], "unknown": self.pushed["unknown"] + len(readings) - len(rows), "refused": self.pushed["refused"] + got["refused"] + got["marked"],
                           "clock_ahead_s": None if ahead is None else round(ahead, 1)}
        return {"new": got["new"], "duplicates": got["duplicates"], "refused": got["refused"], "marked": got["marked"], "unknown_points": unknown}

    # --- the loop ---------------------------------------------------------------------------------
    def _work(self, stop: threading.Event) -> None:
        clock = _Clock(self.base, stop)
        while not stop.is_set():
            wait = 5.0
            try:
                self._segment(clock, stop)
                self.failures = 0
                wait = 0.0
            except (Off, forecast.Interrupted):
                break
            except Waiting as exc:
                self.state, self.text = "waiting", str(exc)
            except Exception as exc:
                self.failures += 1
                wait = min(900.0, 15.0 * 2 ** min(self.failures, 6))
                self.state, self.text = "failed", f"{str(exc)[:400] or type(exc).__name__}. Next try in {wait:.0f} s"
            try:
                if wait:
                    clock.sleep(wait)
            except Off:
                break

    @staticmethod
    def _span(first: dt.datetime, lead: int, offset: float) -> tuple[dt.datetime, int, int]:
        """The first decision, the lead-in and the number of minutes, cut so that the weather year has all of them."""
        local = first.astimezone(dt.timezone(dt.timedelta(hours=offset)))
        if (local.month, local.day) == (2, 29):
            raise Waiting("29 February is not in the weather year of EnergyPlus; predictions go on on 1 March")
        year, leap = local.replace(month=1, day=1, hour=0, minute=0), calendar.isleap(local.year)
        march = year.replace(month=3)
        since, until = year, year.replace(year=local.year + 1)
        if leap:
            since, until = (march, until) if local >= march else (year, march - dt.timedelta(days=1))
        lead = min(lead, int((local - since) / STEP))
        count = min(SEGMENT_MINUTES, int((until - STEP - local) / STEP))  # the last target is before midnight
        if lead < 1 or count < 1:
            raise Waiting("around this midnight there is no minute to begin with; it begins in a few minutes")
        return first, lead, count

    def _segment(self, clock: _Clock, stop: threading.Event) -> None:
        cfg = self.settings
        options, target = cfg["options"], cfg["model"]
        text = (self.folder / f"model-{target['sha256'][:16]}.idf").read_text(encoding="utf-8")
        epw = (self.folder / f"weather-{target['weather_sha256'][:16]}.epw").read_bytes()
        if model.sha256(text) != target["sha256"]:
            raise RuntimeError("the stored model file was changed")
        if (free := shutil.disk_usage(self.folder).free) < SPARE_BYTES:
            raise RuntimeError(f"only {free // 1_000_000} MB are free on the disk; nothing is deleted by itself")
        now = clock.now().astimezone(UTC)
        begun = time.perf_counter()
        first = (now + dt.timedelta(seconds=self.start_s)).replace(second=0, microsecond=0) + STEP
        with self.gate:
            rows = self._carried(first - (options["lead_in_minutes"] + 5) * STEP)
            outdoor = {p["point"] for p in cfg["header"]["points"] if p.get("twin") == "weather.dry_bulb_c"}
            seen = [r for r in rows if r["point"] in outdoor and isinstance(r.get("value"), (int, float)) and (r.get("quality") or "good") == "good"]
            if not seen or (now - max(telemetry.clock.parse_utc(r["event"]) for r in seen)).total_seconds() > options["weather_max_age_s"]:
                raise Waiting("no fresh outdoor temperature has arrived")
            start = max(telemetry.clock.parse_utc(seen[0]["event"]), telemetry.clock.parse_utc(seen[0]["receipt"]))
            lead = min(options["lead_in_minutes"], int((first - start) / STEP))
            if lead < 1:
                raise Waiting("the first readings have arrived; it begins in a minute")
            first, lead, count = self._span(first, lead, model.location(epw)[2])
            path = self._new_box(rows)
        segment = str(uuid.uuid4())
        self.state, self.text, self.segment = "starting", f"EnergyPlus repeats the last {lead} minutes", segment
        with inbox.Inbox(path, clock=clock) as box:
            follower = _Follower(box, first, clock)
            run = inbox.LiveForecaster(self.adapter, text, epw, follower, {**options, "first_issue_at": iso(first), "lead_in_minutes": lead, "intervals": count})
            began = run.lead_in
            self.book.add("segments", segment, iso(now), json.dumps({"first_issue_at": iso(first), "lead_in_minutes": run.lead_in, "intervals": count, "inbox": path.name, "model": target, "options": options, "engine": self.adapter.build() if hasattr(self.adapter, "build") else None, "targets": run.plan["targets"], "bindings": [{k: b[k] for k in ("point", "twin", "twin_unit", "status", "why", "zones", "equipment")} for b in run.plan["bindings"]]}))

            def keep(k: int, record: dict[str, Any], chain: str, ms: float) -> None:
                wall = clock.now()
                issue = dt.datetime.fromisoformat(record["issue_at"])
                warm = k >= WARM_MINUTES
                self.book.add("steps", segment, k, record["issue_at"], record["target"], record["status"], int(warm), zlib.compress(json.dumps(record).encode()), chain, iso(wall), round((wall - issue).total_seconds(), 3), round(ms, 2))
                if k < began:
                    return
                self.last = {"issue_at": record["issue_at"], "target": record["target"], "stored_at": iso(wall), "status": record["status"], "why": record["why"], "warm": warm, "minutes_simulated": k + 1,
                             "predictions": {n: {key: p[key] for key in ("value", "simulated", "correction", "last", "last_age_s")} for n, p in record["predictions"].items()},
                             "weather": record["weather"], "commands": {n: {"used": c["used"], "rule": c["rule"]} for n, c in record["commands"].items()}}
                self._compare(run.known, issue, clock.now())
                self.pending.append({"segment": segment, "k": k, "target": dt.datetime.fromisoformat(record["target"]), "status": record["status"], "points": {n: p for n, p in record["predictions"].items() if p["value"] is not None}, "seen": {}})
                self.state = "running" if warm else "warming"
                self.text = "One prediction a minute" if warm else f"Predicting, and still warming up: {k + 1} of {WARM_MINUTES} minutes are simulated"
                if not k % 60 and shutil.disk_usage(self.folder).free < SPARE_BYTES:
                    raise RuntimeError("the disk is nearly full; nothing is deleted by itself")
            run.run(keep, stop)
        self.last["start_s"] = round(time.perf_counter() - begun, 1)

    def _compare(self, known: telemetry.Known, now: dt.datetime, wall: dt.datetime) -> None:
        """Judge what can be judged now. A corrected reading adds another row; the prediction stays."""
        for row in self.pending:
            for name, p in row["points"].items():
                near = [(abs((e - row["target"]).total_seconds()), e) for e in known.order.get(name, ()) if abs((e - row["target"]).total_seconds()) <= NEAR_S and known.at(name, e)["good"]]
                if not near:
                    continue
                found = known.at(name, min(near)[1])
                key = (found["event"], found["revision"], found["value"])
                if row["seen"].get(name) != key and found["event"] <= now:
                    row["seen"][name] = key
                    self.book.add("truths", None, row["segment"], row["k"], iso(row["target"]), name, round(found["value"], 4), iso(found["event"]), iso(found["receipt"]), found["revision"], p["value"], p["simulated"], p["last"], iso(wall))
        self.pending = [r for r in self.pending if now - r["target"] < WAIT_TRUTH]

    # --- answers ----------------------------------------------------------------------------------
    def trend(self, point: str, minutes: int = 180) -> list[dict[str, Any]]:
        since = iso(self.base.now() - minutes * STEP)
        truth = {(s, k): row for s, k, *row in self.book.rows("SELECT segment, k, measured, event, receipt, revision, compared_at FROM truths WHERE point = ? AND target >= ? ORDER BY id", point, since)} if self.book else {}
        out = []
        for s, k, issue, target, status, warm, doc, stored, after in self.book.rows("SELECT segment, k, issue, target, status, warm, doc, stored_at, stored_after_s FROM steps WHERE target >= ? AND status != 'lead-in' ORDER BY target, segment", since) if self.book else ():
            p = json.loads(zlib.decompress(doc))["predictions"].get(point)
            if p is None:
                continue
            measured, event, receipt, revision, compared = truth.get((s, k), (None,) * 5)
            out.append({"segment": s, "issue_at": issue, "target": target, "stored_at": stored, "stored_after_s": after, "status": status, "warm": bool(warm), "predicted": p["value"], "simulated": p["simulated"], "last_known": p["last"],
                        "measured": measured, "measured_at": event, "arrived_at": receipt, "compared_at": compared, "revision": revision, "error": round(measured - p["value"], 4) if measured is not None and p["value"] is not None else None})
        return out

    def comparison(self, minutes: int) -> dict[str, Any]:
        """Stored predictions of the last minutes, with every reading that is on disk now, for comparison.py. Only for judging."""
        s = self.settings
        if not s or self.book is None:
            raise Off
        since = self.base.now() - minutes * STEP
        rows = self.book.rows("SELECT k, doc FROM steps WHERE target >= ? AND status != 'lead-in' ORDER BY target, issue", iso(since))
        records = list({r["target"]: r for r in (json.loads(zlib.decompress(doc)) for _, doc in rows)}.values())  # after a restart the newer segment counts
        text = (self.folder / f"model-{s['model']['sha256'][:16]}.idf").read_text(encoding="utf-8")
        table = forecast.point_table(text, self.adapter.root)["points"]
        built = graph.build(idf.Model(text, idf.schema(self.adapter.root)))
        with self.gate:
            source = telemetry.MemorySource(s["header"], self._carried(since - dt.timedelta(minutes=35)))
        bound = telemetry.bind(source.header, table, built)
        known = telemetry.Known(source.header, {b["point"]: b["twin_unit"] for b in bound if b["status"] == "ok"})
        known.accept(source.poll(self.base.now().astimezone(UTC) + STEP))
        return {"built": built, "bindings": bound, "records": records, "known": known, "origin": source.header.doc["origin"], "tz": source.header.tz}

    def score(self, minutes: int = SEGMENT_MINUTES) -> dict[str, Any]:
        """Per point, over the last day: how many predictions there are, how many could be judged, and how far off they were."""
        if self.book is None:
            return {}
        now = self.base.now()
        since, settled = iso(now - minutes * STEP), iso(now - 2 * STEP)
        steps = self.book.rows("SELECT segment, k, status, warm, stored_after_s, step_ms FROM steps WHERE target >= ? AND target <= ? AND status != 'lead-in'", since, settled)
        issued = {(s, k): w for s, k, status, w, _, _ in steps if status == "issued"}
        first = self.book.rows("SELECT MIN(target) FROM steps WHERE target >= ? AND status != 'lead-in'", since)[0][0]
        possible = int((dt.datetime.fromisoformat(settled) - dt.datetime.fromisoformat(first)) / STEP) + 1 if first and first <= settled else 0
        points: dict[str, Any] = {}
        newest: dict[tuple, tuple] = {}
        for s, k, name, y, p, last in self.book.rows("SELECT segment, k, point, measured, predicted, last_known FROM truths WHERE target >= ? AND target <= ? ORDER BY id", since, settled):
            newest[s, k, name] = (y, p, last)
        for (s, k, name), (y, p, last) in newest.items():
            if issued.get((s, k)):  # issued and warm
                points.setdefault(name, []).append((y - p, y - last if last is not None else None))
        warm = sum(map(bool, issued.values()))
        out = {}
        for name, rows in points.items():
            e, naive = [r[0] for r in rows], [r[1] for r in rows if r[1] is not None]
            rms = lambda v: round(math.sqrt(sum(x * x for x in v) / len(v)), 4) if v else None
            out[name] = {"compared": len(e), "availability": round(len(e) / warm, 4) if warm else None, "bias": round(sum(e) / len(e), 4), "rmse": rms(e), "rmse_of_no_change": rms(naive), "worst": round(max(e, key=abs), 4)}
        late, ms = sorted(r[4] for r in steps), sorted(r[5] for r in steps)
        return {"minutes": minutes, "sign": "measured minus predicted", "points": out, "issued": len(issued), "issued_warm": warm, "withheld": sum(r[2] == "withheld" for r in steps), "not_predicted": max(0, possible - len(steps)), "possible": possible,
                "stored_after_s": {"p50": _quantile(late, 0.5), "p95": _quantile(late, 0.95), "max": late[-1] if late else None}, "engine_ms": {"p50": _quantile(ms, 0.5), "p95": _quantile(ms, 0.95), "max": ms[-1] if ms else None},
                "note": "Only warm predictions are scored. not_predicted are minutes between segments or while the server was off"}

    def status(self) -> dict[str, Any]:
        now = self.base.now()
        at = self.pushed["at"]
        age = round((now - at).total_seconds(), 1) if at else None
        truth = self.book.rows("SELECT target, compared_at, event, receipt FROM truths ORDER BY id DESC LIMIT 1") if self.book else []
        s = self.settings
        return {"state": self.state, "text": self.text, "on": bool(s and s["on"]), "segment": self.segment,
                "clocks": {"server": iso(now), "last_reading_arrived": iso(at) if at else None, "last_reading_age_s": age, "sender_ahead_s": self.pushed["clock_ahead_s"], "decision": self.last.get("issue_at"), "predicted_for": self.last.get("target"), "stored_at": self.last.get("stored_at"),
                           "last_comparison_for": truth[0][0] if truth else None, "last_measurement": truth[0][2] if truth else None, "compared_at": truth[0][1] if truth else None},
                "connected": age is not None and age <= FRESH_S, "readings": {k: self.pushed[k] for k in ("accepted", "unknown", "refused")}, "last": {k: v for k, v in self.last.items() if k not in ("issue_at", "target", "stored_at")},
                "model": s["model"] if s else None, "options": s["options"] if s else None, "points": [{k: p.get(k) for k in ("point", "kind", "unit", "twin")} for p in s["header"]["points"]] if s else [], "by": s.get("by") if s else None,
                "stored_bytes": sum(p.stat().st_size for p in self.folder.iterdir() if p.is_file()) if self.folder and self.folder.is_dir() else 0}
