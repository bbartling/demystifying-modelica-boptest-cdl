"""Routes for traces of recorded data and for one-minute forecasts. Everything here reads recordings; nothing is sent to a building."""
from __future__ import annotations

import bisect
import contextlib
import datetime as dt
import hashlib
import math
import sqlite3
import threading
import uuid
from functools import lru_cache
from typing import Any, Literal, Optional

from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import Field

from . import comparison, experiments, forecast, graph, idf, model_workspace, telemetry
from .api_geometry import _built as drawn
from .api_models import VERSION, resolver
from .body import RequestBody
from .store import utc_now

BAND_WINDOW, BAND_LEAST = 240, 30
FAR = dt.datetime(9999, 1, 1, tzinfo=dt.timezone.utc)


class TraceBody(RequestBody):
    text: str = Field(min_length=2, max_length=60_000_000, description="JSON lines: the header first, then one reading per line. See FORECAST.md")
    name: str = Field("", max_length=200)


class ForecastBody(RequestBody):
    trace_id: uuid.UUID
    version: str = Field("active", max_length=80, description=VERSION)
    title: str = Field("", max_length=200)
    first_issue_at: str = Field(max_length=40, description="First decision time, with UTC offset")
    lead_in_minutes: int = Field(720, ge=0, le=forecast.MAX_LEAD_IN, description="Simulated with recorded weather and commands before the first prediction")
    intervals: int = Field(60, ge=1, le=forecast.MAX_INTERVALS)
    weather: Literal["persistence", "forecast", "retrospective", "weather_file"] = "persistence"
    weather_max_age_s: float = Field(3600, gt=0, le=86400)
    correction_minutes: float = Field(5.0, ge=0, le=1440, description="Only for correction 'recent': how fast it follows the newest difference. It is no parameter of the building")
    correction: Literal["recent", "learned-v1"] = Field("learned-v1", description="learned-v1: the last reading and as much of the computed change as past minutes say. recent: EnergyPlus moved by the difference of the last minutes, as in earlier versions")
    targets: Optional[list[str]] = Field(None, max_length=60)


class Stale(Exception):
    """The attempt has ended or another one took its place. It may not write any more."""


class Jobs(forecast.Store):
    """Forecasts with their attempts. An attempt is one passage through the queue and the engine, with an id that is never used again.
    A forecast has at most one open attempt, and only that one may change the state or add minutes. Every change is one transaction."""

    def __init__(self, repo: Any):
        with repo._transaction():
            super().__init__(repo)  # what was queued or running is interrupted now
            repo.db.execute("CREATE TABLE IF NOT EXISTS forecast_attempts (attempt_id TEXT PRIMARY KEY, forecast_id TEXT NOT NULL, began_at TEXT, ended_at TEXT, cancel INTEGER NOT NULL DEFAULT 0)")
            repo.db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_open_attempt ON forecast_attempts (forecast_id) WHERE ended_at IS NULL")
            for key, attempt in repo._all("SELECT forecast_id, attempt_id FROM forecast_attempts WHERE ended_at IS NULL"):
                if self.get(key)["state"] == "interrupted":
                    self.halt(key, attempt)
                else:
                    self._close(attempt)

    def _open(self, key: str, attempt: str) -> None:
        self.repo.db.execute("INSERT INTO forecast_attempts (attempt_id, forecast_id, began_at) VALUES (?, ?, ?)", (attempt, key, utc_now()))

    def _close(self, attempt: str) -> None:
        self.repo.db.execute("UPDATE forecast_attempts SET ended_at = ? WHERE attempt_id = ?", (utc_now(), attempt))

    def _own(self, key: str, attempt: str) -> bool:
        """Whether a cancel was asked for, or Stale."""
        if (now := self.attempt(key)) is None or now[0] != attempt:
            raise Stale("this attempt was replaced or has ended")
        return now[1]

    def attempt(self, key: str) -> tuple[str, bool] | None:
        """The open attempt, and whether it was asked to stop."""
        rows = self.repo._all("SELECT attempt_id, cancel FROM forecast_attempts WHERE forecast_id = ? AND ended_at IS NULL", (key,))
        return (rows[0][0], bool(rows[0][1])) if rows else None

    def reserve(self, doc: dict[str, Any], files: dict[str, bytes], key: str | None, text: str, attempt: str) -> tuple[str, bool]:
        """The forecast, its first attempt and the Idempotency-Key together. For a key that is taken: its forecast, and False."""
        with self.repo._transaction():
            if old := self.repo.replay("forecasts", key, text):
                return old["forecast_id"], False
            if not self.repo._all("SELECT 1 FROM traces WHERE trace_id = ?", (doc["trace_id"],)):
                raise Stale("a cleanup removed this recording while the forecast was prepared; upload it again")
            row = self.add(doc, files)
            self._open(row["forecast_id"], attempt)
            self.repo.remember("forecasts", key, text, {"forecast_id": row["forecast_id"]})
            return row["forecast_id"], True

    def admit(self, key: str, attempt: str) -> None:
        """A stopped forecast back into the queue."""
        with self.repo._transaction():
            if self.attempt(key) or self.get(key)["state"] not in ("interrupted", "cancelled", "failed"):
                raise Stale("this forecast is not stopped")
            self._open(key, attempt)
            self.update(key, state="queued", error=None)

    def begin(self, key: str, attempt: str) -> dict[str, Any]:
        with self.repo._transaction():
            if self._own(key, attempt) or self.get(key)["state"] != "queued":
                raise forecast.Interrupted
            return self.update(key, state="running", error=None)

    def keep_as(self, attempt: str, key: str, *step: Any) -> None:
        with self.repo._transaction():
            self._own(key, attempt)
            self.keep(key, *step)

    def ask_cancel(self, key: str, attempt: str) -> None:
        """Written down before the engine is told, so that a crash in between does not lose it."""
        with self.repo._transaction():
            self._own(key, attempt)
            self.repo.db.execute("UPDATE forecast_attempts SET cancel = 1 WHERE attempt_id = ?", (attempt,))
            if self.get(key)["state"] == "queued":
                self.update(key, state="cancelled", error=None)

    def end(self, key: str, attempt: str, state: str, **changes: Any) -> None:
        with self.repo._transaction():
            self._own(key, attempt)
            self.update(key, state=state, **changes)
            self._close(attempt)

    def halt(self, key: str, attempt: str, why: str = "it was stopped before its end") -> None:
        """The end of an attempt that did not get to its last minute."""
        with self.repo._transaction():
            if self._own(key, attempt):
                self.end(key, attempt, "cancelled", error=None)
            else:
                self.end(key, attempt, "interrupted", error=f"{why}; POST /api/forecasts/{{forecast_id}}/resume continues it")


class _Errors:
    """The errors of issued minutes, brought forward in time: every reading counts from its arrival on, and only until a better version arrives."""

    def __init__(self, records: list[dict[str, Any]], known: telemetry.Known, name: str):
        self.minutes = [(dt.datetime.fromisoformat(r["target"]), (r["predictions"].get(name) or {}).get("value") if r["status"] == "issued" else None) for r in records]
        self.targets = [t for t, _ in self.minutes]
        self.rows = sorted(((row["receipt"], row) for versions in known.rows.get(name, {}).values() for row in versions), key=lambda x: x[0])
        self.next, self.seen, self.errors, self.order = 0, {}, {}, []

    def until(self, issue: dt.datetime, minute: int) -> list[float]:
        """The errors of the minutes before this one. A clock may run a little ahead, so a reading of the minute itself can be there already."""
        while self.next < len(self.rows) and self.rows[self.next][0] <= issue:
            row = self.rows[self.next][1]
            self.next += 1
            n = bisect.bisect_left(self.targets, row["event"])  # the minute that ends at or after the event
            if n == len(self.targets) or row["event"] <= self.targets[n] - forecast.STEP or self.minutes[n][1] is None:
                continue
            held = self.seen.setdefault(n, {})
            if (old := held.get(row["event"])) is None or (row["revision"], row["receipt"]) >= (old["revision"], old["receipt"]):
                held[row["event"]] = row
            good = [e for e, r in held.items() if r["good"]]
            if good and n not in self.errors:
                bisect.insort(self.order, n)
            elif not good and n in self.errors:
                self.order.remove(n)
                del self.errors[n]
            if good:
                self.errors[n] = self.minutes[n][1] - held[max(good)]["value"]
        end = bisect.bisect_left(self.order, minute)
        return [self.errors[n] for n in self.order[max(0, end - BAND_WINDOW):end]]


def series(records: list[dict[str, Any]], known: telemetry.Known, name: str) -> list[dict[str, Any]]:
    """One point over time. The band comes from the errors as they were known at each decision time, each with the version of the reading that
    had arrived by then. So neither a later reading nor a later correction changes an earlier band. `measured` is the version that counts now."""
    out, arrived = [], _Errors(records, known, name)
    truth = forecast.measured(records, known, name)
    for r, y in zip(records, truth):
        p, target = r["predictions"].get(name) or {}, dt.datetime.fromisoformat(r["target"])
        issue = dt.datetime.fromisoformat(r["issue_at"])
        recent = arrived.until(issue, len(out))
        band = round(2 * math.sqrt(sum(e * e for e in recent) / len(recent)), 4) if len(recent) >= BAND_LEAST else None
        value = p.get("value")
        why = None
        if y is None:
            bad = [e for e in known.order.get(name, ()) if target - forecast.STEP < e <= target] if name in known.order else []
            why = known.at(name, bad[-1])["why"] or telemetry.OUTSIDE if bad else "no reading in this minute"
        out.append({"k": r["k"], "target": r["target"], "status": r["status"], "predicted": value, "simulated": p.get("simulated"), "measured": y, "last_known": p.get("last"), "band": band, "gap": why,
                    "outside": None if band is None or y is None or value is None or r["status"] != "issued" else abs(value - y) > band})
    return out


def add_routes(app: FastAPI, adapter: Any, repo: Any, lab: experiments.Lab, fail: Any, may_run: Any, may_propose: Any) -> None:
    store = Jobs(repo)
    pick = resolver(fail)
    able = hasattr(adapter, "prepare")
    alive: set[str] = set()  # attempts that this process still has in the queue or in the engine. It holds one before the database does and longer
    starting = threading.RLock()  # for requests that start, cancel or resume. The worker never takes it, so none of them waits for EnergyPlus
    key_header = Header(None, alias="Idempotency-Key", max_length=255)

    def trace_of(key: Any) -> tuple[dict, str]:
        try:
            return store.trace(str(key))
        except KeyError as exc:
            raise fail(404, "not found", "no such trace") from exc

    def forecast_of(key: Any) -> dict:
        try:
            return store.get(str(key))
        except KeyError as exc:
            raise fail(404, "not found", "no such forecast") from exc

    def room() -> None:
        try:
            store.room()
        except forecast.Overfull as exc:
            raise fail(507, "storage full", str(exc)) from exc

    def source_of(text: str) -> telemetry.MemorySource:
        head, rows, _ = telemetry.parse_lines(text)
        return telemetry.MemorySource(head, rows)

    @lru_cache(maxsize=4)
    def everything(trace_id: str, units: tuple[tuple[str, str | None], ...]) -> telemetry.Known:
        """All readings of a trace, also those that came late. Only for judging, never for predicting."""
        source = source_of(store.trace(trace_id)[1])
        known = telemetry.Known(source.header, dict(units))
        known.accept(source.poll(FAR))
        return known

    def known_for(doc: dict) -> telemetry.Known:
        return everything(doc["trace_id"], tuple(sorted((b["point"], b["twin_unit"]) for b in doc["bindings"] if b["status"] == "ok")))

    # --- traces --------------------------------------------------------------------------------
    @app.post("/api/traces", tags=["forecast"], status_code=201, dependencies=[may_propose])
    def add_trace(body: TraceBody):
        """Keep a recording. Rows that can not be used are counted and named; the rest is used. The same text is stored once."""
        room()
        try:
            head, rows, notes = telemetry.parse_lines(body.text)
            source = telemetry.MemorySource(head, rows)
        except (ValueError, TypeError, AttributeError) as exc:
            raise fail(422, "invalid", str(exc)) from exc
        span = source.span()
        return store.add_trace(body.text, {"name": body.name or head.get("title") or "", "origin": head["origin"], "tz": source.header.tz, "readings": source.count, "refused": len(source.refused), "refused_first": source.refused[:20], "notes": notes, "assumed_receipts": {p: c[1] for p, c in source.per_point.items() if c[1]},
                                           "first_event": forecast.iso(span[0]) if span else None, "last_event": forecast.iso(span[1]) if span else None, "content_sha256": source.sha256, "header": source.header.doc})

    @app.get("/api/traces", tags=["forecast"])
    def list_traces():
        return {"traces": [{k: v for k, v in t.items() if k not in ("header", "refused_first")} for t in store.traces()]}

    @app.get("/api/traces/{trace_id}", tags=["forecast"])
    def read_trace(trace_id: uuid.UUID, version: str = Query("active", max_length=80, description=VERSION)):
        """The recording, and which point of the model each of its points stands for. Nothing is matched by guessing."""
        doc, _ = trace_of(trace_id)
        if not able:
            return {**doc, "bindings": None}
        snap = pick(version)
        table = forecast.point_table(snap.text, adapter.root)
        return {**doc, "model": snap.identity(), "bindings": telemetry.bind(telemetry.Header(doc["header"]), table["points"], graph.build(idf.Model(snap.text, idf.schema(adapter.root))))}

    # --- forecasts -----------------------------------------------------------------------------
    def work(key: str, attempt: str) -> Any:
        def job(_doc: dict, stop: Any, progress: Any) -> dict:
            try:
                doc = store.begin(key, attempt)
                text = store.file(doc["files"]["model.idf"]).decode()
                epw = store.file(doc["files"]["weather.epw"])
                source = source_of(store.trace(doc["trace_id"])[1])
                run = forecast.Forecaster(adapter, text, epw, source, doc["config"])
                result = run.run(lambda k, record, chain, ms: store.keep_as(attempt, key, k, record, chain, ms), stop, store.steps(key), lambda done, total: progress(done, total))
                records = store.steps(key)
                result["score"] = forecast.score(records, known_for(doc), doc["targets"], run.known.units, source.header.doc.get("occupied"))
                store.end(key, attempt, "done", result=result)
                return {"forecast_id": key}
            except forecast.Interrupted:
                store.halt(key, attempt)
                raise
            except Stale:
                raise
            except Exception as exc:
                store.end(key, attempt, "failed", error=str(exc)[:600])
                raise
            finally:
                alive.discard(attempt)
        return job

    def dropped(key: str, attempt: str) -> None:
        try:
            store.halt(key, attempt)
        finally:
            alive.discard(attempt)

    def settle(key: str) -> tuple[str, bool] | None:
        """The open attempt. One that nothing works on any more, because its end could not be stored, is ended here."""
        now = store.attempt(key)
        if now and now[0] not in alive and now == store.attempt(key):
            with contextlib.suppress(Stale):  # it ended in this moment
                store.halt(key, now[0])
        return store.attempt(key)

    def seen(doc: dict) -> dict:
        """The state as it is. Nothing works on an attempt that is open and not alive, so nobody has to wait for it."""
        key = doc["forecast_id"]
        if doc["state"] not in ("queued", "running"):
            return doc
        try:
            settle(key)
            return store.get(key)
        except sqlite3.Error:
            now = store.attempt(key)
            return doc if now is None or now[0] in alive else {**doc, "state": "cancelled" if now[1] else "interrupted", "error": "it stopped, and its end could not be stored yet"}

    def submit(key: str, attempt: str) -> dict:
        """Hand an open attempt to the laboratory. If that fails, the attempt ends and the same request can be sent again."""
        try:
            doc = store.get(key)
            lab.submit({"id": attempt, "kind": "forecast", "title": doc["title"], "forecast_id": key, "model_sha256": doc["model"]["sha256"], "total": doc["steps"]}, work(key, attempt), lambda: dropped(key, attempt))
        except BaseException as exc:
            if attempt not in lab.stops:  # it did not take the job, so nobody else ends the attempt
                try:
                    store.halt(key, attempt, str(exc))
                finally:
                    alive.discard(attempt)
            if isinstance(exc, experiments.Full):
                raise fail(429, "busy", str(exc)) from exc
            raise
        return shown(store.get(key))

    def go_on(key: str, repeated: bool = False) -> dict:
        """Put a stopped forecast back into the queue, once, also when two requests ask for it at the same time.
        repeated: the request that started it was sent again. That begins only what was accepted and never got as far as its first minute."""
        with starting:
            settle(key)
            with repo.lock:  # both from the same moment, because the worker may be ending
                now, doc = store.attempt(key), store.get(key)
            if repeated and (doc["state"] != "interrupted" or store.count(key)):
                return shown(doc)
            if now and now[1]:
                raise fail(409, "conflict", "this forecast is still stopping; try again in a moment")
            if now or doc["state"] == "done":
                raise fail(409, "conflict", f"this forecast is {doc['state']}")
            if doc["engine"] != adapter.build():
                raise fail(409, "conflict", "EnergyPlus is another build than the one that started this forecast")
            first = store.steps(key, 0, 1)
            if first and first[0].get("format") != forecast.FORMAT:
                raise fail(409, "conflict", "the stored minutes are from an earlier version and can not be continued; start the forecast again")
            return attempted(lambda attempt: store.admit(key, attempt) or (key, True))

    def attempted(accept: Any) -> dict:
        """Open a new attempt with `accept`, which gives the forecast and whether it is a new attempt, and start it."""
        attempt = str(uuid.uuid4())
        with starting:
            alive.add(attempt)
            try:
                key, new = accept(attempt)
            except BaseException as exc:
                alive.discard(attempt)
                if isinstance(exc, Stale):
                    raise fail(409, "conflict", str(exc)) from exc
                raise
            if new:
                return submit(key, attempt)
            alive.discard(attempt)
            return go_on(key, repeated=True)

    def shown(doc: dict) -> dict:
        return {k: v for k, v in doc.items() if k != "graph"} | {"steps_stored": store.count(doc["forecast_id"])}

    @app.post("/api/forecasts", tags=["forecast"], status_code=202, dependencies=[may_run])
    def start_forecast(body: ForecastBody, key: Optional[str] = key_header):
        """Replay a trace minute by minute. At each minute the reading of the next one is predicted and stored before it is looked at."""
        if not able:
            raise fail(501, "not supported", "this engine can not forecast")
        text = body.model_dump_json()
        if old := repo.replay("forecasts", key, text):
            return go_on(old["forecast_id"], repeated=True)
        try:
            doc, files = prepared(body)
        except HTTPException:
            if old := repo.replay("forecasts", key, text):  # the same request was accepted while this one was prepared
                return go_on(old["forecast_id"], repeated=True)
            raise
        return attempted(lambda attempt: store.reserve(doc, files, key, text, attempt))

    def prepared(body: ForecastBody) -> tuple[dict, dict[str, bytes]]:
        room()
        snap = pick(body.version)
        trace, content = trace_of(body.trace_id)
        try:
            epw = snap.weather if snap.weather is not None else adapter.weather()
            planned = forecast.plan(adapter, snap.text, epw, source_of(content), {k: v for k, v in body.model_dump().items() if k not in ("trace_id", "version", "title")})
        except (ValueError, OverflowError) as exc:
            raise fail(422, "invalid", str(exc)) from exc
        cfg = planned["config"]
        mode = forecast.MODES[cfg["weather"]]
        return ({"title": body.title or trace["name"], "trace_id": str(body.trace_id), "trace_sha256": trace["file_sha256"], "tz": trace.get("tz"), "origin": trace["origin"], "claim": mode["claim"], "claim_text": mode["text"] + (f" This is {planned['claim_condition']}." if planned.get("claim_condition") else ""), "claim_condition": planned.get("claim_condition"), "availability": planned["availability"], "assumed_receipts": planned["assumed_receipts"], "config": cfg, "model": snap.identity(), "reference_score": model_workspace.score_of(snap, adapter),
                         "engine": adapter.build(), "begin": planned["begin"], "first_issue_at": planned["first"], "last_target": planned["last_target"], "utc_offset_h": planned["utc_offset_h"],
                         "steps": round((dt.datetime.fromisoformat(planned["first"]) - dt.datetime.fromisoformat(planned["begin"])).total_seconds() / 60) + cfg["intervals"],
                         "time_basis": "decision and target times are UTC; EnergyPlus runs in local standard time; a value is the state at the end of its minute", "fixed_weather": forecast.FIXED if cfg["weather"] != "weather_file" else {},
                         "assumed": planned["assumed"], "targets": planned["targets"], "bindings": planned["bindings"], "graph": planned["graph"]}, {"model.idf": snap.text.encode(), "weather.epw": epw})

    @app.get("/api/forecasts", tags=["forecast"])
    def list_forecasts():
        keep = ("forecast_id", "created_at", "title", "state", "error", "claim", "claim_condition", "availability", "origin", "trace_id", "tz", "first_issue_at", "last_target", "model", "reference_score", "targets", "steps")
        return {"forecasts": [{k: d.get(k) for k in keep} | {"steps_stored": store.count(d["forecast_id"])} for d in map(seen, store.all())]}

    @app.get("/api/forecasts/{forecast_id}", tags=["forecast"])
    def read_forecast(forecast_id: uuid.UUID):
        return shown(seen(forecast_of(forecast_id)))

    @app.get("/api/forecasts/{forecast_id}/graph", tags=["forecast"])
    def forecast_graph(forecast_id: uuid.UUID):
        """Zones, equipment and air connections of the model that made this forecast, also when another model is active now."""
        doc = forecast_of(forecast_id)
        return {"model": doc["model"], **doc["graph"], "bindings": doc["bindings"]}

    @app.get("/api/forecasts/{forecast_id}/zones", tags=["forecast"])
    def forecast_zones(forecast_id: uuid.UUID, first: int = Query(0, ge=0), limit: int = Query(240, ge=1, le=1440), zone: Optional[str] = Query(None, max_length=200, description="Also the commands and the equipment of this zone")):
        """Every zone over time: sensor, EnergyPlus alone, prediction and difference, each with its state. Scores cover all minutes, by mode."""
        doc = forecast_of(forecast_id)
        try:
            got = comparison.build("replay", doc["graph"], doc["bindings"], store.steps(str(forecast_id)), known_for(doc), origin=doc["origin"], tz=doc["tz"], first=first, limit=limit, zone=zone)
        except KeyError as exc:
            raise fail(404, "not found", str(exc).strip("'\"")) from exc
        return {"id": str(forecast_id), "model": doc["model"], "claim": doc["claim"], **got}

    @app.get("/api/forecasts/{forecast_id}/geometry", tags=["forecast"])
    def forecast_geometry(forecast_id: uuid.UUID):
        """The shape of the model that made this forecast, also when another model is active now."""
        doc = forecast_of(forecast_id)
        return {"selector": f"forecast:{forecast_id}", "version_id": doc["model"].get("version_id"), "sha256": doc["model"]["sha256"], **drawn(store.file(doc["files"]["model.idf"]).decode("utf-8"), adapter.root)}

    @app.get("/api/forecasts/{forecast_id}/series", tags=["forecast"])
    def forecast_series(forecast_id: uuid.UUID, point: str = Query(max_length=200)):
        """What was predicted, what was measured afterwards, and a band of twice the usual error as it was known at each decision time."""
        doc = forecast_of(forecast_id)
        if point not in doc["targets"]:
            raise fail(404, "not found", f"{point} was not predicted; the points are {', '.join(doc['targets'])}")
        binding = next(b for b in doc["bindings"] if b["point"] == point)
        records = store.steps(str(forecast_id))
        return {"forecast_id": str(forecast_id), "point": point, "unit": binding["twin_unit"], "claim": doc["claim"], "claim_condition": doc.get("claim_condition"), "availability": doc.get("availability"), "origin": doc["origin"], "binding": binding, "rows": [r for r in series(records, known_for(doc), point) if r["status"] != "lead-in"]}

    @app.get("/api/forecasts/{forecast_id}/commands", tags=["forecast"])
    def forecast_commands(forecast_id: uuid.UUID):
        """Each change of a command: what was asked for, what the model was given, and what the actuator held."""
        doc, out, last = forecast_of(forecast_id), [], {}
        for r in store.steps(str(forecast_id)):
            for name, c in r["commands"].items():
                state = (c["requested"], c["used"], r["applied"].get(name), c["rule"])
                if last.get(name) != state:
                    last[name] = state
                    out.append({"k": r["k"], "issue_at": r["issue_at"], "twin": name, "requested": c["requested"], "used": c["used"], "actuator": r["applied"].get(name), "rule": c["rule"]})
        return {"forecast_id": str(forecast_id), "changes": out, "measured_feedback": [b["point"] for b in doc["bindings"] if b["kind"] == "feedback"]}

    @app.get("/api/forecasts/{forecast_id}/steps/{k}", tags=["forecast"])
    def forecast_step(forecast_id: uuid.UUID, k: int):
        """The stored evidence of one minute: every input with its event and arrival time, and the hash that ties it to the minute before."""
        forecast_of(forecast_id)
        rows = store.steps(str(forecast_id), k, 1) if 0 <= k <= 10_000_000 else []
        if not rows or rows[0]["k"] != k:
            raise fail(404, "not found", "no such step")
        return rows[0]

    @app.post("/api/forecasts/{forecast_id}/resume", tags=["forecast"], status_code=202, dependencies=[may_run])
    def resume_forecast(forecast_id: uuid.UUID):
        """Go on after an interruption. The stored steps are simulated again with their stored inputs and must give the same values."""
        forecast_of(forecast_id)
        return go_on(str(forecast_id))

    @app.delete("/api/forecasts/{forecast_id}", tags=["forecast"], dependencies=[may_run])
    def cancel_forecast(forecast_id: uuid.UUID):
        """Stop. The stored steps stay."""
        forecast_of(forecast_id)
        key = str(forecast_id)
        with starting:
            if now := settle(key):
                try:
                    store.ask_cancel(key, now[0])
                    lab.cancel(now[0])
                except (Stale, KeyError):  # it ended in this moment
                    pass
            with repo._transaction():
                if store.get(key)["state"] == "interrupted" and not store.attempt(key):  # nothing runs, and the same start sent again must not begin it
                    store.update(key, state="cancelled", error=None)
        return shown(store.get(key))
