"""One prediction a minute that never ends: readings come in over HTTP, EnergyPlus follows them, and each prediction is judged when the
measurement of its minute arrives.

    minute t      what had arrived by t is taken; weather, commands and the correction come from it
    within t+60   the value for t + 60 s is stored, with the time it was stored. It is never changed again
    later         a reading that was made in that minute arrives, and is stored beside it

One rule for every answer (comparison.why_not and tally): a reading belongs to the minute in which it was made and is compared with the
prediction for its end. The highest revision counts, also when it withdraws the reading. A prediction is provisional for five minutes after
its target and then scored, when it was warm. A later correction or withdrawal still counts when its reading is at most twelve hours old: it
adds a row and the scores follow it. Older ones are kept with the readings and change no score. The prediction itself never changes.

Predictions are only judged and added up together when model, weather file, points with their units, options and engine were the same: `setup`.

Differences are measured minus predicted: positive means that the building was warmer than predicted. Nothing here writes to a building.

EnergyPlus runs through one year and one forecast is bounded, so the service works in segments of at most a day. Each has an inbox file of
its own that begins with the readings of the last hours, from which EnergyPlus is warmed again. A restart of the server begins a new segment
in the same way. Minutes in between are not predicted and not made up for. live_storage.py keeps an eye on the
room; it deletes nothing by itself.
"""
from __future__ import annotations

import calendar
import datetime as dt
import hashlib
import json
import sqlite3
import threading
import time
import uuid
import zlib
from pathlib import Path
from typing import Any, Mapping

from . import blend, comparison, forecast, graph, idf, inbox, live_storage, model, telemetry
from .forecast import STEP, UTC, iso

WARM_MINUTES = 720  # simulated with recorded weather and commands before a prediction counts as warm
SEGMENT_MINUTES = 1440
START_S = 40  # EnergyPlus starts and repeats the lead-in within this time; a longer start costs one missed minute more
SETTLE = dt.timedelta(minutes=5)  # until then a comparison is provisional
REVISE = dt.timedelta(hours=12)  # a correction of an older reading changes no score
RULE = "minute-ending/v1"  # how readings and predictions are laid beside each other; part of the setup
ROOM_MINUTES = 5  # so often the disk is looked at
FRESH_S = 180.0  # newer than this counts as connected
SENDERS = dt.timedelta(minutes=15)  # as long as a reading can be shown as the newest one: who sent it is remembered
LEAD_IN = 2880  # two days give floors and walls the heat they have; after half a day the house was still 0.3 K off (examples/forecast/ACCURACY.md)
CARRIED_ROWS = 200_000  # readings that are written again for a new segment
DEFAULTS = {"lead_in_minutes": LEAD_IN, "weather_max_age_s": 900.0, "correction_minutes": 5.0, "correction": blend.RULE}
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


class OtherSession(Exception):
    """Somebody else's live prediction runs, or none. The request was for another one and changed nothing."""


class Waiting(Exception):
    """It can not begin yet, and says why."""


class NoRoom(Waiting):
    """The budget is used up or the disk is nearly full. It goes on by itself when there is room again."""


class InputLost(RuntimeError):
    """The stored model or weather is not the one that the setup names. Nothing is predicted with it, and it stays as it is."""

    def __init__(self, kind: str, how: str, name: str):
        super().__init__(f"the stored {kind} file {name} {'was changed' if how == 'changed' else 'is missing'}, so predictions would not belong to their setup. "
                         f"Put the original back, and it goes on by itself; or start again with the {kind} you want, which begins a new setup. The history stays")
        self.code = f"{kind}_{how}"


class Rolled(Exception):
    """A person asked for the end of this segment. The next one begins at once."""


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
        self.fresh: set[tuple[str, dt.datetime]] = set()  # readings that nobody judged yet, corrections among them

    def poll(self, until: dt.datetime) -> list[dict[str, Any]]:
        if until < self.first:
            self.view.refresh()
            got = self.view.poll(until)
        else:
            got = super().poll(until)
        self.fresh.update((r["point"], r["event"]) for r in got)
        return got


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


def create(db: sqlite3.Connection) -> None:
    """The tables. Rows are only added. A segment may go when its tombstone names the archive that holds it, see live_storage.py."""
    db.executescript("""
        CREATE TABLE IF NOT EXISTS segments (segment TEXT PRIMARY KEY, began_at TEXT NOT NULL, doc TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS steps (segment TEXT, k INTEGER, issue TEXT, target TEXT, status TEXT, warm INTEGER, doc BLOB, chain TEXT, stored_at TEXT, stored_after_s REAL, step_ms REAL, PRIMARY KEY (segment, k));
        CREATE TABLE IF NOT EXISTS truths (id INTEGER PRIMARY KEY, segment TEXT, k INTEGER, target TEXT, point TEXT, measured REAL, event TEXT, receipt TEXT, revision INTEGER, predicted REAL, simulated REAL, last_known REAL, compared_at TEXT);
        CREATE TABLE IF NOT EXISTS tombstones (segment TEXT PRIMARY KEY, doc TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS archives (archive_id TEXT PRIMARY KEY, doc TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS policies (version INTEGER PRIMARY KEY, doc TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS steps_target ON steps (target);
        CREATE INDEX IF NOT EXISTS truths_target ON truths (point, target);
        CREATE INDEX IF NOT EXISTS truths_when ON truths (target);
        CREATE INDEX IF NOT EXISTS truths_segment ON truths (segment, id);
        CREATE INDEX IF NOT EXISTS segments_began ON segments (began_at);
    """)
    for table in ("segments", "steps", "truths", "tombstones", "archives", "policies"):
        db.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_no_update BEFORE UPDATE ON {table} BEGIN SELECT RAISE(ABORT, 'this table is only added to'); END")
        gone = "WHEN NOT EXISTS (SELECT 1 FROM tombstones WHERE segment = OLD.segment) " if table in ("segments", "steps", "truths") else ""
        db.execute(f"CREATE TRIGGER IF NOT EXISTS {table}_stays BEFORE DELETE ON {table} {gone}BEGIN SELECT RAISE(ABORT, 'this table is only added to'); END")
        db.execute(f"DROP TRIGGER IF EXISTS {table}_no_delete")  # of an earlier version: it let nothing go


class Book:
    """Predictions, what was measured afterwards, and the segments. Rows are only added."""

    def __init__(self, path: Path):
        self.lock, self.path = threading.RLock(), path
        self.db = sqlite3.connect(path, timeout=30, isolation_level=None, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        create(self.db)

    def add(self, table: str, *values: Any) -> None:
        with self.lock:
            self.db.execute(f"INSERT INTO {table} VALUES ({','.join('?' * len(values))})", values)

    def rows(self, sql: str, *args: Any) -> list[tuple]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def segments(self, since: str) -> dict[str, dict[str, Any]]:
        """Those that can have a prediction after `since`. A segment is at most a day long and begins soon after it was written down."""
        first = iso(dt.datetime.fromisoformat(since) - SEGMENT_MINUTES * STEP - dt.timedelta(hours=1))
        return {s: {"began_at": at, **json.loads(doc)} for s, at, doc in self.rows("SELECT segment, began_at, doc FROM segments WHERE began_at >= ? ORDER BY began_at, rowid", first)}

    def newest_of(self, setup: str) -> dict[str, Any] | None:
        rows = self.rows("SELECT doc FROM segments WHERE json_extract(doc, '$.setup') = ? ORDER BY began_at DESC, rowid DESC LIMIT 1", setup)
        return json.loads(rows[0][0]) if rows else None

    def steps(self, since: str, setup: str | None, columns: str = "") -> tuple[list[tuple], int, dict[str, dict[str, Any]]]:
        """(segment, k, issue, target, status, warm, stored_at, ...) of one setup by target, how many more there were for the same targets, and
        how many minutes other setups have. Of two predictions for one minute the one that was stored first counts."""
        known, out, twice, others = self.segments(since), {}, 0, {}
        for row in self.rows(f"SELECT segment, k, issue, target, status, warm, stored_at{columns} FROM steps WHERE target >= ? AND status != 'lead-in' ORDER BY target, stored_at, rowid", since):
            other = known.get(row[0], {}).get("setup")
            if other != setup or setup is None:
                o = others.setdefault(other, {"setup": other, "minutes": 0, "first_target": row[3], "model": known.get(row[0], {}).get("model")})
                o["minutes"], o["last_target"] = o["minutes"] + 1, row[3]
            elif row[3] in out:
                twice += 1
            else:
                out[row[3]] = row
        return list(out.values()), twice, others

    def truths(self, since: str, point: str | None = None) -> dict[tuple[str, int, str], tuple]:
        """The last word about each prediction: (measured, event, receipt, revision, predicted, simulated, last_known, compared_at). measured is None after a withdrawal."""
        more, args = (" AND point = ?", (since, point)) if point else ("", (since,))
        return {(s, k, name): tuple(row) for s, k, name, *row in self.rows(f"SELECT segment, k, point, measured, event, receipt, revision, predicted, simulated, last_known, compared_at FROM truths WHERE target >= ?{more} ORDER BY +id", *args)}


def setup_of(target: Mapping[str, Any], header: Mapping[str, Any], options: Mapping[str, Any], engine: Any, building: str = "") -> str:
    """Predictions with the same setup may be added up. The points carry their units, limits and places in the model. Two buildings never share one, also with the same model."""
    doc = [RULE, forecast.FORMAT, target["sha256"], target["weather_sha256"], telemetry.Header(header).doc, dict(options), engine, *([building] if building else [])]
    return hashlib.sha256(json.dumps(doc, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _write(path: Path, data: bytes) -> None:
    part = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}")
    part.write_bytes(data)
    part.replace(path)


def _keep(path: Path, data: bytes, at: dt.datetime) -> None:
    """Store an input under its name. Another content that was there is evidence and is kept beside it."""
    if path.is_file() and path.read_bytes() != data:
        path.rename(path.with_name(f"replaced-{at.strftime('%Y%m%dT%H%M%S%f')}-{path.name}"))
    _write(path, data)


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
        self.senders: dict[str, dict[str, dt.datetime]] = {}  # point -> who sent a usable reading of it -> the newest event. '' gave no name
        self.room = live_storage.Room(self)
        self.failures, self.roll = 0, False
        self.reason: str | None = None  # a word for a failure that a person has to repair
        self.too_late = 0  # corrections of readings that are older than REVISE

    # --- settings ---------------------------------------------------------------------------------
    def shown(self) -> dict[str, str | None]:
        """The session and the setup of one and the same moment. None as the session when nothing runs."""
        s = self.settings
        return {"session": s.get("session") if s and s["on"] else None, "setup": setup_of(s["model"], s["header"], s["options"], self._engine(), s.get("building") or "") if s else None}

    @property
    def setup(self) -> str | None:
        return self.shown()["setup"]

    @property
    def minutes(self) -> int:
        """Of one step of EnergyPlus and from one prediction to the next."""
        return (self.settings or {}).get("options", {}).get("step_minutes", 1)

    def _engine(self) -> Any:
        return self.adapter.build() if hasattr(self.adapter, "build") else None

    def open(self) -> None:
        """Go on after a restart of the server, when it was switched on."""
        if self.folder and (self.folder / "live.json").is_file():
            self.settings = json.loads((self.folder / "live.json").read_text(encoding="utf-8"))
            self.box = max(self.folder.glob("inbox-*.db"), default=None, key=lambda p: p.name)
            self.book = Book(self.folder / "live.db")
            if self.box:
                with inbox.Inbox(self.box, readonly=True) as box:
                    units = self._units()
                    self._sent((doc["row"]["point"], dt.datetime.fromisoformat(doc["event"]), doc.get("sender", "")) for _, _, doc in box.entries("reading") if box.counts(doc, units))
            self.text = "Switched off" + (f" by {self.settings['by']}" if self.settings.get("by") else "")
            if self.settings["on"]:
                self._run()

    def start(self, text: str, epw: bytes, identity: Mapping[str, Any], header: Mapping[str, Any] | None, options: Mapping[str, Any], by: str = "", replaces: str | None = None, exclusive: bool = False) -> dict[str, Any]:
        """ValueError when this model can not follow these points. What ran before then goes on. replaces: only this session, or only when none runs ('').
        Returns the status with the session of this start, whatever somebody else starts a moment later. exclusive: only readings that name the session of this start are taken, so made and measured ones can not mix."""
        if self.folder is None:
            raise ValueError("live predictions are kept on disk; set TWIN_DB or TWIN_LIVE_DIR")
        header = dict(header or HEADER)
        options = {**DEFAULTS, **{k: v for k, v in options.items() if v is not None}}
        building = str(header.pop("building", None) or "")[:120]  # whose readings these are
        named = header.pop("step_minutes", None)  # an option: with another step the points and the stored readings stay the same
        step = forecast.longest_step(text, options.pop("step_minutes", None) or named or 1)
        if step not in forecast.STEPS:
            raise ValueError(f"step_minutes must be one of {', '.join(map(str, forecast.STEPS))}")
        options |= {"step_minutes": step} if step > 1 else {}  # one minute is not named: setups from before this choice existed stay the same
        # Everything that would stop a segment is found now.
        source = telemetry.MemorySource(header, [])
        try:
            first, lead, count = self._span(self._full(self.base.now(), step), 2 * step, model.location(epw)[2], step)
        except Waiting:  # it can still be switched on today
            first, lead, count = dt.datetime(2026, 1, 5, 12, tzinfo=UTC), 2 * step, 2 * step
        bound = forecast.plan(self.adapter, text, epw, source, {**options, "first_issue_at": iso(first), "lead_in_minutes": lead, "intervals": count})["bindings"]
        units = {b["point"]: b["twin_unit"] for b in bound if b["status"] == "ok"}
        with self.turn:
            self._same(replaces)
            self.stop()
            self.folder.mkdir(parents=True, exist_ok=True)
            with self.gate:
                old = (telemetry.Header(self.settings["header"]).doc, self.settings.get("building") or "") if self.settings else None
                before = self.setup
                sha, weather_sha = model.sha256(text), hashlib.sha256(epw).hexdigest()
                _keep(self.folder / f"model-{sha[:16]}.idf", text.encode(), self.base.now())
                _keep(self.folder / f"weather-{weather_sha[:16]}.epw", epw, self.base.now())
                self.settings = {"on": True, "session": uuid.uuid4().hex, "exclusive": exclusive, "building": building, "by": by, "at": iso(self.base.now()), "header": header, "units": units, "options": options, "model": {**identity, "sha256": sha, "weather_sha256": weather_sha}}
                if old is not None and old != (telemetry.Header(header).doc, building):
                    self.box, self.senders = None, {}  # other points or another building: nothing is carried over
                _write(self.folder / "live.json", json.dumps(self.settings, indent=1).encode())
                self.book = self.book or Book(self.folder / "live.db")
                if self.box is None:
                    self._new_box([])
                if before != self.setup:
                    self.last, self.segment = {}, None  # nothing of the setup before is shown as an answer of this one
            self._run()
            return self.status()  # still inside: the next start waits

    def _same(self, session: str | None) -> None:
        """None: whatever runs. '': nothing may run. Else exactly this one."""
        now = (self.settings.get("session") or "unnamed") if self.settings and self.settings["on"] else ""
        if session is not None and session != now:
            raise OtherSession("a live prediction runs that somebody else started" if now else "this live prediction does not run any more")

    def _other(self, building: str | None) -> None:
        """A link of a building takes only readings that name it, and a link without a name only readings without one."""
        mine = self.settings.get("building") or ""
        if (building or "") != mine:
            raise OtherSession(f"this live prediction is of {f'the building {mine}' if mine else 'a building without a name'}, and the readings are of {building or 'one that they do not name'}")

    def switch_off(self, by: str = "", session: str | None = None) -> dict[str, Any]:
        with self.turn:
            self._same(session)
            self.stop()
            if self.settings:
                self.settings = {**self.settings, "on": False, "by": by, "at": iso(self.base.now())}
                _write(self.folder / "live.json", json.dumps(self.settings, indent=1).encode())
                self.state, self.text = "off", "Switched off" + (f" by {by}" if by else "")
            return self.status()

    def _input(self, kind: str, target: Mapping[str, Any]) -> bytes:
        """The bytes that a setup names, and no others. The name holds only a part of the hash, so the whole one is compared."""
        sha, end = (target["sha256"], "idf") if kind == "model" else (target["weather_sha256"], "epw")
        path = self.folder / f"{kind}-{sha[:16]}.{end}"
        try:
            data = path.read_bytes()
        except FileNotFoundError as exc:
            raise InputLost(kind, "missing", path.name) from exc
        if hashlib.sha256(data).hexdigest() != sha:
            raise InputLost(kind, "changed", path.name)
        return data

    def close_segment(self) -> dict[str, Any]:
        """End the running segment after its next minute and begin another one, warmed again from the stored readings. The closed one can be
        exported when no reading can change it any more."""
        if not (self.segment and self.thread and self.thread.is_alive() and self.state in ("running", "warming")):
            raise Off
        closed, self.roll = self.segment, True
        return {"closing": closed, "can_be_exported_after": iso(self.base.now() + REVISE + dt.timedelta(hours=1) + 2 * STEP), "text": "The segment ends after its next minute. The next one repeats the stored hours first, so a few minutes have no prediction"}

    def _run(self) -> None:
        self.stop_flag = threading.Event()
        self.failures, self.reason = 0, None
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

    def _carried(self, since: dt.datetime, box: Path | None = None) -> list[dict[str, Any]]:
        """The readings of the last hours with the arrival times they have. An arrival that was only seen here is written down as it was."""
        path = box or self.box
        if path is None or not path.is_file():
            return []
        with inbox.Inbox(path, readonly=True) as box:
            return [{**doc["row"], "receipt": doc["receipt"]} for doc in box.readings_since(since)]

    def _units(self) -> dict[str, str | None]:
        """Point -> unit of the model. A link that an older server began did not write them down."""
        return self.settings["units"] if "units" in self.settings else telemetry.units_of(self.settings["header"])

    def _sent(self, rows: Any) -> None:
        """Remember who sent the readings of the last minutes: point, event and sender of each."""
        since = self.base.now() - SENDERS
        for point, event, who in rows:
            if event > since:
                got = self.senders.setdefault(point, {})
                got[who] = max(event, got.get(who, event))
        self.senders = {p: kept for p, got in self.senders.items() if (kept := {w: e for w, e in got.items() if e > since})}

    def push(self, readings: list[Mapping[str, Any]], sent_at: str | None = None, session: str | None = None, sender: str | None = None, building: str | None = None) -> dict[str, Any]:
        """Take readings in. They are on disk when this returns. The same reading twice counts once. usable says how many of them count, also those
        that were here before: a reading that the model can not use never does, however often it comes. sender: a name that the sender gives itself.
        building: readings of another building than that of the link are refused. Two houses have the same names of points."""
        if not self.settings or not self.settings["on"]:
            raise Off
        self.room.take_readings(len(readings))
        now = self.base.now()
        with self.gate:  # start() changes the settings under the same lock
            self._same(session)
            if self.settings.get("exclusive") and session is None:
                raise OtherSession(f"this live prediction takes only its own readings ({self.settings['header'].get('title') or 'no title'})")
            self._other(building)
            known, now_session = {p["point"] for p in self.settings["header"]["points"]}, self.settings.get("session")
            rows = [dict(r) for r in readings if r.get("point") in known]
            ahead = (telemetry.clock.parse_utc(sent_at) - now).total_seconds() if sent_at else None
            with inbox.Inbox(self.box, clock=self.base) as box:
                got = box.ingest({"readings": rows, "cursor": None, "sender": sender}, self._units())
            self._sent((point, event, str(sender or "")[:80]) for point, event in got["usable"])
            unknown = sorted({str(r.get("point"))[:80] for r in readings} - known)[:10]
            self.pushed = {"at": now, "accepted": self.pushed["accepted"] + got["new"], "unknown": self.pushed["unknown"] + len(readings) - len(rows), "refused": self.pushed["refused"] + got["refused"] + got["marked"],
                           "clock_ahead_s": None if ahead is None else round(ahead, 1)}
        again = got["again"]
        return {"new": got["new"], "duplicates": got["duplicates"] - sum(again.values()), "refused": got["refused"] + again["refused"], "marked": got["marked"] + again["marked"], "usable": len(got["usable"]),
                "unknown": len(readings) - len(rows), "unknown_points": unknown, "taken_points": sorted({p for p, _ in got["usable"]}), "session": now_session}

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
            except NoRoom as exc:
                self.state, self.text = "paused", str(exc)
            except Waiting as exc:
                self.state, self.text = "waiting", str(exc)
            except Rolled:
                wait = 0.0
            except InputLost as exc:
                self.state, self.text, self.reason = "failed", str(exc), exc.code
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
    def _full(at: dt.datetime, step: int) -> dt.datetime:
        """The last full step. The steps of an hour are the same in every time zone that differs by full half hours."""
        return at.replace(minute=at.minute - at.minute % step, second=0, microsecond=0)

    @staticmethod
    def _span(first: dt.datetime, lead: int, offset: float, step: int = 1) -> tuple[dt.datetime, int, int]:
        """The first decision, the lead-in and the number of minutes, in full steps and cut so that the weather year has all of them."""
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
        lead, count = lead - lead % step, count - count % step
        if lead < 1 or count < 1:
            raise Waiting("around this midnight there is no minute to begin with; it begins in a few minutes")
        return first, lead, count

    def _lead(self, asked: int, points: int, target: Mapping[str, Any]) -> int:
        """As long as asked for, but no longer than EnergyPlus repeats in half of the start time, by the steps of this model that are stored.
        A slow model keeps the lead-in that makes it warm, whatever that costs."""
        found = self.book.rows("SELECT segment FROM segments WHERE json_extract(doc, '$.model.sha256') = ? ORDER BY rowid DESC LIMIT 1", target["sha256"])
        ms = sorted(r[0] for r in self.book.rows("SELECT step_ms FROM steps WHERE segment = ? ORDER BY k DESC LIMIT 200", found[0][0]) if r[0]) if found else []
        most = CARRIED_ROWS // max(1, points)
        if ms:
            most = min(most, int(self.start_s * 500 / ms[len(ms) // 2]) * self.minutes)
        return min(asked, max(WARM_MINUTES, most))

    def _need_room(self) -> None:
        if (s := self.room.state())["level"] == "paused":
            raise NoRoom(f"Predictions are paused: {'; '.join(s['why'])}. They go on when {s['resume_when']}. Nothing is deleted by itself")

    def _segment(self, clock: _Clock, stop: threading.Event) -> None:
        cfg = self.settings
        options, target = cfg["options"], cfg["model"]
        text, epw = self._input("model", target).decode("utf-8"), self._input("weather", target)  # these bytes go to EnergyPlus, not the files
        self.reason, self.roll = None, False
        self._need_room()
        now = clock.now().astimezone(UTC)
        begun = time.perf_counter()
        step = self.minutes
        first = (now + dt.timedelta(seconds=self.start_s)).replace(second=0, microsecond=0) + STEP
        if step > 1:  # the step that runs already counts while there is time to compute it, so that nobody waits for the next one
            begun_step = self._full(now, step)
            first = begun_step if now + dt.timedelta(seconds=2 * self.start_s) < begun_step + (step - 1) * STEP else begun_step + step * STEP
        with self.gate:
            wanted = self._lead(options["lead_in_minutes"], len(cfg["header"]["points"]), target)
            rows = self._carried(first - max((wanted + 5) * STEP, REVISE))
            outdoor = {p["point"] for p in cfg["header"]["points"] if p.get("twin") == "weather.dry_bulb_c"}
            seen = [r for r in rows if r["point"] in outdoor and isinstance(r.get("value"), (int, float)) and (r.get("quality") or "good") == "good"]
            if not any((now - telemetry.clock.parse_utc(r["event"])).total_seconds() <= telemetry.max_age(r, options["weather_max_age_s"]) for r in seen):
                raise Waiting("no fresh outdoor temperature has arrived")
            start = max(telemetry.clock.parse_utc(seen[0]["event"]), telemetry.clock.parse_utc(seen[0]["receipt"]))
            lead = min(wanted, int((first - start) / STEP))
            if lead < 1:
                raise Waiting("the first readings have arrived; it begins in a minute")
            if lead < step:
                raise Waiting(f"the first readings have arrived; it begins after one step of {step} minutes")
            first, lead, count = self._span(first, lead, model.location(epw)[2], step)
            path = self._new_box(rows)
        segment = str(uuid.uuid4())
        self.state, self.text, self.segment = "starting", f"EnergyPlus repeats the last {lead} minutes", segment
        with inbox.Inbox(path, clock=clock) as box:
            follower = _Follower(box, first, clock)
            run = inbox.LiveForecaster(self.adapter, text, epw, follower, {**options, "first_issue_at": iso(first), "lead_in_minutes": lead, "intervals": count})
            began = run.lead_in
            self.book.add("segments", segment, iso(now), json.dumps({"first_issue_at": iso(first), "lead_in_minutes": run.lead_in, "intervals": count, "inbox": path.name, "model": target, "options": options, "engine": self.adapter.build() if hasattr(self.adapter, "build") else None, "setup": setup_of(target, cfg["header"], options, self._engine(), cfg.get("building") or ""), "header": cfg["header"], "targets": run.plan["targets"], "bindings": [{k: b[k] for k in ("point", "twin", "twin_unit", "status", "why", "zones", "equipment")} for b in run.plan["bindings"]]}))

            def keep(k: int, record: dict[str, Any], chain: str, ms: float) -> None:
                wall = clock.now()
                issue = dt.datetime.fromisoformat(record["issue_at"])
                warm = k * step >= WARM_MINUTES
                self.book.add("steps", segment, k, record["issue_at"], record["target"], record["status"], int(warm), zlib.compress(json.dumps(record).encode()), chain, iso(wall), round((wall - issue).total_seconds(), 3), round(ms, 2))
                if k * step < began:
                    return
                self.last = {"issue_at": record["issue_at"], "target": record["target"], "stored_at": iso(wall), "status": record["status"], "why": record["why"], "warm": warm, "minutes_simulated": (k + 1) * step,
                             "predictions": {n: {key: p[key] for key in ("value", "simulated", "correction", "last", "last_age_s")} for n, p in record["predictions"].items()},
                             "weather": record["weather"], "commands": {n: {"used": c["used"], "rule": c["rule"]} for n, c in record["commands"].items()}}
                self._compare(run.known, follower, clock.now())
                self.state = "running" if warm else "warming"
                self.text = ("One prediction a minute" if step == 1 else f"One prediction every {step} minutes") if warm else f"Predicting, and still warming up: {(k + 1) * step} of {WARM_MINUTES} minutes are simulated"
                if not k % ROOM_MINUTES:
                    self._need_room()
                if self.roll:
                    raise Rolled
            run.run(keep, stop)
        self.last["start_s"] = round(time.perf_counter() - begun, 1)

    def _compare(self, known: telemetry.Known, follower: _Follower, wall: dt.datetime) -> None:
        """Lay what is known now beside each prediction whose minute got a reading, a correction or a withdrawal. Only rows are added."""
        minutes: dict[dt.datetime, set[str]] = {}
        for name, event in follower.fresh:
            if wall - event > REVISE:
                self.too_late += len(known.rows[name][event]) > 1
            elif known.header.points[name]["kind"] != "command":
                minutes.setdefault(telemetry.minute_of(event), set()).add(name)
        follower.fresh.clear()
        if not minutes:
            return
        setup = self.setup
        since = iso(min(minutes))
        steps, _, _ = self.book.steps(since, setup)
        said = self.book.truths(since)
        for segment, k, _, target, status, _, _ in steps:
            at = dt.datetime.fromisoformat(target)
            doc = None
            for name in sorted(minutes.get(at, ())):
                found = telemetry.truth(known, name, at)
                old = said.get((segment, k, name))
                if found is None and (old is None or old[0] is None):
                    continue  # nothing usable was there, and nobody relied on it
                measured = round(found["value"], 4) if found else None
                found = found or known.at(name, dt.datetime.fromisoformat(old[1]))  # the version that withdrew it
                if old and (old[0], old[1], old[3]) == (measured, iso(found["event"]), found["revision"]):
                    continue
                if doc is None:
                    doc = json.loads(zlib.decompress(self.book.rows("SELECT doc FROM steps WHERE segment = ? AND k = ?", segment, k)[0][0]))
                p = doc["predictions"].get(name)
                if p and p["value"] is not None:
                    self.book.add("truths", None, segment, k, target, name, measured, iso(found["event"]), iso(found["receipt"]), found["revision"], p["value"], p["simulated"], p["last"], iso(wall))

    # --- answers ----------------------------------------------------------------------------------
    def _verdict(self, step: tuple, truth: tuple | None, p: Mapping[str, Any] | None, now: dt.datetime) -> str:
        """p: the prediction, or None where the stored comparison has it."""
        _, _, _, target, status, warm, stored = step[:7]
        measured, event, _, _, predicted, simulated, last, _ = truth or (None,) * 8
        if p is not None:
            predicted, simulated, last = p["value"], p["simulated"], p["last"]
        elif truth is None:
            predicted = simulated = last = 0.0  # not asked for: without a reading the reason is found before
        return comparison.why_not(withheld=status == "withheld", warm=bool(warm), value=predicted, provisional=now - dt.datetime.fromisoformat(target) < SETTLE, measured=measured, withdrawn=truth is not None and measured is None,
                                  stored_first=event is None or stored <= event, simulated=simulated, last=last)

    def _which(self, setup: str | None) -> str | None:
        if setup is not None and setup != self.setup and self.book.newest_of(setup) is None:
            gone = self.book.rows("SELECT doc FROM tombstones WHERE json_extract(doc, '$.setup') = ? ORDER BY rowid DESC LIMIT 1", setup)
            raise KeyError(f"setup {setup} was archived in {json.loads(gone[0][0])['archive']['name']}" if gone else f"no setup {setup}")
        return setup or self.setup

    def trend(self, point: str, minutes: int = 180, setup: str | None = None) -> list[dict[str, Any]]:
        if self.book is None:
            return []
        now, setup = self.base.now(), self._which(setup)
        since = iso(now - minutes * STEP)
        truths = self.book.truths(since, point)
        out = []
        for step in self.book.steps(since, setup, ", doc, stored_after_s")[0]:
            s, k, issue, target, status, warm, stored, doc, after = step
            p = json.loads(zlib.decompress(doc))["predictions"].get(point)
            if p is None:
                continue
            truth = truths.get((s, k, point))
            measured, event, receipt, revision, _, _, _, compared = truth or (None,) * 8
            out.append({"segment": s, "setup": setup, "issue_at": issue, "target": target, "stored_at": stored, "stored_after_s": after, "status": status, "warm": bool(warm), "predicted": p["value"], "simulated": p["simulated"], "last_known": p["last"],
                        "measured": measured, "measured_at": event, "arrived_at": receipt, "compared_at": compared, "revision": revision, "error": round(measured - p["value"], 4) if measured is not None and p["value"] is not None else None,
                        "not_scored": self._verdict(step, truth, p, now)})
        return out

    def comparison(self, minutes: int, setup: str | None = None) -> dict[str, Any]:
        """Stored predictions of the last minutes in one setup, with the readings that count for them, for comparison.py. Only for judging."""
        s = self.settings
        if not s or self.book is None:
            raise Off
        now, setup = self.base.now(), self._which(setup)
        since = now - minutes * STEP
        steps, twice, others = self.book.steps(iso(since), setup, ", doc")
        truths = self.book.truths(iso(since))
        target, header, box = s["model"], s["header"], self.box
        if setup != self.setup:  # as it was then: its model, its points and its readings
            old = self.book.newest_of(setup)
            target, header, box = old["model"], old["header"], self.folder / old["inbox"]
        text = self._input("model", target).decode("utf-8")
        table = forecast.point_table(text, self.adapter.root)["points"]
        built = graph.build(idf.Model(text, idf.schema(self.adapter.root)))
        with self.gate:
            source = telemetry.MemorySource(header, self._carried(since - dt.timedelta(minutes=35), box))
        bound = telemetry.bind(source.header, table, built)
        known = telemetry.Known(source.header, {b["point"]: b["twin_unit"] for b in bound if b["status"] == "ok"})
        known.accept(source.poll(now.astimezone(UTC) + STEP))
        records = []
        for step in steps:
            r = json.loads(zlib.decompress(step[7]))
            records.append({**r, "warm": bool(step[5]), "segment": step[0], "setup": setup, "judged": {}})
            for name, p in r["predictions"].items():
                truth = truths.get((step[0], step[1], name))
                records[-1]["judged"][name] = {"measured": truth[0] if truth else None, "not_scored": self._verdict(step, truth, p, now)}
        return {"built": built, "bindings": bound, "records": records, "known": known, "origin": source.header.doc["origin"], "tz": source.header.tz,
                "more": {"session": s.get("session") if s["on"] else None, "setup": setup, "setup_is_current": setup == self.setup, "other_setups": list(others.values()), "overlapping": twice, "policy": self.policy(), "model": target}}

    def latest(self, max_age_s: int = 900) -> dict[str, Any]:
        """The newest usable reading of every point of the link, as it came in, and what EnergyPlus alone said last. A point that nobody sent has no value.
        source is "web" when a weather service gave it: such a value is shown for as long as EnergyPlus may use it.
        comparable: the two are of the same time, give or take three minutes or one step, and the prediction was not withheld. Only then their difference says something.
        simulated_age_s: how old the answers of EnergyPlus are, whenever they are asked for. Below 0 they are for a moment to come; null means that there is no answer now."""
        s = self.settings
        if not s:
            raise Off
        now = self.base.now().astimezone(UTC)
        target = dt.datetime.fromisoformat(self.last["target"]) if self.last.get("target") and self.last.get("status") == "issued" else None
        with self.gate:
            source = telemetry.MemorySource(s["header"], self._carried(now - dt.timedelta(seconds=max(max_age_s, telemetry.WEB_MAX_AGE_S))))
        si = telemetry.units_of(s["header"])
        known, said = telemetry.Known(source.header, si), self.last.get("predictions") or {}
        known.accept(source.poll(now + STEP))
        out = []
        for p in s["header"]["points"]:
            row = known.newest(p["point"], now + STEP)
            if row and (now - row["event"]).total_seconds() > telemetry.max_age(row, max_age_s):
                row = None
            out.append({"point": p["point"], "kind": p["kind"], "twin": p.get("twin"), "unit": si[p["point"]], "value": row["value"] if row else None, "event": iso(row["event"]) if row else None,
                        "age_s": round((now - row["event"]).total_seconds(), 1) if row else None, "source": row["source"] if row and row["source"] == telemetry.WEB else None, "simulated": (said.get(p["point"]) or {}).get("simulated"),
                        "comparable": bool(row and target and abs((row["event"] - target).total_seconds()) <= max(FRESH_S, 60 * self.minutes))})
        return {"session": s.get("session") if s["on"] else None, "building": s.get("building") or None, "simulated_for": iso(target) if target else None, "simulated_age_s": round((now - target).total_seconds(), 1) if target else None, "points": out}

    @staticmethod
    def policy() -> dict[str, Any]:
        return {**comparison.POLICY, "not_scored": comparison.NOT_SCORED, "old_reading_shown_minutes": int(comparison.stale() / STEP), "warm_after_minutes": WARM_MINUTES, "provisional_minutes": int(SETTLE / STEP), "corrections_count_for_hours": int(REVISE / dt.timedelta(hours=1)),
                "setup": "Only predictions with the same model, weather file, points, units, options and engine are added up"}

    def score(self, minutes: int = SEGMENT_MINUTES, setup: str | None = None) -> dict[str, Any]:
        """Per point, over the last day: how many predictions there are, how many could be judged, and how far off they were."""
        if self.book is None:
            return {}
        now, setup = self.base.now(), self._which(setup)
        since = iso(now - minutes * STEP)
        steps, twice, others = self.book.steps(since, setup, ", stored_after_s, step_ms")
        truths = self.book.truths(since)
        segments = self.book.segments(since)
        names = sorted({n for s in {step[0] for step in steps} for n in segments[s]["targets"]})
        first, last = (dt.datetime.fromisoformat(steps[i][3]) for i in (0, -1)) if steps else (None, None)
        possible = int((max(last, now - 2 * self.minutes * STEP) - first) / (self.minutes * STEP)) + 1 if steps else 0
        out = {}
        for name in names:
            rows = []
            for step in steps:
                truth = truths.get((step[0], step[1], name))
                measured, _, _, _, predicted, simulated, known, _ = truth or (None,) * 8
                rows.append({"not_scored": self._verdict(step, truth, None, now), "measured": measured, "predicted": predicted, "simulated": simulated, "last": known})
            got = comparison.tally(rows)
            ready = got["minutes"] - sum(got["not_scored"].get(k, 0) for k in ("withheld", "warming", "provisional"))
            scored = [r["measured"] - r["predicted"] for r in rows if not r["not_scored"]]
            out[name] = {"compared": got["scored"], "availability": round(got["scored"] / ready, 4) if ready else None, "bias": (got["corrected"] or {}).get("bias"), "rmse": (got["corrected"] or {}).get("rmse"), "rmse_of_simulation_alone": (got["simulated"] or {}).get("rmse"),
                         "rmse_of_no_change": (got["nothing_changes"] or {}).get("rmse"), "worst": round(max(scored, key=abs), 4) if scored else None, "minutes": got["minutes"], "not_scored": got["not_scored"]}
        late, ms = sorted(r[7] for r in steps), sorted(r[8] for r in steps)
        issued = [r for r in steps if r[4] == "issued"]
        return {"minutes": minutes, "setup": setup, "other_setups": list(others.values()), "overlapping": twice, "sign": "measured minus predicted", "policy": self.policy(), "points": out, "issued": len(issued), "issued_warm": sum(r[5] for r in issued), "withheld": len(steps) - len(issued),
                "not_predicted": max(0, possible - len(steps)), "possible": possible,
                "stored_after_s": {"p50": _quantile(late, 0.5), "p95": _quantile(late, 0.95), "max": late[-1] if late else None}, "engine_ms": {"p50": _quantile(ms, 0.5), "p95": _quantile(ms, 0.95), "max": ms[-1] if ms else None},
                "note": "Only warm predictions that are not provisional any more are scored. not_predicted are minutes between segments or while the server was off"}

    def status(self) -> dict[str, Any]:
        now = self.base.now()
        at = self.pushed["at"]
        age = round((now - at).total_seconds(), 1) if at else None
        truth = self.book.rows("SELECT target, compared_at, event, receipt FROM truths ORDER BY id DESC LIMIT 1") if self.book else []
        s = self.settings
        sent = {p: sorted(w for w, e in got.items() if e > now - SENDERS) for p, got in list(self.senders.items())} if s and s["on"] else {}
        return {"session": s.get("session") if s and s["on"] else None, "origin": s["header"].get("origin") if s else None, "state": self.state, "text": self.text, "reason": self.reason, "on": bool(s and s["on"]), "segment": self.segment,
                "clocks": {"server": iso(now), "last_reading_arrived": iso(at) if at else None, "last_reading_age_s": age, "sender_ahead_s": self.pushed["clock_ahead_s"], "decision": self.last.get("issue_at"), "predicted_for": self.last.get("target"), "stored_at": self.last.get("stored_at"),
                           "last_comparison_for": truth[0][0] if truth else None, "last_measurement": truth[0][2] if truth else None, "compared_at": truth[0][1] if truth else None},
                "connected": age is not None and age <= FRESH_S, "readings": {**{k: self.pushed[k] for k in ("accepted", "unknown", "refused")}, "corrected_too_late": self.too_late}, "last": {k: v for k, v in self.last.items() if k not in ("issue_at", "target", "stored_at")},
                "model": s["model"] if s else None, "options": s["options"] if s else None, "points": [{**{k: p.get(k) for k in ("point", "kind", "unit", "twin")}, "sent_by": sent.get(p["point"], [])} for p in s["header"]["points"]] if s else [], "by": s.get("by") if s else None,
                "stored_bytes": self.room.usage()["files_bytes"] if self.folder else 0, "storage": {k: v for k, v in self.room.state().items() if k in ("level", "why", "used_bytes", "free_bytes", "budget_bytes", "readings_taken", "resume_when")} | {"alerts": self.room.alerts()}}
