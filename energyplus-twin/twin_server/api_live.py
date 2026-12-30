"""Routes of the live predictions (live.py). Readings come in; nothing goes to a building."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, Query
from pydantic import Field

from . import comparison, forecast, inbox, live
from .api_models import VERSION, resolver
from .body import RequestBody


SETUP = "Predictions of an earlier model, weather file, list of points or options, from other_setups. Without it those of now"


class LiveBody(RequestBody):
    version: str = Field("active", max_length=80, description=VERSION + ". This model stays in use until somebody starts again, also when another one is published")
    header: Optional[dict[str, Any]] = Field(None, description="Points as in the first line of a trace, see FORECAST.md. Without it: zone_temp, outdoor_temp and the commands of the little house")
    lead_in_minutes: Optional[int] = Field(None, ge=1, le=forecast.MAX_LEAD_IN)
    weather_max_age_s: Optional[float] = Field(None, gt=0, le=86400)
    correction_minutes: Optional[float] = Field(None, ge=0, le=1440)
    by: str = Field("", max_length=80)


class StopBody(RequestBody):
    by: str = Field("", max_length=80)


class ReadingsBody(RequestBody):
    readings: list[dict[str, Any]] = Field(max_length=inbox.MAX_POLL_ROWS, description="{point, value, event} each; event with UTC offset. quality, revision, unit and receipt as in a trace")
    sent_at: Optional[str] = Field(None, max_length=40, description="The clock of the sender, to see whether it runs ahead")


def folder(run_db: Path | None) -> Path | None:
    named = os.environ.get("TWIN_LIVE_DIR", "").strip()
    return Path(named).resolve() if named else run_db.parent / "live" if run_db else None


def add_routes(app: FastAPI, adapter: Any, run_db: Path | None, fail: Any, may_run: Any, may_control: Any) -> live.Live:
    able, pick = hasattr(adapter, "prepare"), resolver(fail)
    service = live.Live(adapter, folder(run_db) if able else None)
    app.state.live = service
    comparison.stale()  # a setting that can not be used is told at the start

    @app.get("/api/live", tags=["live"])
    def live_state():
        """What the live prediction does now, with every clock apart: arrival, decision, target and comparison."""
        return {**service.status(), "score": service.score()}

    @app.get("/api/live/trend", tags=["live"])
    def live_trend(point: str = Query("zone_temp", max_length=200), minutes: int = Query(180, ge=1, le=4320), setup: Optional[str] = Query(None, max_length=40, description=SETUP)):
        """Each prediction as it was stored, and the reading that counts for it now. error is measured minus predicted; not_scored says why a minute is not in the score."""
        try:
            return {"point": point, "sign": "measured minus predicted", "setup": setup or service.setup, "policy": service.policy(), "rows": service.trend(point, minutes, setup)}
        except KeyError as exc:
            raise fail(404, "not found", str(exc).strip("'\"")) from exc

    @app.get("/api/live/zones", tags=["live"])
    def live_zones(minutes: int = Query(180, ge=2, le=1440), zone: Optional[str] = Query(None, max_length=200, description="Also the commands and the equipment of this zone"), setup: Optional[str] = Query(None, max_length=40, description=SETUP)):
        """Every zone over the last minutes: sensor, EnergyPlus alone, prediction as it was stored, and difference. Same form as of a replay."""
        try:
            got = service.comparison(minutes, setup)
        except KeyError as exc:
            raise fail(404, "not found", str(exc).strip("'\"")) from exc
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
            service.start(snap.text, snap.weather_bytes(adapter), snap.identity(), body.header, {k: getattr(body, k) for k in ("lead_in_minutes", "weather_max_age_s", "correction_minutes")}, body.by)
        except (ValueError, TypeError, AttributeError) as exc:
            raise fail(422, "invalid", str(exc)) from exc
        return service.status()

    @app.post("/api/live/stop", tags=["live"], dependencies=[may_run])
    def live_stop(body: StopBody):
        service.switch_off(body.by)
        return service.status()

    @app.post("/api/live/readings", tags=["live"], status_code=202, dependencies=[may_control])
    def live_readings(body: ReadingsBody):
        """Take readings in. They are on disk when the answer comes, and the same reading twice counts once."""
        try:
            got = service.push(body.readings, body.sent_at)
        except live.Off as exc:
            raise fail(409, "conflict", "live predictions are switched off; POST /api/live/start first") from exc
        except inbox.Overfull as exc:
            raise fail(507, "storage full", str(exc)) from exc
        except (ValueError, inbox.SourceFailed) as exc:
            raise fail(422, "invalid", str(exc)) from exc
        now = service.last
        return {**got, "live": {"state": service.state, "text": service.text, "target": now.get("target"), "predictions": now.get("predictions")}}

    return service
