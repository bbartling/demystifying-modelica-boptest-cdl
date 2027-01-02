"""Readings from a source that keeps delivering: a read-only interface, a durable buffer of its own, and a paced loop.

A source has a `header` (telemetry.FORMAT) and `poll(after_cursor, limit) -> {readings, cursor, more, source_time}`. It has no method
that writes. A reading is a row as in a trace: point, event, receipt, value, quality, revision; the unit is that of the header.

The Inbox keeps every accepted reading once, in the order it was taken in. Entries are only added: a correction is a new revision.
Each entry carries the hash of the one before it. A page of readings and the cursor after it are committed together, so a crash
neither loses nor doubles. `source()` gives the readings to forecast.Forecaster as a file with the same readings would.

receipt_kind says who says when a reading arrived: "source" the source did, "observed" this process saw it then (wall clock),
"assumed" nobody did, so the event time stands for it (for loading history).

A decision of the minute t is recorded in the Inbox. A reading taken in after it is shown to no decision of t or before, also in a later
replay and whatever receipt time the source claims for it.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import heapq
import json
import math
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Protocol

from . import forecast, recovery, telemetry

UTC, STEP = dt.timezone.utc, dt.timedelta(seconds=60)
LATE_S = 60.0  # a decision made more than this after its minute is missed
CLOCK_S = 5.0  # a source clock this far from ours is reported
MAX_BYTES, MAX_POLL_ROWS, MAX_POLL_BYTES, MAX_PAGES = 500_000_000, 1000, 5_000_000, 100
FORECAST_REACH = dt.timedelta(days=16)  # no weather service looks further ahead
RECEIPTS = ("observed", "assumed")


class Source(Protocol):
    header: Mapping[str, Any]

    def poll(self, after_cursor: Any, limit: int) -> Mapping[str, Any]: ...


class CursorLost(Exception):
    """The source does not know the cursor any more, for example because it restarted."""


class SourceFailed(Exception):
    pass


class Overfull(Exception):
    pass


class SystemClock:
    def now(self) -> dt.datetime:
        return dt.datetime.now(UTC)

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


def _text(doc: Any) -> str:
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _clean(v: Any) -> Any:
    """What is no finite number is no value, as when a trace file is read."""
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    return [_clean(x) for x in v] if isinstance(v, list) else v


def _hash(before: str, seq: int, kind: str, key: str, doc: str) -> str:
    return hashlib.sha256("\x1f".join((before, str(seq), kind, key, doc)).encode()).hexdigest()


class Inbox:
    """One source's readings in an SQLite file of its own. One object belongs to one thread; other processes may read at any time.

    An Inbox for writing holds a shared lock on `<file>.lock` until it is closed, so that no restore puts this file in place or takes it back meanwhile.
    """

    def __init__(self, path: Path, header: Mapping[str, Any] | None = None, *, receipts: str = "observed", clock: Any = None, readonly: bool = False,
                 max_bytes: int = MAX_BYTES, max_readings: int = telemetry.MAX_READINGS, max_poll_rows: int = MAX_POLL_ROWS, max_poll_bytes: int = MAX_POLL_BYTES, fault: Callable[[str], None] | None = None):
        if receipts not in RECEIPTS:
            raise ValueError(f"receipts must be one of {', '.join(RECEIPTS)}")
        if not 1 <= max_poll_rows:
            raise ValueError("max_poll_rows must be at least 1")
        self.receipts, self.clock = receipts, clock or SystemClock()
        self.max_bytes, self.max_readings, self.max_poll_rows, self.max_poll_bytes = max_bytes, max_readings, max_poll_rows, max_poll_bytes
        self.fault = fault or (lambda _: None)
        path = Path(path).resolve()
        self._lock = None if readonly else recovery.StoreLock(path, busy=f"the inbox {path.name} is being restored, or too many programs have it open; try again later")
        try:
            self.db = sqlite3.connect(path.as_uri() + "?mode=ro" if readonly else path, uri=readonly, timeout=30, isolation_level=None)
        except BaseException:
            self._unlock()
            raise
        try:
            if not readonly:
                self._create(header)
            row = self.db.execute("SELECT doc FROM log WHERE seq = 1 AND kind = 'header'").fetchone()
            if row is None:
                raise ValueError("this is no inbox")
            self.header = json.loads(row[0])
            if header is not None and telemetry.Header(header).doc != telemetry.Header(self.header).doc:
                raise ValueError("this inbox holds the readings of another header; start a new inbox")
        except BaseException:
            self.close()
            raise
        checked = telemetry.Header(self.header)
        self._points = checked.points
        # Reads the times of a reading without the rule that nothing arrives before it happened, so that such a reading is kept and marked.
        self._times = telemetry.Header({**self.header, "points": [{**p, "kind": "forecast"} for p in checked.doc["points"]]})

    def _create(self, header: Mapping[str, Any] | None) -> None:
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        with self._transaction():
            self.db.execute("CREATE TABLE IF NOT EXISTS log (seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, key TEXT NOT NULL, doc TEXT NOT NULL, hash TEXT NOT NULL)")
            self.db.execute("CREATE INDEX IF NOT EXISTS log_kind ON log (kind, key)")
            self.db.execute("CREATE INDEX IF NOT EXISTS log_newest ON log (kind)")  # its rows are in the order of seq
            for name, when in (("no_update", "BEFORE UPDATE ON log"), ("no_delete", "BEFORE DELETE ON log"),
                               ("no_replace", "BEFORE INSERT ON log WHEN NEW.seq <= (SELECT MAX(seq) FROM log)")):
                self.db.execute(f"CREATE TRIGGER IF NOT EXISTS {name} {when} BEGIN SELECT RAISE(ABORT, 'the inbox is only added to'); END")
            if not self.db.execute("SELECT 1 FROM log LIMIT 1").fetchone():
                if header is None:
                    raise ValueError("a new inbox needs the header of its source")
                telemetry.Header(header)
                self._append("header", "", dict(header))

    def close(self) -> None:
        self.db.close()
        self._unlock()

    def _unlock(self) -> None:
        if self._lock:
            self._lock.release()

    def __enter__(self) -> "Inbox":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _transaction(self) -> "_Transaction":
        return _Transaction(self.db)

    def _append(self, kind: str, key: str, doc: Mapping[str, Any]) -> int:
        last = self.db.execute("SELECT seq, hash FROM log ORDER BY seq DESC LIMIT 1").fetchone() or (0, "")
        seq, text = last[0] + 1, _text(doc)
        self.db.execute("INSERT INTO log VALUES (?, ?, ?, ?, ?)", (seq, kind, key, text, _hash(last[1], seq, kind, key, text)))
        return seq

    def _last(self, kind: str) -> dict[str, Any] | None:
        row = self.db.execute("SELECT doc FROM log WHERE seq = (SELECT MAX(seq) FROM log WHERE kind = ?)", (kind,)).fetchone()
        return json.loads(row[0]) if row else None

    # --- what is in it ---------------------------------------------------------------------------
    @property
    def cursor(self) -> Any:
        return (self._last("cursor") or {}).get("cursor")

    def entries(self, *kinds: str, after: int = 0) -> Iterator[tuple[int, str, dict[str, Any]]]:
        marks = ",".join("?" * len(kinds))
        for seq, kind, doc in self.db.execute(f"SELECT seq, kind, doc FROM log WHERE +kind IN ({marks}) AND seq > ? ORDER BY seq", (*kinds, after)):
            yield seq, kind, json.loads(doc)

    def readings_since(self, since: dt.datetime) -> list[dict[str, Any]]:
        """The stored readings whose event is not before `since`, in their order. It reads from the end and stops, so that it takes as long after a month as after an hour.
        An event is never later than its arrival, except for a forecast of the weather: with such points it reads back as far as a forecast reaches."""
        ahead = FORECAST_REACH if any(p["kind"] == "forecast" for p in self._points.values()) else dt.timedelta()
        end, out = since - ahead - dt.timedelta(seconds=telemetry.SKEW_S), []
        for (text,) in self.db.execute("SELECT doc FROM log WHERE kind = 'reading' ORDER BY seq DESC"):
            doc = json.loads(text)
            if dt.datetime.fromisoformat(doc["ingested_at"]) < end:
                break
            if dt.datetime.fromisoformat(doc["event"]) >= since:
                out.append(doc)
        return out[::-1]

    def count(self, kind: str = "reading") -> int:
        return self.db.execute("SELECT COUNT(*) FROM log WHERE kind = ?", (kind,)).fetchone()[0]

    def head(self) -> tuple[int, str]:
        """Keep this elsewhere and give it to verify() later: a chain alone can not show that its end was cut off."""
        return self.db.execute("SELECT seq, hash FROM log ORDER BY seq DESC LIMIT 1").fetchone()

    def verify(self, head: tuple[int, str] | None = None) -> dict[str, Any]:
        before, number, found = "", 0, head is None
        for seq, kind, key, doc, stored in self.db.execute("SELECT seq, kind, key, doc, hash FROM log ORDER BY seq"):
            number += 1
            if seq != number:
                raise RuntimeError(f"entry {number} of the inbox is missing")
            before = _hash(before, seq, kind, key, doc)
            if before != stored:
                raise RuntimeError(f"entry {seq} of the inbox was changed")
            found = found or (seq, stored) == tuple(head)
        if not found:
            raise RuntimeError(f"the inbox does not hold entry {head[0]} as it was: it was cut off or rewritten")
        return {"entries": number, "head": before}

    def silent_s(self, now: dt.datetime) -> float | None:
        """Seconds since a new reading was last taken in; None if there never was one."""
        last = self._last("reading")
        return (now - dt.datetime.fromisoformat(last["ingested_at"])).total_seconds() if last else None

    # --- taking readings in -----------------------------------------------------------------------
    def _read(self, raw: Any, now: dt.datetime, cursor: Any) -> tuple[str, str, dict[str, Any]]:
        """kind, key and doc of one reading."""
        try:
            if not isinstance(raw, Mapping):
                raise ValueError("a reading is an object")
            given = raw.get("receipt") is not None
            row = dict(raw)
            if not given and self.receipts == "observed":
                row["receipt"] = now.isoformat()
            r = telemetry.read_row(row, self._times)
        except (ValueError, TypeError) as exc:
            doc = {"row": raw, "why": str(exc)[:200], "cursor": cursor, "ingested_at": now.isoformat()}
            return "refused", hashlib.sha256(_text(raw).encode()).hexdigest(), doc
        event, receipt, skew = r["event"], r["receipt"], dt.timedelta(seconds=telemetry.SKEW_S)
        marks = []
        if self._points[r["point"]]["kind"] != "forecast":
            marks += ["event after receipt"] * (event - receipt > skew) + ["event in the future"] * (event - now > skew)
        marks += ["receipt in the future"] * (receipt - now > skew)
        key = _text([r["point"], event.isoformat(), r["revision"], _clean(row.get("value")), r["unit"], r["quality"]])
        doc = {"row": row, "event": event.isoformat(), "receipt": receipt.isoformat(), "receipt_kind": "source" if given else self.receipts,
               "cursor": cursor, "ingested_at": now.isoformat(), **({"marks": marks} if marks else {})}
        return "reading", key, doc

    def _known(self, kind: str, key: str, doc: Mapping[str, Any]) -> bool:
        """The same reading again. One with an earlier arrival than every copy held is kept too: the source says so, or the clock here was ahead before."""
        rows = self.db.execute("SELECT doc FROM log WHERE kind = ? AND key = ?", (kind, key)).fetchall()
        return bool(rows) and (kind == "refused" or any(json.loads(d).get("receipt", "") <= doc["receipt"] for (d,) in rows))

    def counts(self, doc: Mapping[str, Any], units: Mapping[str, str | None]) -> bool:
        """Whether the model takes this stored reading. units: point -> unit of the model."""
        row = doc["row"]
        point = self._points[row["point"]]
        return "marks" not in doc and telemetry.judge(point, row, units.get(row["point"], row.get("unit") or point["unit"]))[1] is None

    def ingest(self, page: Mapping[str, Any], units: Mapping[str, str | None] | None = None) -> dict[str, Any]:
        """One page: its readings and its cursor, all or nothing. usable: point and event of every reading that the model takes, also of one that was here before.
        again: how many copies of refused or marked readings came once more; they are among the duplicates and no proof that anything was taken."""
        readings, cursor, source_time = page.get("readings"), page.get("cursor"), page.get("source_time")
        if not isinstance(readings, list):
            raise SourceFailed("the source gave no list of readings")
        if len(readings) > self.max_poll_rows:
            raise SourceFailed(f"the source gave {len(readings)} readings at once; at most {self.max_poll_rows} are taken")
        if cursor is not None and (not isinstance(cursor, (str, int)) or isinstance(cursor, bool)):
            raise SourceFailed("a cursor is a text or a whole number")
        readings = _clean(readings)
        try:
            size = len(_text([readings, cursor]).encode())
        except (TypeError, ValueError) as exc:
            raise SourceFailed(f"the source gave something that is no JSON: {exc}") from exc
        if size > self.max_poll_bytes:
            raise SourceFailed(f"the source gave {size} bytes at once; at most {self.max_poll_bytes} are taken")
        now = self.clock.now()
        out, taken = {"new": 0, "duplicates": 0, "refused": 0, "marked": 0}, []
        again = {"refused": 0, "marked": 0}
        sender = str(page.get("sender") or "")[:80]
        with self._transaction():
            self.fault("begin")
            old = self.cursor
            if type(cursor) is int and type(old) is int and cursor < old:
                self._append("note", "restart", {"note": f"the source went back from cursor {old} to {cursor}", "ingested_at": now.isoformat()})
            held = self.count() + self.count("refused")  # a view of the inbox holds both
            for raw in readings:
                kind, key, doc = self._read(raw, now, cursor)
                bad = "refused" if kind == "refused" else "marked" if "marks" in doc else ""
                if kind == "reading" and self.counts(doc, units or {}):
                    taken.append((raw["point"], dt.datetime.fromisoformat(doc["event"])))
                if sender and kind == "reading":
                    doc["sender"] = sender
                if self._known(kind, key, doc):
                    out["duplicates"] += 1
                    if bad:
                        again[bad] += 1
                    continue
                if held + out["new"] + out["refused"] >= self.max_readings:
                    raise Overfull(f"the inbox holds {self.max_readings} readings, refused ones included; start a new inbox")
                self._append(kind, key, doc)
                out["refused" if kind == "refused" else "new"] += 1
                out["marked"] += "marks" in doc
                self.fault("row")
            if cursor is None:
                cursor = old
            if cursor != old or out["new"] or out["refused"]:
                self.fault("cursor")
                self._append("cursor", "", {"cursor": cursor, "source_time": source_time, "ingested_at": now.isoformat(), **out})
            self._room()
            self.fault("commit")
        self.fault("committed")
        return {**out, "usable": taken, "again": again}

    def _room(self) -> None:
        used = self.db.execute("PRAGMA page_count").fetchone()[0] * self.db.execute("PRAGMA page_size").fetchone()[0]
        if used > self.max_bytes:
            raise Overfull(f"the inbox would use {used} bytes of at most {self.max_bytes}; nothing of this page was kept")

    def note(self, key: str, note: str) -> None:
        with self._transaction():
            self._append("note", key, {"note": note, "ingested_at": self.clock.now().isoformat()})

    def drain(self, source: Source, max_pages: int = MAX_PAGES) -> dict[str, Any]:
        """Take what the source has, page by page. `notes` says what was not as it should be."""
        out: dict[str, Any] = {"pages": 0, "new": 0, "duplicates": 0, "refused": 0, "marked": 0, "backlog": False, "notes": []}
        cursor, seen, lost = self.cursor, set(), False
        while True:
            try:
                page = source.poll(cursor, self.max_poll_rows)
                if not isinstance(page, Mapping):
                    raise SourceFailed("the source gave no page")
            except CursorLost as exc:
                if lost or cursor is None:
                    raise SourceFailed(f"the source does not accept a new start: {exc}") from exc
                self.note("restart", f"the source does not know cursor {cursor!r} any more; reading again from its start")
                out["notes"].append("the source restarted")
                cursor, lost = None, True
                continue
            except SourceFailed:
                raise
            except Exception as exc:
                raise SourceFailed(f"the source could not be read: {type(exc).__name__}: {str(exc)[:200]}") from exc
            got = self.ingest(page)
            out["pages"] += 1
            for key in ("new", "duplicates", "refused", "marked"):
                out[key] += got[key]
            if page.get("source_time"):
                try:
                    off = (telemetry.clock.parse_utc(page["source_time"]) - self.clock.now()).total_seconds()
                    if abs(off) > CLOCK_S and not any("source clock" in n for n in out["notes"]):
                        out["notes"].append(f"the source clock differs by {off:.0f} s")
                except (ValueError, TypeError, AttributeError):
                    out["notes"].append("the source time can not be read")
            if not page.get("more"):
                return out
            following = page.get("cursor")
            if following is None or following == cursor or following in seen:
                out["notes"].append("the source repeats a page")
                return out
            seen.add(following)
            cursor = following
            if out["pages"] >= max_pages:
                out["backlog"] = True
                return out

    # --- decisions ---------------------------------------------------------------------------------
    def decision(self, minute: dt.datetime) -> dict[str, Any] | None:
        row = self.db.execute("SELECT doc FROM log WHERE kind = 'decision' AND key = ?", (minute.astimezone(UTC).isoformat(),)).fetchone()
        return json.loads(row[0]) if row else None

    def decide(self, minute: dt.datetime, **more: Any) -> dict[str, Any]:
        """Record once what was there when the decision of a minute was made. It is `missed` if that was more than 60 s late."""
        key = minute.astimezone(UTC).isoformat()
        with self._transaction():
            if old := self.decision(minute):
                return old
            now = self.clock.now()
            late = (now - minute).total_seconds()
            if late < 0:
                raise ValueError(f"the decision of {key} can not be made before its minute")
            doc = {**more, "minute": key, "issued_at_wall": now.isoformat(), "late_s": round(late, 3), "status": "missed" if late > LATE_S else "on time",
                   "inbox_seq": self.head()[0], "silent_s": self.silent_s(now)}
            self.fault("decision")
            self._append("decision", key, doc)
            self._room()
        return doc

    def decisions(self) -> list[dict[str, Any]]:
        return [doc for _, _, doc in self.entries("decision")]

    def source(self) -> "InboxSource":
        return InboxSource(self)


class _Transaction:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def __enter__(self) -> None:
        self.db.execute("BEGIN IMMEDIATE")

    def __exit__(self, kind: Any, *_: Any) -> None:
        if kind is None:
            try:
                self.db.execute("COMMIT")
                return
            except BaseException:
                self._undo()
                raise
        self._undo()

    def _undo(self) -> None:
        if self.db.in_transaction:  # SQLite ends it by itself after some errors, such as a full disk
            self.db.execute("ROLLBACK")


class InboxSource(telemetry.MemorySource):
    """The Inbox as a trace: poll(t) gives what had arrived by t. refresh() takes in what the Inbox has got since."""

    def __init__(self, inbox: Inbox):
        super().__init__(inbox.header)
        self.inbox, self._seen_seq = inbox, 1
        self._floor: dt.datetime | None = None  # just after the latest decision recorded so far in the Inbox
        self.refresh()

    def refresh(self) -> None:
        held: dict[int, dt.datetime] = {}  # reading number -> the earliest time that may see it
        for seq, kind, doc in self.inbox.entries("reading", "refused", "decision", after=self._seen_seq):
            self._seen_seq = seq
            if kind == "decision":
                after = dt.datetime.fromisoformat(doc["minute"]) + dt.timedelta(microseconds=1)
                self._floor = max(after, self._floor or after)
            elif kind == "refused":
                self.count += 1
                row = doc["row"] if isinstance(doc["row"], Mapping) else {}
                self.refused.append({"number": self.count, "point": str(row.get("point"))[:200], "event": str(row.get("event"))[:60], "why": doc["why"]})
            else:
                self.add([doc["row"]])
                if self._floor:
                    held[self.count] = self._floor
        if held:
            self._waiting = [(max(when, held.get(number, when)), number, reading) for when, number, reading in self._waiting]
            heapq.heapify(self._waiting)


class Follower:
    """A source for forecast.Forecaster that runs in real time: poll(t) waits for the minute t and decides with what the Inbox then holds.

    It reads the source `lead_s` before the minute, so that a reading stamped with its arrival here is in time, and again at the minute
    for readings the source stamped itself. A minute reached more than 60 s late is recorded as missed, and stays so.
    """

    def __init__(self, source: Source, inbox: Inbox, clock: Any = None, lead_s: float = 5.0):
        if not 0 <= lead_s < 60:
            raise ValueError("lead_s must be at least 0 and under 60")
        self.live, self.inbox, self.lead_s = source, inbox, lead_s
        self.clock = clock or inbox.clock
        inbox.clock = self.clock
        self.view = inbox.source()
        self.missed: set[dt.datetime] = set()

    header = property(lambda self: self.view.header)
    refused = property(lambda self: self.view.refused)
    per_point = property(lambda self: self.view.per_point)
    sha256 = property(lambda self: self.view.sha256)

    def span(self) -> tuple[dt.datetime, dt.datetime] | None:
        return self.view.span()

    def _wait(self, until: dt.datetime) -> None:
        while (left := (until - self.clock.now()).total_seconds()) > 0:
            self.clock.sleep(left)

    def _drain(self, problems: list[str]) -> None:
        try:
            got = self.inbox.drain(self.live)
            problems += [n for n in got["notes"] if n not in problems] + ["more is waiting at the source"] * got["backlog"]
        except SourceFailed as exc:
            problems.append(str(exc))

    def reach(self, minute: dt.datetime) -> dict[str, Any]:
        doc = self.inbox.decision(minute)
        if doc is None:
            problems: list[str] = []
            if self.clock.now() < minute - dt.timedelta(seconds=self.lead_s):
                self._wait(minute - dt.timedelta(seconds=self.lead_s))
                self._drain(problems)
            self._wait(minute)
            self._drain(problems)
            self._wait(minute)  # the clock may have been set back while the source answered
            doc = self.inbox.decide(minute, problems=problems)
        if doc["status"] == "missed":
            self.missed.add(minute.astimezone(UTC))
        self.view.refresh()
        return doc

    def poll(self, until: dt.datetime) -> list[dict[str, Any]]:
        self.reach(until)
        return self.view.poll(until)


class LiveForecaster(forecast.Forecaster):
    """A forecast from a Follower: a step that is made more than 60 s after its decision time is withheld as missed, not issued.
    A longer step may be made later, as long as a minute is left before the time that it predicts."""

    def record(self, k: int, t: dt.datetime, *more: Any) -> dict[str, Any]:
        out = super().record(k, t, *more)
        late = max(LATE_S, 60.0 * (self.step_minutes - 1))
        if out["status"] != "lead-in" and (self.step_minutes == 1 and t.astimezone(UTC) in self.source.missed or (self.source.clock.now() - t).total_seconds() > late):
            out["status"], out["why"] = "withheld", [f"missed: made more than {late:g} s after its decision time", *out["why"]]
        return out


def follow(source: Source, inbox: Inbox, clock: Any = None, *, first: dt.datetime | None = None, minutes: int | None = None, lead_s: float = 5.0) -> Iterator[tuple[dict[str, Any], list[dict[str, Any]]]]:
    """For every full minute: the decision record and the readings that became known. Without `minutes` it goes on."""
    follower = Follower(source, inbox, clock, lead_s)
    if first is None:
        first = follower.clock.now().astimezone(UTC).replace(second=0, microsecond=0) + STEP
    if first.second or first.microsecond:
        raise ValueError("first must be a whole minute")
    k = 0
    while minutes is None or k < minutes:
        t = first + k * STEP
        doc = follower.reach(t)
        yield doc, follower.view.poll(t)
        k += 1
