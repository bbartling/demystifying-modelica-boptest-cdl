"""Routes for traces of recorded data and for one-minute forecasts. Everything here reads recordings; nothing is sent to a building."""
from __future__ import annotations

import datetime as dt
import hashlib
import math
import threading
import uuid
from functools import lru_cache
from typing import Any, Literal, Optional

from fastapi import FastAPI, Header, Query
from pydantic import Field

from . import experiments, forecast, graph, idf, model_workspace, telemetry
from .api_models import VERSION, resolver
from .body import RequestBody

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
    correction_minutes: float = Field(5.0, ge=0, le=1440, description="How fast the correction follows the newest difference. It is no parameter of the building")
    targets: Optional[list[str]] = Field(None, max_length=60)


def series(records: list[dict[str, Any]], known: telemetry.Known, name: str) -> list[dict[str, Any]]:
    """One point over time. The band comes from the errors that were known at each decision time, so it does not look ahead either."""
    out, waiting, errors = [], [], []
    truth = forecast.measured(records, known, name)
    for r, y in zip(records, truth):
        p, target = r["predictions"].get(name) or {}, dt.datetime.fromisoformat(r["target"])
        issue = dt.datetime.fromisoformat(r["issue_at"])
        while waiting and waiting[0][0] <= issue:
            errors.append(waiting.pop(0)[1])
        recent = errors[-BAND_WINDOW:]
        band = round(2 * math.sqrt(sum(e * e for e in recent) / len(recent)), 4) if len(recent) >= BAND_LEAST else None
        value = p.get("value")
        row = known.newest(name, target, target - forecast.STEP)
        why = None
        if y is None:
            bad = [e for e in known.order.get(name, ()) if target - forecast.STEP < e <= target] if name in known.order else []
            why = known.at(name, bad[-1])["why"] if bad else "no reading in this minute"
        out.append({"k": r["k"], "target": r["target"], "status": r["status"], "predicted": value, "simulated": p.get("simulated"), "measured": y, "last_known": p.get("last"), "band": band, "gap": why,
                    "outside": None if band is None or y is None or value is None else abs(value - y) > band})
        if y is not None and value is not None and r["status"] == "issued":
            waiting.append((row["receipt"], value - y))
            waiting.sort(key=lambda w: w[0])
    return out


def add_routes(app: FastAPI, adapter: Any, repo: Any, lab: experiments.Lab, fail: Any, may_run: Any, may_propose: Any) -> None:
    store = forecast.Store(repo)
    pick = resolver(fail)
    able = hasattr(adapter, "prepare")
    jobs: dict[str, str] = {}
    cancelled: set[str] = set()
    starting = threading.Lock()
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
        return store.add_trace(body.text, {"name": body.name or head.get("title") or "", "origin": head["origin"], "tz": source.header.tz, "readings": source.count, "refused": len(source.refused), "refused_first": source.refused[:20], "notes": notes,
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
    def work(key: str) -> Any:
        def job(_doc: dict, stop: Any, progress: Any) -> dict:
            doc = store.update(key, state="running", error=None)
            try:
                text = store.file(doc["files"]["model.idf"]).decode()
                epw = store.file(doc["files"]["weather.epw"])
                source = source_of(store.trace(doc["trace_id"])[1])
                run = forecast.Forecaster(adapter, text, epw, source, doc["config"])
                result = run.run(lambda k, record, chain, ms: store.keep(key, k, record, chain, ms), stop, store.steps(key), lambda done, total: progress(done, total))
                records = store.steps(key)
                result["score"] = forecast.score(records, known_for(doc), doc["targets"], run.known.units, source.header.doc.get("occupied"))
                store.update(key, state="done", result=result)
                return {"forecast_id": key}
            except forecast.Interrupted:
                store.update(key, state="cancelled" if key in cancelled else "interrupted", error=None if key in cancelled else "the server stopped; POST /api/forecasts/{forecast_id}/resume continues it")
                raise
            except Exception as exc:
                store.update(key, state="failed", error=str(exc)[:600])
                raise
            finally:
                jobs.pop(key, None)
        return job

    def submit(doc: dict) -> dict:
        try:
            jobs[doc["forecast_id"]] = lab.submit({"kind": "forecast", "title": doc["title"], "forecast_id": doc["forecast_id"], "model_sha256": doc["model"]["sha256"], "total": doc["steps"]}, work(doc["forecast_id"]))["id"]
        except experiments.Full as exc:
            store.update(doc["forecast_id"], state="interrupted", error=f"{exc}; resume it later")
            raise fail(429, "busy", str(exc)) from exc
        return shown(doc)

    def go_on(key: str, repeated: bool = False) -> dict:
        """Put a stopped forecast back into the queue, once, also when two requests ask for it at the same time."""
        with starting:
            doc = store.get(key)
            if doc["state"] in ("done", "queued", "running"):
                if repeated:
                    return shown(doc)
                raise fail(409, "conflict", f"this forecast is {doc['state']}")
            if doc["engine"] != adapter.build():
                raise fail(409, "conflict", "EnergyPlus is another build than the one that started this forecast")
            cancelled.discard(key)
            return submit(store.update(key, state="queued", error=None))

    def shown(doc: dict) -> dict:
        return {k: v for k, v in doc.items() if k != "graph"} | {"steps_stored": store.count(doc["forecast_id"])}

    @app.post("/api/forecasts", tags=["forecast"], status_code=202, dependencies=[may_run])
    def start_forecast(body: ForecastBody, key: Optional[str] = key_header):
        """Replay a trace minute by minute. At each minute the reading of the next one is predicted and stored before it is looked at."""
        if not able:
            raise fail(501, "not supported", "this engine can not forecast")
        text = body.model_dump_json()
        if old := repo.replay("forecasts", key, text):
            doc = forecast_of(old["forecast_id"])
            if doc["state"] == "interrupted" and not store.count(doc["forecast_id"]):  # it was accepted but never got a place in the queue
                return go_on(doc["forecast_id"], repeated=True)
            return shown(doc)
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
        doc = store.add({"title": body.title or trace["name"], "trace_id": str(body.trace_id), "trace_sha256": trace["file_sha256"], "tz": trace.get("tz"), "origin": trace["origin"], "claim": mode["claim"], "claim_text": mode["text"], "config": cfg, "model": snap.identity(), "reference_score": model_workspace.score_of(snap, adapter),
                         "engine": adapter.build(), "begin": planned["begin"], "first_issue_at": planned["first"], "last_target": planned["last_target"], "utc_offset_h": planned["utc_offset_h"],
                         "steps": round((dt.datetime.fromisoformat(planned["first"]) - dt.datetime.fromisoformat(planned["begin"])).total_seconds() / 60) + cfg["intervals"],
                         "time_basis": "decision and target times are UTC; EnergyPlus runs in local standard time; a value is the state at the end of its minute", "fixed_weather": forecast.FIXED if cfg["weather"] != "weather_file" else {},
                         "assumed": planned["assumed"], "targets": planned["targets"], "bindings": planned["bindings"], "graph": planned["graph"]}, {"model.idf": snap.text.encode(), "weather.epw": epw})
        repo.remember("forecasts", key, text, {"forecast_id": doc["forecast_id"]})
        return submit(doc)

    @app.get("/api/forecasts", tags=["forecast"])
    def list_forecasts():
        keep = ("forecast_id", "created_at", "title", "state", "error", "claim", "origin", "trace_id", "tz", "first_issue_at", "last_target", "model", "reference_score", "targets", "steps")
        return {"forecasts": [{k: d.get(k) for k in keep} | {"steps_stored": store.count(d["forecast_id"])} for d in store.all()]}

    @app.get("/api/forecasts/{forecast_id}", tags=["forecast"])
    def read_forecast(forecast_id: uuid.UUID):
        return shown(forecast_of(forecast_id))

    @app.get("/api/forecasts/{forecast_id}/graph", tags=["forecast"])
    def forecast_graph(forecast_id: uuid.UUID):
        """Zones, equipment and air connections of the model that made this forecast, also when another model is active now."""
        doc = forecast_of(forecast_id)
        return {"model": doc["model"], **doc["graph"], "bindings": doc["bindings"]}

    @app.get("/api/forecasts/{forecast_id}/series", tags=["forecast"])
    def forecast_series(forecast_id: uuid.UUID, point: str = Query(max_length=200)):
        """What was predicted, what was measured afterwards, and a band of twice the usual error as it was known at each decision time."""
        doc = forecast_of(forecast_id)
        if point not in doc["targets"]:
            raise fail(404, "not found", f"{point} was not predicted; the points are {', '.join(doc['targets'])}")
        binding = next(b for b in doc["bindings"] if b["point"] == point)
        records = store.steps(str(forecast_id))
        return {"forecast_id": str(forecast_id), "point": point, "unit": binding["twin_unit"], "claim": doc["claim"], "origin": doc["origin"], "binding": binding, "rows": [r for r in series(records, known_for(doc), point) if r["status"] != "lead-in"]}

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
        doc = forecast_of(forecast_id)
        key = str(forecast_id)
        if job := jobs.get(key):
            cancelled.add(key)
            lab.cancel(job)
            if doc["state"] == "queued":
                jobs.pop(key, None)
                store.update(key, state="cancelled")
        elif doc["state"] == "interrupted":  # nothing runs, and the same start sent again must not begin it
            store.update(key, state="cancelled", error=None)
        return shown(store.get(key))
