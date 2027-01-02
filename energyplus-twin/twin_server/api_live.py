"""Routes of the live predictions (live.py). Readings come in; nothing goes to a building."""
from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import FastAPI, Query
from pydantic import Field

from . import ahead, comparison, forecast, horizon, inbox, live, live_storage, retention
from .api_models import VERSION, resolver
from .body import RequestBody


SETUP = "Predictions of an earlier model, weather file, list of points or options, from other_setups. Without it those of now"


class LiveBody(RequestBody):
    version: str = Field("active", max_length=80, description=VERSION + ". This model stays in use until somebody starts again, also when another one is published")
    header: Optional[dict[str, Any]] = Field(None, description="Points as in the first line of a trace, see FORECAST.md. Without it: zone_temp, outdoor_temp and the commands of the little house")
    lead_in_minutes: Optional[int] = Field(None, ge=1, le=forecast.MAX_LEAD_IN)
    step_minutes: Optional[int] = Field(None, ge=1, le=30, description="One step of EnergyPlus and one prediction every so many minutes: 1, 2, 3, 5, 10, 15, 20 or 30. Without it the step_minutes of the header, which is 10 in a building file, or 1. A large building needs longer steps. Relays and readings do not wait for it")
    weather_max_age_s: Optional[float] = Field(None, gt=0, le=86400)
    correction_minutes: Optional[float] = Field(None, ge=0, le=1440, description="Only for correction 'recent'")
    correction: Optional[Literal["recent", "learned-v1"]] = Field(None, description="How predictions lean on the readings; learned-v1 when nothing is said")
    by: str = Field("", max_length=80)
    replaces: Optional[str] = Field(None, max_length=80, description="The session that may be replaced, from GET /api/live. Empty text: only start when nothing runs. Without it whatever runs is replaced")
    exclusive: bool = Field(False, description="Only readings that name the session of this start are taken. For made readings, so that they never mix with measured ones")


SESSION = "The session of GET /api/live. With another one running the answer is 409 and nothing changes"


class PlannedCommand(RequestBody):
    at: str = Field(max_length=40, description="Time with UTC offset")
    twin: str = Field(max_length=200)
    value: Optional[float] = Field(None, allow_inf_nan=False, description="null: given back to the model")


class Setpoints(RequestBody):
    at: str = Field(max_length=40)
    heat: float = Field(ge=5, le=30)
    cool: float = Field(ge=15, le=40)


class ThermostatPlan(RequestBody):
    point: str = Field(max_length=200)
    band: float = Field(0.5, gt=0, le=5)
    setpoints: list[Setpoints] = Field(min_length=1, max_length=200)


class AheadBody(RequestBody):
    minutes: int = Field(240, ge=1, le=horizon.MOST_AHEAD)
    weather: Literal["yesterday", "persistence"] = "yesterday"
    plan: Optional[list[PlannedCommand]] = Field(None, max_length=2000, description="Setpoints that the controller will ask for. They are only assumed; nothing is sent")
    thermostat: Optional[ThermostatPlan] = Field(None, description="Only for the bundled house: the unit goes on and off by the predicted temperature")
    repeat_minutes: int = Field(0, ge=0, le=1440, description="Look again so often while live predictions run; 0: once")


class StopBody(RequestBody):
    by: str = Field("", max_length=80)
    session: Optional[str] = Field(None, max_length=80, description=SESSION)


class ReadingsBody(RequestBody):
    readings: list[dict[str, Any]] = Field(max_length=inbox.MAX_POLL_ROWS, description="{point, value, event} each; event with UTC offset. quality, revision, unit and receipt as in a trace")
    sent_at: Optional[str] = Field(None, max_length=40, description="The clock of the sender, to see whether it runs ahead")
    session: Optional[str] = Field(None, max_length=80, description=SESSION)
    sender: Optional[str] = Field(None, max_length=80, description="A name that the sender gives itself, always the same one. GET /api/live says by point who sent its readings of the last 15 minutes")
    building: Optional[str] = Field(None, max_length=120, description="Of which building they are, as in the link of its building file. A link that names its building refuses readings that do not name the same one")


class LivePolicyBody(RequestBody):
    expected_version: int = Field(ge=0, description="The version that GET showed, so that nobody overwrites what they did not see")
    budget_mb: Optional[int] = Field(live_storage.DEFAULT["budget_mb"], ge=10, le=100_000_000, description="All files of the live predictions together. Predictions pause there. null: only the free disk counts")
    warn_share: float = Field(live_storage.DEFAULT["warn_share"], gt=0, lt=1, description="Of the budget, for a warning")
    pause_free_mb: int = Field(live_storage.DEFAULT["pause_free_mb"], ge=200, le=100_000_000, description="Predictions pause when less is free on the disk")
    warn_free_mb: int = Field(live_storage.DEFAULT["warn_free_mb"], ge=200, le=100_000_000)
    keep: Literal["everything", "recent"] = "everything"
    older_than_days: Optional[int] = Field(None, ge=2, le=36500, description="With recent: a plan may list segments whose last minute is older. Nothing is deleted without a plan and its confirmation")


class LiveExportBody(RequestBody):
    segments: list[uuid.UUID] = Field(min_length=1, max_length=live_storage.MOST_IN_ONE)


class CopyBody(RequestBody):
    where: str = Field(min_length=3, max_length=200, description="Where the second copy lies, in words: 'USB disk in the office'. Kept in the receipt")


class LiveApplyBody(RequestBody):
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirm: str = Field(max_length=100, description="The text that the plan gives as confirm")


def folder(run_db: Path | None) -> Path | None:
    named = os.environ.get("TWIN_LIVE_DIR", "").strip()
    return Path(named).resolve() if named else run_db.parent / "live" if run_db else None


def add_routes(app: FastAPI, adapter: Any, run_db: Path | None, fail: Any, may_run: Any, may_control: Any, may_propose: Any, may_reset: Any) -> live.Live:
    able, pick = hasattr(adapter, "prepare"), resolver(fail)
    service = live.Live(adapter, folder(run_db) if able else None)
    app.state.live = service
    looks = app.state.ahead = ahead.LookAhead(service)
    comparison.stale()  # a setting that can not be used is told at the start

    @app.get("/api/live", tags=["live"])
    def live_state(score_minutes: int = Query(live.SEGMENT_MINUTES, ge=1, le=live.SEGMENT_MINUTES, description="The score is over so many minutes")):
        """What the live prediction does now, with every clock apart: arrival, decision, target and comparison."""
        return {**service.status(), "score": service.score(score_minutes)}

    @app.get("/api/live/trend", tags=["live"])
    def live_trend(point: str = Query("zone_temp", max_length=200), minutes: int = Query(180, ge=1, le=4320), setup: Optional[str] = Query(None, max_length=40, description=SETUP)):
        """Each prediction as it was stored, and the reading that counts for it now. error is measured minus predicted; not_scored says why a minute is not in the score.
        session is the one that runs now, or null. Without setup the rows are of its configuration; with setup they are history and belong to no session."""
        try:
            now = service.shown()  # read once: the rows belong to this session, also when another one begins meanwhile
            return {"point": point, "sign": "measured minus predicted", "session": now["session"], "setup": setup or now["setup"], "policy": service.policy(), "rows": service.trend(point, minutes, setup or now["setup"])}
        except KeyError as exc:
            raise fail(404, "not found", str(exc).strip("'\"")) from exc

    @app.get("/api/live/latest", tags=["live"])
    def live_latest():
        """The newest reading of every point of the link: sensors, what a controller asked for, and what a relay or valve reports. simulated is EnergyPlus alone. Nothing is filled in."""
        try:
            return service.latest()
        except live.Off as exc:
            raise fail(409, "conflict", "there is no live prediction; POST /api/live/start first") from exc

    @app.get("/api/live/zones", tags=["live"])
    def live_zones(minutes: int = Query(180, ge=2, le=1440), zone: Optional[str] = Query(None, max_length=200, description="Also the commands and the equipment of this zone"), setup: Optional[str] = Query(None, max_length=40, description=SETUP)):
        """Every zone over the last minutes: sensor, EnergyPlus alone, prediction as it was stored, and difference. Same form as of a replay."""
        try:
            got = service.comparison(minutes, setup)
        except KeyError as exc:
            raise fail(404, "not found", str(exc).strip("'\"")) from exc
        except live.InputLost as exc:
            raise fail(409, "conflict", str(exc)) from exc
        except live.Off as exc:
            raise fail(409, "conflict", "there is no live prediction; POST /api/live/start first") from exc
        try:
            doc = comparison.build("live", got.pop("built"), got.pop("bindings"), got.pop("records"), got.pop("known"), limit=minutes, zone=zone, **got)
        except KeyError as exc:
            raise fail(404, "not found", str(exc).strip("'\"")) from exc
        return {"id": "live", "claim": "causal", **doc}

    @app.post("/api/live/start", tags=["live"], dependencies=[may_run])
    def live_start(body: LiveBody):
        """Follow a building from now on. Refused without a change when the model can not follow these points."""
        if not able:
            raise fail(501, "not supported", "this engine can not follow a building")
        snap = pick(body.version)
        try:
            return service.start(snap.text, snap.weather_bytes(adapter), snap.identity(), body.header, {k: getattr(body, k) for k in ("lead_in_minutes", "step_minutes", "weather_max_age_s", "correction_minutes", "correction")}, body.by, body.replaces, body.exclusive)
        except live.OtherSession as exc:
            raise fail(409, "conflict", str(exc)) from exc
        except (ValueError, TypeError, AttributeError) as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.get("/api/live/ahead", tags=["live"])
    def live_ahead():
        """The newest look ahead with what it assumed, and by horizon how the earlier ones compare with the last reading."""
        return looks.status()

    @app.post("/api/live/ahead", tags=["live"], status_code=202, dependencies=[may_run])
    def live_look_ahead(body: AheadBody):
        """Predict the coming hours from the readings that have arrived. Assumed weather and commands are named in the answer. Nothing is commanded."""
        if body.plan and body.thermostat:
            raise fail(422, "invalid", "give a plan or a thermostat, not both")
        commands = body.thermostat.model_dump() if body.thermostat else [c.model_dump() for c in body.plan] if body.plan else "held"
        try:
            looks.start(body.minutes, body.weather, commands, body.repeat_minutes)
        except live.Off as exc:
            raise fail(409, "conflict", "live predictions are switched off; POST /api/live/start first") from exc
        except (ahead.Busy, live.InputLost) as exc:
            raise fail(409, "conflict", str(exc)) from exc
        except (ValueError, KeyError) as exc:
            raise fail(422, "invalid", str(exc).strip("'\"")) from exc
        return looks.status()

    @app.post("/api/live/stop", tags=["live"], dependencies=[may_run])
    def live_stop(body: StopBody):
        try:
            return service.switch_off(body.by, body.session)
        except live.OtherSession as exc:
            raise fail(409, "conflict", str(exc)) from exc

    @app.post("/api/live/segment/close", tags=["live"], dependencies=[may_run])
    def live_close():
        """End the running segment now, so that it can be archived earlier. The next one begins by itself. A segment ends after a day anyway."""
        try:
            return service.close_segment()
        except live.Off as exc:
            raise fail(409, "conflict", "no segment is running") from exc

    @app.post("/api/live/readings", tags=["live"], status_code=202, dependencies=[may_control])
    def live_readings(body: ReadingsBody):
        """Take readings in. They are on disk when the answer comes, and the same reading twice counts once."""
        try:
            got = service.push(body.readings, body.sent_at, body.session, body.sender, body.building)
        except live.OtherSession as exc:
            raise fail(409, "conflict", str(exc)) from exc
        except live.Off as exc:
            raise fail(409, "conflict", "live predictions are switched off; POST /api/live/start first") from exc
        except (inbox.Overfull, live_storage.Full) as exc:
            raise fail(507, "storage full", str(exc)) from exc
        except (ValueError, inbox.SourceFailed) as exc:
            raise fail(422, "invalid", str(exc)) from exc
        now = service.last
        return {**got, "live": {"state": service.state, "text": service.text, "target": now.get("target"), "predictions": now.get("predictions")}}

    # --- room ------------------------------------------------------------------------------------
    room = service.room

    def told(work: Any) -> Any:
        try:
            return work()
        except KeyError as exc:
            raise fail(404, "not found", str(exc.args[0])) from exc
        except (retention.Refused, retention.Damaged) as exc:
            raise fail(409, "conflict", str(exc)) from exc
        except (forecast.Overfull, retention.Partly) as exc:
            raise fail(507, "storage full" if isinstance(exc, forecast.Overfull) else "stopped", str(exc)) from exc
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.get("/api/live/storage", tags=["live"])
    def live_storage_report():
        """How much the live predictions take, their budget, the free disk, the growth a day and when it ends. level is ok, warning or paused."""
        return room.report()

    @app.get("/api/live/storage/segments", tags=["live"])
    def live_segments(before: Optional[str] = Query(None, max_length=40, description="`before` of the page before this one"), limit: int = Query(50, ge=1, le=live_storage.MOST_LISTED)):
        """Stored segments, newest first, a page at a time."""
        return told(lambda: room.segments(before, limit))

    @app.put("/api/live/storage/policy", tags=["live"])
    def live_policy(body: LivePolicyBody, caller: Any = may_reset):
        """Store a new version of the budget and of what a plan may list. It deletes nothing itself."""
        values = body.model_dump(exclude={"expected_version"})
        return told(lambda: room.set_policy(body.expected_version, caller.name if caller else "no token", **values))

    @app.post("/api/live/storage/export", tags=["live"], status_code=201, dependencies=[may_propose])
    def live_export(body: LiveExportBody):
        """Write finished segments with their readings, model and weather to one archive and read it again. Nothing is deleted."""
        return told(lambda: room.export([str(s) for s in body.segments]))

    @app.post("/api/live/storage/archives/{archive_id}/verify", tags=["live"], dependencies=[may_propose])
    def live_verify(archive_id: uuid.UUID):
        """Read an archive again: every byte, every row and every chain."""
        return told(lambda: room.verify_archive(str(archive_id)))

    @app.post("/api/live/storage/archives/{archive_id}/copy", tags=["live"], status_code=201)
    def live_copy(archive_id: uuid.UUID, body: CopyBody, caller: Any = may_propose):
        """Copy an archive to TWIN_ARCHIVE_COPY_DIR on another disk, read it there, and restore it into a new folder for a test. Without this a plan lists nothing."""
        return told(lambda: room.copy_archive(str(archive_id), body.where, caller.name if caller else "no token"))

    @app.post("/api/live/storage/cleanup/plan", tags=["live"], dependencies=[may_propose])
    def live_plan():
        """A dry run: exactly what would go, what stays and why, and the hash that apply needs. Archives are read again for it."""
        return told(room.plan)

    @app.post("/api/live/storage/cleanup/apply", tags=["live"])
    def live_apply(body: LiveApplyBody, caller: Any = may_reset):
        """Delete what the plan with this hash lists. Refused when anything changed or an archive does not hold it."""
        return told(lambda: room.apply(body.plan_hash, body.confirm, caller.name if caller else "no token"))

    return service
