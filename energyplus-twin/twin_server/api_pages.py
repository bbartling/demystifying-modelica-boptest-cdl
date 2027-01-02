"""Routes for the two small pages: everything they draw, ready made. create_app() in api.py adds them."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Literal

from fastapi import FastAPI, Query, Response
from fastapi.responses import JSONResponse
from pydantic import Field

from . import forecast, idf, model, model_workspace, pages
from .body import RequestBody

Season = Literal["winter", "summer"]


class DayBody(RequestBody):
    rooms: dict[str, list[float]] = Field({}, max_length=500, description='Another thermostat for this day only, by room: {"room": [heat to, cool to]} in °C. Empty: the day of the model as it is')


@lru_cache(maxsize=4)
def _read(text: str, root: Path) -> idf.Model:
    return idf.Model(text, idf.schema(root))


@lru_cache(maxsize=4)
def _building(text: str, root: Path, sha256: str, called: str) -> dict[str, Any]:
    m = _read(text, root)
    site, named = m.one("Site:Location"), m.one("Building")
    own = named.get(0).strip() if named else ""
    return pages.building(m, pages.title(called if own.casefold() in pages.NAMELESS else own), {"latitude": site and idf.number(site.get(1)), "longitude": site and idf.number(site.get(2))}, sha256)


@lru_cache(maxsize=4)
def _inputs(text: str, root: Path, version: str, epw: bytes, name: str) -> dict[str, Any]:
    return pages.inputs(_read(text, root), text, version, epw, name)


def add_routes(app: FastAPI, adapter: Any, revisions: Any, repo: Any, folder: Path | None, fail: Any, may_run: Any, start: Callable[[dict], str], stop: Callable[[str], Any], forget: Callable[[str], None]) -> pages.Days:
    days = pages.Days(folder, start, repo.run, repo.samples, stop, forget)

    def active() -> Any:
        if not hasattr(adapter, "prepare"):
            raise fail(501, "not supported", "this engine does not read EnergyPlus models")
        return model_workspace.resolve("active")

    def made(work: Callable[[], Any]) -> Any:
        try:
            return work()
        except (ValueError, OverflowError) as exc:
            raise fail(422, "invalid", str(exc)) from exc

    def result(snap: Any) -> dict[str, Any]:
        return pages.bills(model_workspace.score_of(snap, adapter), model.calibration(), revisions.imported)

    def weather_name(snap: Any) -> str:
        if snap.weather is None:
            return model.calibration()["model"]["weather_file"]
        return next((i["weather_file"] for i in revisions.imports() if i.get("weather_file") and snap.sha256 in (i.get("sha256"), (i.get("conversion") or {}).get("sha256"))), "")

    def shape(snap: Any) -> dict[str, Any]:
        called = next((i.get("title") for i in revisions.imports() if snap.sha256 in (i.get("sha256"), (i.get("conversion") or {}).get("sha256"), *(f["sha256"] for f in (i.get("derived_files") or {}).values()))), None)
        return made(lambda: _building(snap.text, adapter.root, snap.sha256, called or "Building"))

    def answer_day(season: str, rooms: dict[str, list[float]], begin: bool) -> Response:
        snap = active()
        wanted = made(lambda: pages.commands(_read(snap.text, adapter.root), rooms))
        day = pages.seasons(_read(snap.text, adapter.root))[season]
        key = days.key(f"{season} {day}", snap.sha256, snap.weather_sha256, wanted)
        found = days.get(key)
        if found:
            return Response(found, media_type="application/json", headers={"Content-Encoding": "gzip", "Cache-Control": "no-store"})
        if not begin:
            raise fail(404, "not found", "this day was not simulated yet; POST asks for it")
        state = days.ask(season, key, wanted, day)
        if "error" in state:
            raise fail(500, "the day could not be simulated", state["error"])
        return JSONResponse(state, 202)

    @app.get("/api/pages/building", tags=["pages"])
    def page_building():
        """Shape, rooms, air and water of the active model, as the 3D view and the HVAC schematic draw them, and the two days that can be simulated."""
        snap = active()
        return JSONResponse({**shape(snap), "days": {k: d.isoformat() for k, d in pages.seasons(_read(snap.text, adapter.root)).items()}})

    @app.get("/api/pages/inputs", tags=["pages"])
    def page_inputs():
        """Energy inputs, heat transfer methods, constructions and weather of the active model, to be read. Change them with the routes of the model."""
        snap = active()
        return JSONResponse(made(lambda: _inputs(snap.text, adapter.root, adapter.engine_version, snap.weather_bytes(adapter), weather_name(snap))))

    @app.get("/api/pages/zone/{zone_id}", tags=["pages"])
    def page_zone(zone_id: str):
        """How one zone of the active model is set up: size, loads, walls and what is behind them, its equipment, and its objects of the IDF. zone_id as in /api/pages/building."""
        snap = active()
        try:
            return JSONResponse(pages.zone(_read(snap.text, adapter.root), zone_id))
        except ValueError as exc:
            raise fail(404, "not found", str(exc)) from exc

    @app.get("/api/pages/guideline14", tags=["pages"])
    def page_bills():
        """Bills and model month by month with the two Guideline 14 numbers. state none: this model was not compared with bills here."""
        return result(active())

    @app.get("/api/pages/day/{season}", tags=["pages"])
    def page_day(season: Season):
        """One simulated day of the active model, a value every ten minutes. 404 until somebody asked for it."""
        return answer_day(season, {}, False)

    @app.post("/api/pages/day/{season}", tags=["pages"], dependencies=[may_run])
    def ask_day(season: Season, body: DayBody):
        """The day, simulated first if need be: 202 with its progress until it is there. Ask again with the same body."""
        return answer_day(season, body.rooms, True)

    @app.get("/api/pages/building-file", tags=["pages"])
    def building_file(step_minutes: int = Query(pages.EDGE_STEP_MIN, ge=1, le=30, description="Of EnergyPlus beside the building: 1, 2, 3, 5, 10, 15, 20 or 30. Relays and readings do not wait for it")):
        """The building file for an edge device: shape, schematic, points, the header of the live link and the Guideline 14 result of the active model. It holds no IDF and no weather file."""
        if step_minutes not in forecast.STEPS:
            raise fail(422, "invalid", f"step_minutes must be one of {', '.join(map(str, forecast.STEPS))}")
        snap = active()
        page = shape(snap)
        doc = made(lambda: pages.package(_read(snap.text, adapter.root), page, snap.weather_sha256, result(snap), step_minutes, pages.site_of(folder.parent) if folder else ""))
        return Response(json.dumps(doc, separators=(",", ":")), media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{doc["id"]}.building.json"', "Cache-Control": "no-store"})

    return days
