"""HTTP API of the lean twin server. Same paths as ../openapi.yaml; /docs shows them in the browser.

  uvicorn twin_server.api:app --port 5010      (from labs/tutorial14)
"""
from __future__ import annotations

import json
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal, Optional

from . import catalog

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import model
from .eplus_adapter import EnergyPlusAdapter
from . import control_run
from .runner import DAY_S, Busy, Runner
from .store import Conflict, Repository, SqliteRepository, utc_now

STATIC = Path(__file__).parent / "static"
VIEWER = Path(os.environ.get("TWIN_VIEWER_DIR", model.LABS / "twin_viewer" / "dist"))
VERSION = "0.2.0"


class ModelCreate(BaseModel):
    name: str
    engine: str
    engine_version: str
    sha256: str = Field(pattern="^[0-9a-f]{64}$")
    asset_id: Optional[uuid.UUID] = None
    artifact_uri: Optional[str] = None
    config: dict[str, Any] = {}
    points: list[dict[str, Any]] = []


class RunCreate(BaseModel):
    model_id: Optional[uuid.UUID] = Field(None, description="Left out: the built-in calibrated house")
    asset_id: Optional[uuid.UUID] = None
    step_seconds: int = Field(60, ge=1)
    clock_mode: Literal["external", "realtime", "batch"] = "external"
    duration_s: Optional[int] = Field(None, ge=60, le=30 * DAY_S, description="End of the run in simulated seconds; realtime and batch default to 24 h")
    controller_id: Literal["energyplus_builtin", "cdl_edge_hook", "cdl_python", "cdl_compose", "fmu_native", "fmu_compose"] = catalog.DEFAULT_CONTROLLER
    fan_mode: Literal["auto", "on"] = "auto"
    inputs: dict[str, Any] = Field({}, description="Comfort setpoints and fan for CDL controllers; actuator overrides for built-in thermostat")
    control_owner: Optional[str] = Field(None, max_length=120, description="Optional client id; mutating calls must send matching X-Control-Owner")
    config: dict[str, Any] = Field({}, description="start_at: now, MM-DD or MM-DDTHH:MM · speed (realtime): simulated seconds per second, default 1 · "
                                                   "steps_per_second (batch): default as fast as possible")
    model_config = {"json_schema_extra": {"examples": [{"clock_mode": "batch", "duration_s": 86400, "controller_id": "energyplus_builtin",
                                                       "config": {"start_at": "12-24"}}]}}


class Advance(BaseModel):
    steps: int = Field(1, ge=1, le=1440)
    inputs: dict[str, Any] = {}
    wait: bool = Field(False, description="Answer when the steps are done, with the new values in result")


class Inputs(BaseModel):
    inputs: dict[str, Any] = Field(description="null gives the point back to the model")


def create_app(adapter=None, repo: Repository | None = None, **limits) -> FastAPI:
    adapter = adapter or EnergyPlusAdapter()
    repo = repo or SqliteRepository(os.environ.get("TWIN_DB", ":memory:"))
    limits = {"max_runs": int(os.environ.get("TWIN_MAX_RUNS", 3)), "idle_stop_s": float(os.environ.get("TWIN_IDLE_STOP_S", 1800)), **limits}
    runner = Runner(adapter, repo, **limits)

    @asynccontextmanager
    async def life(_app):
        yield
        runner.close()

    app = FastAPI(title="Digital-twin server", version=VERSION, lifespan=life,
                  description="An EnergyPlus house behind plain HTTP and JSON. Set setpoints, read sensors, step it or let it run.")
    app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("TWIN_CORS", "*").split(","), allow_methods=["*"], allow_headers=["*"])
    app.state.runner, app.state.repo = runner, repo

    built_in = model.calibration()["model"]
    default = repo.add_model({
        "model_id": str(uuid.uuid5(uuid.NAMESPACE_URL, built_in["idf_sha256"])), "created_at": utc_now(), "name": built_in["name"],
        "engine": adapter.engine, "engine_version": adapter.engine_version, "sha256": built_in["idf_sha256"], "artifact_uri": "builtin://little-house",
        "config": {"inputs": built_in["inputs"], "weather_file": built_in["weather_file"]}, "points": [vars(p) for p in adapter.points()]})

    def fail(code: int, error: str, detail: str) -> HTTPException:
        return HTTPException(code, {"error": error, "detail": detail})

    @app.exception_handler(HTTPException)
    async def plain_error(_request, exc: HTTPException):
        return JSONResponse(exc.detail if isinstance(exc.detail, dict) else {"error": str(exc.detail)}, exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid(_request, exc: RequestValidationError):
        first = exc.errors()[0]
        return JSONResponse({"error": "invalid", "detail": f"{'.'.join(map(str, first['loc'][1:]))}: {first['msg']}"}, 422)

    @app.exception_handler(Conflict)
    async def reused(_request, exc: Conflict):
        return JSONResponse({"error": "conflict", "detail": str(exc)}, 409)

    @app.exception_handler(Busy)
    async def busy(_request, exc: Busy):
        return JSONResponse({"error": "conflict", "detail": str(exc)}, 409)

    def enrich_run(run: dict) -> dict:
        pub = catalog.controller_public(run.get("controller_id", catalog.DEFAULT_CONTROLLER))
        return {**run, "controller": pub}

    def get_run(run_id: uuid.UUID) -> dict:
        run = repo.run(str(run_id))
        if run is None:
            raise fail(404, "not found", "no such run")
        return enrich_run(run)

    def check_version(run: dict, wanted: int | None) -> None:
        if wanted is not None and wanted != run["version"]:
            raise fail(412, "stale version", f"the run is at version {run['version']}")

    def check_inputs(inputs: dict) -> None:
        checker = getattr(adapter, "check_inputs", None)
        try:
            if checker:
                checker(inputs)
        except (KeyError, ValueError) as exc:
            raise fail(422, "invalid", str(exc).strip("'\"")) from exc

    key_header = Header(None, alias="Idempotency-Key", max_length=255)
    version_header = Header(None, alias="If-Match-Version", ge=0)
    owner_header = Header(None, alias="X-Control-Owner", max_length=120)
    auth_header = Header(None, alias="Authorization", max_length=300)

    def require_mutating_auth(authorization: Optional[str] = auth_header) -> None:
        try:
            control_run.assert_api_auth(authorization)
        except Busy as exc:
            raise fail(401, "unauthorized", str(exc)) from exc

    # --- models ----------------------------------------------------------------------------------
    @app.get("/api/models", tags=["models"])
    def list_models(engine: Optional[str] = None, engine_version: Optional[str] = None):
        return [m for m in repo.models() if engine in (None, m["engine"]) and engine_version in (None, m["engine_version"])]

    @app.post("/api/models", tags=["models"], status_code=201)
    def register_model(body: ModelCreate):
        """This server has one built-in model. Only the same artifact can be registered; a full service would store others."""
        if body.sha256 != default["sha256"]:
            raise fail(422, "invalid", "this lean server only runs its built-in model")
        return default

    @app.get("/api/models/{model_id}/artifact", tags=["models"], response_class=PlainTextResponse)
    def model_artifact(model_id: uuid.UUID):
        """The calibrated EnergyPlus input file, before the run control changes for one-minute steps."""
        if str(model_id) != default["model_id"]:
            raise fail(404, "not found", "no such model")
        return model.calibrated_idf()

    @app.get("/api/calibration/guideline14", tags=["models"])
    def guideline14():
        """The 365-day Lesson 0 result of the same model: monthly bills, model, NMBE and CV(RMSE)."""
        return {"model_id": default["model_id"], "same_model_as_live_twin": model.calibration()["model"]["idf_sha256"] == default["sha256"], **model.calibration()}

    # --- runs ------------------------------------------------------------------------------------
    @app.get("/api/runs", tags=["runs"])
    def list_runs(active: bool = False, limit: int = Query(20, ge=1, le=100)):
        return [enrich_run(r) for r in repo.runs(active, limit)]

    @app.get("/api/controllers", tags=["service"])
    def list_controllers():
        return {"controllers": catalog.CONTROLLERS, "default": catalog.DEFAULT_CONTROLLER, "sidecars": catalog.sidecar_status()}

    @app.get("/api/demo", tags=["service"])
    def demo():
        """One answer for agents: models, controller choices, weather, engine health and active runs."""
        return catalog.demo_bundle(adapter, default, (VIEWER / "index.html").is_file(), len(runner.threads), runner.max_runs, VERSION)

    @app.post("/api/runs/reset", tags=["runs"])
    def reset_runs(_auth: None = Depends(require_mutating_auth)):
        """Stop every active run so a new session can start clean."""
        stopped = []
        for run in repo.runs(active_only=True, limit=100):
            try:
                runner.stop(run["run_id"]).done.wait(8)
                stopped.append(run["run_id"])
            except Busy:
                pass
        return {"stopped": stopped}

    @app.post("/api/runs", tags=["runs"], status_code=202)
    def create_run(body: RunCreate, key: Optional[str] = key_header, control_owner_h: Optional[str] = owner_header,
                   _auth: None = Depends(require_mutating_auth)):
        text = body.model_dump_json()
        old = repo.replay("runs", key, text)
        if old:
            stored = repo.run(old["run_id"]) or old
            return enrich_run(stored) if stored.get("run_id") else stored
        if body.model_id is not None and str(body.model_id) != default["model_id"]:
            raise fail(422, "invalid", "no such model")
        if body.step_seconds != 60:
            raise fail(422, "invalid", "this model runs in steps of 60 seconds")
        check_inputs(body.inputs)
        bad = catalog.validate_controller_clock(body.controller_id, body.clock_mode)
        if bad:
            raise fail(422, "invalid", bad)
        try:
            speed = float(body.config.get("speed", 1))
            rate = float(body.config.get("steps_per_second") or 0)
            if not 1 <= speed <= 3600 or not 0 <= rate <= 10000:
                raise ValueError("speed must be from 1 to 3600 and steps_per_second from 0 to 10000")
            model.parse_start(body.config.get("start_at"), 0)
        except (TypeError, ValueError) as exc:
            raise fail(422, "invalid", str(exc)) from exc
        duration = body.duration_s or (None if body.clock_mode == "external" else DAY_S)
        owner = (body.control_owner or control_owner_h or "").strip() or None
        run = runner.create({"model_id": default["model_id"], "asset_id": str(body.asset_id) if body.asset_id else None, "clock_mode": body.clock_mode,
                             "step_seconds": body.step_seconds, "duration_s": duration, "speed": speed, "steps_per_second": rate,
                             "controller_id": body.controller_id, "fan_mode": body.fan_mode, "control_owner": owner,
                             "inputs": {k: v for k, v in body.inputs.items() if v is not None}, "config": body.config}, default["artifact_uri"])
        repo.remember("runs", key, text, {"run_id": run["run_id"]})
        return enrich_run(run)

    @app.get("/api/runs/{run_id}", tags=["runs"])
    def run_status(run: dict = Depends(get_run)):
        return run

    @app.post("/api/runs/{run_id}/advance", tags=["runs"], status_code=202)
    def advance(body: Advance, run: dict = Depends(get_run), key: Optional[str] = key_header, version: Optional[int] = version_header,
                control_owner: Optional[str] = owner_header, _auth: None = Depends(require_mutating_auth)):
        scope, text = "advance/" + run["run_id"], body.model_dump_json()
        old = repo.replay(scope, key, text)
        if old:
            return old
        check_version(run, version)
        check_inputs(body.inputs)
        job = runner.advance(run["run_id"], body.steps, body.inputs, control_owner)
        if body.wait:
            job.done.wait(120)
            if job.state == "failed":
                raise fail(409, "conflict", job.error_text or "the step failed")
        answer = job.public()
        repo.remember(scope, key, text, answer)
        return JSONResponse(answer, 200 if job.state == "done" else 202)

    @app.post("/api/runs/{run_id}/stop", tags=["runs"], status_code=202)
    def stop(run: dict = Depends(get_run), wait: bool = True, control_owner: Optional[str] = owner_header, _auth: None = Depends(require_mutating_auth)):
        """Safe to repeat: a run that has already ended answers with its state."""
        if run["run_id"] not in runner.threads:
            return {"run_id": run["run_id"], "job_id": 0, "kind": "stop", "state": "done"}
        try:
            control_run.assert_control_owner(run, control_owner)
        except Busy as exc:
            raise fail(409, "conflict", str(exc)) from exc
        job = runner.stop(run["run_id"])
        if wait:
            job.done.wait(10)
        return job.public()

    @app.get("/api/runs/{run_id}/points", tags=["runs"])
    def points(run: dict = Depends(get_run)):
        return [vars(p) for p in adapter.points()]

    @app.get("/api/runs/{run_id}/values", tags=["runs"])
    def values(run: dict = Depends(get_run), point: list[str] = Query([]), source: Optional[Literal["engine", "measured", "input", "override"]] = None,
               start: Optional[str] = Query(None, alias="from"), end: Optional[str] = Query(None, alias="to"), limit: int = Query(1000, ge=1, le=10000)):
        """Without from and to: the latest value of every point. Times are model times."""
        return repo.values(run["run_id"], point, source, start, end, limit)

    @app.post("/api/runs/{run_id}/inputs", tags=["runs"])
    def write_inputs(body: Inputs, run: dict = Depends(get_run), key: Optional[str] = key_header, version: Optional[int] = version_header,
                     control_owner: Optional[str] = owner_header, _auth: None = Depends(require_mutating_auth)):
        if not key:
            raise fail(422, "invalid", "the Idempotency-Key header is required")
        scope, text = "inputs/" + run["run_id"], json.dumps(body.inputs, sort_keys=True)
        old = repo.replay(scope, key, text)
        if old:
            return old
        check_version(run, version)
        check_inputs(body.inputs)
        try:
            answer = runner.write(run["run_id"], body.inputs, control_owner)
        except (KeyError, ValueError) as exc:
            raise fail(422, "invalid", str(exc).strip("'\"")) from exc
        repo.remember(scope, key, text, answer)
        return answer

    # --- service ---------------------------------------------------------------------------------
    @app.get("/health", tags=["service"])
    def health():
        h = adapter.health()
        weather = catalog.weather_summary()
        viewer = (VIEWER / "index.html").is_file()
        return JSONResponse({
            "ok": h.ok, "detail": h.detail, "version": VERSION, "engine": adapter.engine, "engine_version": adapter.engine_version,
            "model_sha256": default["sha256"], "active_runs": len(runner.threads), "max_runs": runner.max_runs, "viewer": viewer,
            "weather": weather,
            "viewer_controllers": {
                "twin_host_viewer": {"controller_id": "energyplus_builtin", "label": catalog.CONTROLLER_BY_ID["energyplus_builtin"]["label"]},
                "edge_viewer": {"controller_id": "cdl_edge_hook", "label": catalog.CONTROLLER_BY_ID["cdl_edge_hook"]["label"]},
            },
            "demo": "/api/demo",
            "controllers": "/api/controllers",
        }, 200 if h.ok else 503)

    @app.get("/", include_in_schema=False)
    def smoke_page():
        return FileResponse(STATIC / "index.html")

    @app.get("/service_page.js", include_in_schema=False)
    def service_page_script():
        return FileResponse(STATIC / "service_page.js", media_type="application/javascript")

    if (VIEWER / "index.html").is_file():
        @app.get("/viewer", include_in_schema=False)
        def viewer_root(request: Request):
            return RedirectResponse("/viewer/" + (f"?{request.url.query}" if request.url.query else ""))

        @app.get("/viewer/", include_in_schema=False)
        @app.get("/viewer/index.html", include_in_schema=False)
        def viewer_page():
            html = (VIEWER / "index.html").read_text(encoding="utf-8")
            return PlainTextResponse(html.replace('name="twin-backend" content="flask"', 'name="twin-backend" content="server"'), media_type="text/html")

        app.mount("/viewer", StaticFiles(directory=VIEWER))
    return app


def __getattr__(name: str):  # uvicorn asks for "app"; tests import this module without starting anything
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
