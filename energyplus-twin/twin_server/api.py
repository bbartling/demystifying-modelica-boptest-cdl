"""HTTP API of the lean twin server. Same paths as ../openapi.yaml; /docs shows them in the browser.

  uvicorn twin_server.api:app --port 5010      (from energyplus-twin)
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, Literal, Optional

from . import airside, catalog, comparison, graph, idf

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, model_validator

from . import agent_catalog, api_calibration, api_diagnosis, api_forecast, api_geometry, api_live, api_models, api_physics, api_points, api_storage, auth, calibration_metrics, checks, clock, heat_transfer, manifest, model, model_workspace, profiles, project_config, recovery, repeat_year, score, snapshot, sources
from .eplus_adapter import EnergyPlusAdapter
from .guard import RequestGuard
from . import workdir
from . import control_run
from .body import RequestBody
from .runner import DAY_S, Busy, Runner, StaleRun
from .model_store import MANIFEST, StaleRevision, StoreError
from .store import Conflict, Repository, SqliteRepository, utc_now

STATIC = Path(__file__).parent / "static"
VIEWER = Path(os.environ.get("TWIN_VIEWER_DIR", model.LAB / "viewer" / "dist"))
VERSION = "0.3.0"


class ModelCreate(RequestBody):
    name: str
    engine: str
    engine_version: str
    sha256: str = Field(pattern="^[0-9a-f]{64}$")
    asset_id: Optional[uuid.UUID] = None
    artifact_uri: Optional[str] = None
    config: dict[str, Any] = {}
    points: list[dict[str, Any]] = []


class RunCreate(RequestBody):
    model_id: Optional[uuid.UUID] = Field(None, description="Left out: the built-in calibrated house")
    asset_id: Optional[uuid.UUID] = None
    step_seconds: int = Field(default_factory=catalog.default_step_seconds, ge=60, description="Wall-clock and simulation step size; must be a multiple of 60 s")
    clock_mode: Literal["external", "realtime", "batch"] = "realtime"
    duration_s: Optional[int] = Field(None, ge=60, le=30 * DAY_S, description="End of the run in simulated seconds; realtime and batch default to 24 h")
    controller_id: str = Field(default=catalog.DEFAULT_CONTROLLER, description="Legacy client label; control always runs outside this service")
    fan_mode: Literal["auto", "on"] = "auto"
    inputs: dict[str, Any] = Field({}, description="Generic inputs from model/io_map.json; null releases an override to the IDF")
    control_owner: Optional[str] = Field(None, max_length=120, description="Optional client id; mutating calls must send matching X-Control-Owner")
    config: dict[str, Any] = Field({}, description="start_at: now, MM-DD or MM-DDTHH:MM · speed (realtime): simulated seconds per second, default 1 · "
                                                   "steps_per_second (batch): default as fast as possible · surface_points: a choice as in PUT /api/model/points, for this run only")
    model_config = {"json_schema_extra": {"examples": [{"clock_mode": "batch", "duration_s": 86400, "controller_id": "energyplus_builtin",
                                                       "config": {"start_at": "12-24"}}]}}

    @model_validator(mode="before")
    @classmethod
    def options_belong_in_config(cls, body: Any) -> Any:
        """Left out in silence, a wrong place would give a run with another speed or date than asked for."""
        misplaced = [k for k in ("start_at", "speed", "steps_per_second") if isinstance(body, dict) and k in body]
        if misplaced:
            raise ValueError(f"put {', '.join(misplaced)} inside config")
        return body


class Advance(RequestBody):
    steps: int = Field(1, ge=1, le=1440)
    inputs: dict[str, Any] = {}
    wait: bool = Field(False, description="Answer when the steps are done, with the new values in result")


class Inputs(RequestBody):
    inputs: dict[str, Any] = Field(description="null gives the point back to the model")


class IdfBody(RequestBody):
    idf: str = Field(min_length=1)
    note: str = ""
    weather: Literal["keep", "bundled"] = Field("keep", description="keep: the weather file of the active model. bundled: the one of the bundled house")


class RevertBody(RequestBody):
    version_id: str = Field(min_length=1, max_length=80, description="A version id, 'baseline', or revision:<n> for the pair of model and weather of one publication")


class ReproduceBody(RequestBody):
    allow_other_engine: bool = Field(False, description="Run although EnergyPlus is another build than in the manifest. The values may then differ")


def create_app(adapter=None, repo: Repository | None = None, stop_wait_s: float = 15.0, **limits) -> FastAPI:
    adapter = adapter or EnergyPlusAdapter()
    # The app takes over the repository and closes it on shutdown, and here when it refuses to start.
    try:
        gate = auth.Gatekeeper()  # first, so that a wrong setting changes nothing
        workdir.sweep()
        model_workspace.upgrade_store()  # before the lock below, because it needs the store alone
    except BaseException:
        if repo is not None:
            repo.close()
        raise
    guards = [recovery.StoreLock(model_workspace.store_path())]  # no restore while this server runs
    try:
        run_db = model_workspace.run_db_path()
        if repo is None and run_db is not None:  # a second server would mark the runs of the first one as lost
            guards.append(recovery.StoreLock(run_db, exclusive=True, busy=f"another server already uses the run database {run_db}"))
        # Everything is checked before the run database is opened for writing, so that a refusal changes neither file.
        revisions = model_workspace.ensure_baseline()
        if repo is not None:
            recovery.require_agreement(repo.run_links(), revisions.store_id(), revisions.available(), revisions.path)
        repo = repo or SqliteRepository(str(run_db or ":memory:"))
        links, available = repo.run_links(), revisions.available()
        revisions.protect_runs(links.with_model(available), links.with_manifest(available))
        repo.bind_model_store(revisions.store_id())
    except BaseException:
        if repo is not None:
            repo.close()
        for guard in guards:
            guard.release()
        raise
    limits = {"max_runs": int(os.environ.get("TWIN_MAX_RUNS", 3)), "idle_stop_s": float(os.environ.get("TWIN_IDLE_STOP_S", 1800)), "keep_runs": max(1, int(os.environ.get("TWIN_KEEP_RUNS", 20))), **limits}
    waiting = threading.BoundedSemaphore(16)  # requests that wait for a step. Each holds one of about 40 threads, and /stop needs one

    def release_models(run_ids: list[str]) -> None:
        try:
            revisions.unpin(run_ids)
        except StoreError:
            pass  # a pin that stays only keeps a model longer

    # A run is registered and a model is published one after the other, so every run is clearly before or after an edit.
    model_gate = threading.Lock()
    runner = Runner(adapter, repo, on_pruned=release_models, **limits)

    @asynccontextmanager
    async def life(_app):
        try:
            following.open()
            yield
        finally:
            app.state.closing.set()
            app.state.conversions.close()
            app.state.ahead.close()
            following.close()
            lab.close()
            if runner.close():
                if run_db is None and isinstance(repo, SqliteRepository) and repo.path == ":memory:":
                    release_models(list(repo.run_links().run_ids()))  # these runs end with the process
                repo.close()
                for guard in guards:
                    guard.release()

    def reading(request: Request) -> None:
        """/health stays open for probes. The pages and the interface description hold no data of the building."""
        if request.url.path.startswith("/api/"):
            gate.require("read", request.headers.get("authorization"))

    app = FastAPI(title="Digital-twin server", version=VERSION, lifespan=life, dependencies=[Depends(reading)],
                  description="An EnergyPlus house behind plain HTTP and JSON. Set setpoints, read sensors, step it or let it run.")
    app.add_middleware(RequestGuard, max_bytes=int(float(os.environ.get("TWIN_MAX_BODY_MB", 16)) * 1_000_000), origin_allowed=gate.origin_allowed)
    app.add_middleware(CORSMiddleware, allow_origins=gate.origins, allow_origin_regex=None if "*" in gate.origins else auth.LOOPBACK.pattern,
                       allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["*"])
    app.state.runner, app.state.repo, app.state.closing = runner, repo, threading.Event()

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

    @app.exception_handler(auth.AuthError)
    async def not_allowed(_request, exc: auth.AuthError):
        return JSONResponse({"error": "unauthorized" if exc.status == 401 else "forbidden", "detail": str(exc)}, exc.status,
                            {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None)

    @app.exception_handler(StaleRevision)
    async def stale_model(_request, exc: StaleRevision):
        return JSONResponse({"error": "stale version", "detail": str(exc)}, 412)

    @app.exception_handler(StaleRun)
    async def stale_run(_request, exc: StaleRun):
        return JSONResponse({"error": "stale version", "detail": str(exc)}, 412)

    @app.exception_handler(StoreError)
    async def store_failed(_request, exc: StoreError):
        return JSONResponse({"error": "model store", "detail": str(exc)}, 503)

    @app.exception_handler(checks.Crowded)
    async def crowded(_request, exc: checks.Crowded):
        return JSONResponse({"error": "conflict", "detail": str(exc)}, 409, {"Retry-After": "10"})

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

    def table_of(run_id: str) -> profiles.Table | None:
        """The points this run was started with, also after it has ended or the model has changed."""
        thread = runner.threads.get(run_id)
        if thread is not None:
            return thread.table
        sha = revisions.run_inputs(run_id).get("points.json")
        return profiles.Table(json.loads(revisions.blob(sha))) if sha else None

    def check_inputs(inputs: dict, table: profiles.Table | None = None) -> None:
        checker = table.check if table else getattr(adapter, "check_inputs", None)
        try:
            if checker:
                checker(inputs)
        except (KeyError, ValueError, OverflowError) as exc:
            raise fail(422, "invalid", str(exc).strip("'\"")) from exc

    key_header = Header(None, alias="Idempotency-Key", max_length=255)
    version_header = Header(None, alias="If-Match-Version", ge=0)
    token_header = Header(None, alias="If-Match-Version", max_length=64, description="active_token of GET /api/model/history")
    owner_header = Header(None, alias="X-Control-Owner", max_length=120)
    auth_header = Header(None, alias="Authorization", max_length=300)

    def allow(scope: str):
        """A dependency that refuses a caller without this permission, before anything else is looked at or changed."""
        def check(authorization: Optional[str] = auth_header) -> Optional[auth.Caller]:
            return gate.require(scope, authorization)
        check.scope = scope  # agent_catalog.permissions reads it, so the published list can not differ from the routes
        return Depends(check)

    may_run, may_control, may_propose, may_publish, may_reset = map(allow, ("run", "control", "propose", "publish", "reset"))

    # --- models ----------------------------------------------------------------------------------
    @app.get("/api/models", tags=["models"])
    def list_models(engine: Optional[str] = None, engine_version: Optional[str] = None):
        return [m for m in repo.models() if engine in (None, m["engine"]) and engine_version in (None, m["engine_version"])]

    @app.post("/api/models", tags=["models"], status_code=201, dependencies=[may_propose])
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
        snap, base = model_workspace.resolve("active"), model.calibration()
        decision = model_workspace.score_of(snap, adapter)
        return {
            "model_id": default["model_id"],
            "same_model_as_live_twin": decision["text_matches_reference"] and decision["inputs"].get("weather") != "changed",
            "active_idf_sha256": snap.sha256,
            "score_of_active": decision,
            "holdout": calibration_metrics.holdout_months(),
            **base,
        }

    @app.get("/api/config", tags=["service"])
    def twin_config(active_controller: Optional[str] = Query(None, description="Viewer-reported controller_id for placement")):
        """Validated project config: simulation mode, site, weather mismatch, algorithm placement."""
        return project_config.public_bundle(active_controller=active_controller, adapter=adapter)

    @app.get("/api/config/schema", tags=["service"])
    def twin_config_schema():
        return project_config.json_schema()

    @app.get("/api/sources", tags=["models"])
    def list_model_sources():
        return {"sources": sources.list_sources(), "cdl": sources.cdl_bundle()}

    @app.get("/api/sources/{source_id}", tags=["models"])
    def read_model_source(source_id: str):
        try:
            text, mime = sources.read_source(source_id)
        except KeyError as exc:
            raise fail(404, "not found", "no such source") from exc
        return PlainTextResponse(text, media_type=mime)

    @app.get("/api/model/idf", tags=["models"], response_class=PlainTextResponse)
    def model_idf_working():
        return model_workspace.current_idf()

    @app.get("/api/model/weather", tags=["models"], response_class=PlainTextResponse)
    def model_weather():
        """The weather file that the active model is simulated with, as EnergyPlus reads it (EPW)."""
        try:
            return model_workspace.resolve("active").weather_bytes(adapter).decode("latin-1")
        except (AttributeError, NotImplementedError, OSError) as exc:
            raise fail(404, "not found", "this engine has no weather file") from exc

    @app.get("/api/model/io_map", tags=["models"])
    def model_io_map():
        path = model.LAB / "model" / "io_map.json"
        return JSONResponse(json.loads(path.read_text(encoding="utf-8")))

    @app.get("/api/model/heat-transfer", tags=["models"])
    def model_heat_transfer():
        """Global heat-transfer settings from the active IDF and EnergyPlus 26.1 defaults."""
        return heat_transfer.describe(model_workspace.current_idf(), adapter.engine_version)

    @app.post("/api/model/validate", tags=["models"], dependencies=[may_propose])
    def model_validate(body: IdfBody):
        try:
            return model_workspace.validate_idf(body.idf)
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.get("/api/model/history", tags=["models"])
    def model_history():
        """Published versions, the append-only publication log and the active revision number for If-Match-Version."""
        return model_workspace.history()

    @app.get("/api/model/compare", tags=["models"])
    def model_compare(a: str = "active", b: str = "baseline"):
        try:
            return model_workspace.compare_versions(a, b)
        except KeyError as exc:
            raise fail(404, "not found", str(exc)) from exc

    def _stop_runs(run_ids: list[str]) -> dict[str, list[str]]:
        """Stop exactly these runs. A run counts as stopped only when its thread has said so."""
        jobs = {}
        for run_id in run_ids:
            try:
                jobs[run_id] = runner.stop(run_id)
            except Busy:
                pass  # it ended by itself
        end = time.monotonic() + stop_wait_s
        done = {run_id: job.done.wait(max(0.0, end - time.monotonic())) for run_id, job in jobs.items()}
        return {"stopped_runs": [r for r, ok in done.items() if ok], "still_stopping": [r for r, ok in done.items() if not ok]}

    def _publish(change: Callable[[], dict], reset_runs: bool) -> dict:
        """Publish, then stop the runs that were registered before and use another model. An unchanged model stops nothing.
        The repetition of an older run goes on, because it never followed the active model."""
        with model_gate:
            answer = change()
            now = revisions.active()[0]
            answer["weather_sha256"] = now.get("weather_sha256")  # None: the file of the bundled house
            other = lambda r: (r.get("model_sha256"), r.get("weather_sha256")) != (answer["sha256"], answer["weather_sha256"])
            before = [r["run_id"] for r in repo.runs(active_only=True, limit=10000) if other(r) and not r.get("replay_of")] \
                if reset_runs and answer["applied"] else []
        return {**answer, **_stop_runs(before)}

    def _verify(snap: snapshot.Snapshot) -> None:
        """Static checks and a short simulation, outside the gate, so that runs can start in the meantime."""
        model_workspace.validate_idf(snap.text)
        now = model_workspace.resolve("active")
        if (snap.sha256, snap.weather_sha256) != (now.sha256, now.weather_sha256):
            checks.ensure(snap, adapter, revisions)

    def edited(body: IdfBody) -> snapshot.Snapshot:
        """An edit of the text is no decision about the weather."""
        return snapshot.edited(body.idf, model_workspace.resolve("active") if body.weather == "keep" else None)

    @app.post("/api/model/apply", tags=["models"], dependencies=[may_publish])
    def model_apply(body: IdfBody, reset_runs: bool = Query(True), version: Optional[str] = token_header):
        """Check the text, simulate it for a short time and make it the active model. Runs stop only after it is stored; a refused
        edit leaves them alone and answers with the report."""
        try:
            revisions.require_token(version)
            snap = edited(body)
            _verify(snap)

            def store() -> dict:
                if body.weather == "keep" and model_workspace.active_weather() != snap.weather_sha256:
                    raise StaleRevision("a model with another weather file was published during the check; look at it and try again")
                return model_workspace.apply_idf(snap.text, body.note or "api", version, snap.weather_sha256)
            return _publish(store, reset_runs)
        except ValueError as exc:
            raise api_models.refusal(fail, exc) from exc

    @app.post("/api/model/revert", tags=["models"], dependencies=[may_publish])
    def model_revert(body: RevertBody, reset_runs: bool = Query(True), version: Optional[str] = token_header):
        """Make an earlier version active again, with the weather file it had. Its stored check is used when there is one."""
        try:
            revisions.require_token(version)
            snap = model_workspace.resolve(body.version_id)
            _verify(snap)
            return _publish(lambda: model_workspace.revert(snap, version), reset_runs)
        except KeyError as exc:
            raise fail(404, "not found", str(exc).strip("'\"")) from exc
        except ValueError as exc:
            raise api_models.refusal(fail, exc) from exc

    @app.get("/api/model/candidates", tags=["models"])
    def model_candidates():
        return {"candidates": revisions.candidates()}

    @app.post("/api/model/candidates", tags=["models"], status_code=201, dependencies=[may_propose])
    def model_stage(body: IdfBody, version: Optional[str] = token_header):
        """Store a candidate next to the active model without using it."""
        try:
            snap = edited(body)
            if version is not None and snap.token is not None and version != snap.token:
                raise StaleRevision(f"the active model is now {snap.token}, not {version}; read it again (active_token in the history)")
            return model_workspace.stage(snap.text, body.note, snap.token or version, snap.weather)
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.get("/api/model/candidates/{candidate_id}/idf", tags=["models"], response_class=PlainTextResponse)
    def model_candidate_idf(candidate_id: uuid.UUID):
        try:
            return revisions.candidate_text(str(candidate_id))
        except KeyError as exc:
            raise fail(404, "not found", "no such candidate") from exc

    @app.post("/api/model/candidates/{candidate_id}/publish", tags=["models"], dependencies=[may_publish])
    def model_publish(candidate_id: uuid.UUID, reset_runs: bool = Query(True)):
        """Check a candidate and make it active. 412 when another model was published since it was staged; the candidate stays."""
        try:
            staged = next((c for c in revisions.candidates() if c["id"] == str(candidate_id)), None)
            if staged is None:
                raise KeyError(candidate_id)
            revisions.require_token(staged["base_token"])
            _verify(model_workspace.resolve(f"candidate:{candidate_id}"))
            return _publish(lambda: model_workspace.publish_candidate(str(candidate_id)), reset_runs)
        except KeyError as exc:
            raise fail(404, "not found", "no such candidate") from exc
        except ValueError as exc:
            raise api_models.refusal(fail, exc) from exc

    @app.delete("/api/model/candidates/{candidate_id}", tags=["models"], dependencies=[may_propose])
    def model_discard(candidate_id: uuid.UUID):
        try:
            revisions.discard_candidate(str(candidate_id))
        except KeyError as exc:
            raise fail(404, "not found", "no such candidate") from exc
        return {"discarded": str(candidate_id)}

    api_models.add_routes(app, adapter, revisions, fail, may_run, may_propose)
    api_geometry.add_routes(app, adapter, revisions, fail)
    api_points.add_routes(app, adapter, revisions, repo, fail, may_propose, table_of)
    lab = api_physics.add_routes(app, adapter, revisions, fail, may_propose)
    api_forecast.add_routes(app, adapter, repo, lab, fail, may_run, may_propose)
    api_calibration.add_routes(app, adapter, revisions, repo, lab, fail, may_propose)
    repeat_year.add_routes(app, adapter, revisions, repo, lab, fail, may_propose)
    api_diagnosis.add_routes(app, adapter, repo, fail, may_propose, table_of)
    api_storage.add_routes(app, repo, revisions, fail, may_propose, may_reset)
    following = api_live.add_routes(app, adapter, run_db, fail, may_run, may_control, may_propose, may_reset)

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

    @app.get("/api/whoami", tags=["service"])
    def whoami(authorization: Optional[str] = auth_header):
        """What this caller may do here. A page hides what would be refused; the refusal itself stays with each call."""
        caller = gate.identify(authorization)
        everything = gate.is_open
        return {"mode": gate.public()["mode"], "role": None if everything or caller is None else caller.role,
                "may": list(auth.ROLES["admin"]) if everything else list(auth.ROLES[caller.role]) if caller else [] if gate.protect_reads else ["read"]}

    @app.get("/api/agent", tags=["service"])
    def agent_entry(request: Request):
        base = str(request.base_url).rstrip("/")
        return agent_catalog.bundle(version=VERSION, base_url=base, viewer=(VIEWER / "index.html").is_file(), routes=app.routes)

    @app.get("/agent.json", include_in_schema=False)
    def agent_json(request: Request):
        return agent_entry(request)

    @app.post("/api/runs/reset", tags=["runs"], dependencies=[may_reset])
    def reset_runs():
        """Stop every active run so a new session can start clean."""
        result = _stop_runs([r["run_id"] for r in repo.runs(active_only=True, limit=10000)])
        return {"stopped": result["stopped_runs"], "still_stopping": result["still_stopping"]}

    @app.post("/api/runs", tags=["runs"], status_code=202, dependencies=[may_run])
    def create_run(body: RunCreate, key: Optional[str] = key_header, control_owner_h: Optional[str] = owner_header):
        text = body.model_dump_json()
        with runner.once("runs", key):
            old = repo.replay("runs", key, text)
            if old:
                stored = repo.run(old["run_id"])
                return enrich_run(stored) if stored else old
            return start_run(body, control_owner_h, ("runs", key, text))

    def start_run(body: RunCreate, control_owner_h: str | None, once: tuple[str, str | None, str]) -> dict:
        if body.model_id is not None and str(body.model_id) != default["model_id"]:
            raise fail(422, "invalid", "no such model")
        if body.step_seconds % 60:
            raise fail(422, "invalid", "step_seconds must be a multiple of 60")
        try:
            speed = float(body.config.get("speed", 1))
            rate = float(body.config.get("steps_per_second") or 0)
            if not 1 <= speed <= 3600 or not 0 <= rate <= 10000:
                raise ValueError("speed must be from 1 to 3600 and steps_per_second from 0 to 10000")
            stale = body.config.get("input_stale_s")
            if stale is not None and not 0 < float(stale) < float("inf"):
                raise ValueError("input_stale_s must be a number of seconds above 0")
            model.parse_start(body.config.get("start_at"), 0)
        except (TypeError, ValueError, OverflowError) as exc:
            raise fail(422, "invalid", str(exc)) from exc
        if (body.duration_s or 0) % 60:
            low = body.duration_s // 60 * 60
            raise fail(422, "invalid", f"duration_s must be a multiple of 60, the engine step; use {low} or {low + 60}")
        duration = body.duration_s or (None if body.clock_mode == "external" else DAY_S)
        owner = (body.control_owner or control_owner_h or "").strip() or None
        run_id = str(uuid.uuid4())
        doc = {"run_id": run_id, "model_id": default["model_id"], "asset_id": str(body.asset_id) if body.asset_id else None, "clock_mode": body.clock_mode,
               "step_seconds": body.step_seconds, "duration_s": duration, "speed": speed, "steps_per_second": rate, "controller_id": body.controller_id,
               "fan_mode": body.fan_mode, "control_owner": owner, "inputs": {k: v for k, v in body.inputs.items() if v is not None}, "config": body.config}
        with model_gate:
            pinned = revisions.pin_active(run_id)  # a model published from here on does not reach this run
            try:
                doc |= {"model_version_id": pinned["version_id"], "model_sha256": pinned["sha256"], "weather_sha256": pinned.get("weather_sha256")}
                if not hasattr(adapter, "prepare"):
                    check_inputs(body.inputs)
                    return enrich_run(runner.create(doc, "sha256:" + pinned["sha256"], once))
                weather = revisions.blob(pinned["weather_sha256"]) if pinned.get("weather_sha256") else None
                chosen = body.config.get("surface_points") or (revisions.setting("surface_points") or {}).get("choice")
                ready = adapter.prepare(revisions.content(pinned["sha256"]), weather, {**body.config, "surface_points": chosen})
                check_inputs(body.inputs, ready["table"])
                return enrich_run(launch(doc, ready["artifacts"], ready["table"], ready["start_at"], ready["utc_offset_h"], once))
            except ValueError as exc:
                release_models([run_id])
                raise fail(422, "invalid", str(exc)) from exc
            except BaseException:
                release_models([run_id])
                raise

    def launch(doc: dict, files: dict[str, bytes], table: profiles.Table, start_at: str, offset: float, once: Any = None, commands: Any = ()) -> dict:
        """Store the inputs and the manifest of a run, then start it. The caller has pinned its model and releases it on an error."""
        doc = {**doc, "model_start": start_at, "point_profile": table.profile}
        shas = revisions.add_run_inputs(doc["run_id"], files)
        decision = score.for_inputs(doc["model_sha256"], files["weather.epw"], adapter.build(), revisions)  # written down now; later claims do not change it
        record = manifest.canonical(manifest.build(doc, shas, start_at, offset, adapter.build(), VERSION, table.profile, decision)).encode("utf-8")
        doc["manifest_sha256"] = revisions.add_run_inputs(doc["run_id"], {MANIFEST: record})[MANIFEST]
        return runner.create(doc, "sha256:" + doc["model_sha256"], once, commands, files, table)

    def read_manifest(run: dict) -> dict:
        if not run.get("manifest_sha256"):
            raise fail(404, "not found", "this run has no manifest; it is from an older version or another engine")
        try:
            doc = json.loads(revisions.blob(run["manifest_sha256"]))
        except KeyError as exc:
            raise fail(404, "not found", "the manifest of this run is not in the model store; it was left out by a downgrade or a restore") from exc
        manifest.check(doc, run)
        return doc

    @app.get("/api/runs/{run_id}/manifest", tags=["runs"])
    def run_manifest(run: dict = Depends(get_run)):
        """Everything the run depended on, by SHA-256. It was written before the engine started and does not change."""
        doc = read_manifest(run)
        if "score" not in doc:  # written by an older version, which compared only the text
            decision = score.for_inputs(doc["model"]["sha256"], revisions.blob(doc["artifacts"]["weather.epw"]), doc["engine"])
            doc |= {"score": {**decision, "decided": "when read, because the manifest is older than this decision"},
                    "model": {**doc["model"], "matches_calibrated": decision["applies"] is True, "text_matches_reference": decision["text_matches_reference"]}}
        return {**doc, "manifest_sha256": run["manifest_sha256"]}

    @app.post("/api/runs/{run_id}/reproduce", tags=["runs"], status_code=202, dependencies=[may_run])
    def reproduce(body: Optional[ReproduceBody] = None, run: dict = Depends(get_run), key: Optional[str] = key_header):
        """Run it again from its stored inputs and recorded commands, as fast as possible, whatever model is active now. Compare the two
        with /api/runs/{run_id}/compare/{other}."""
        body = body or ReproduceBody()
        scope, request = "reproduce/" + run["run_id"], body.model_dump_json()
        with runner.once(scope, key):
            if old := repo.replay(scope, key, request):
                return enrich_run(repo.run(old["run_id"]) or old)
            if run["run_id"] in runner.threads:
                raise fail(409, "conflict", "the run is still active; stop it first")
            if not run["step_index"]:
                raise fail(409, "conflict", "the run has no step to repeat")
            was, now = read_manifest(run), adapter.build()
            differs = [k for k in ("version", "build", "schema_sha256") if was["engine"].get(k) != now.get(k)]
            if differs and not body.allow_other_engine:
                raise fail(409, "conflict", f"EnergyPlus has another {', '.join(differs)} than in the manifest; send allow_other_engine to run it anyway")
            files = {name: revisions.blob(sha) for name, sha in was["artifacts"].items()}
            table, run_id = profiles.Table(json.loads(files["points.json"])), str(uuid.uuid4())
            doc = {k: run.get(k) for k in ("model_id", "asset_id", "step_seconds", "controller_id", "fan_mode", "model_version_id", "model_sha256", "weather_sha256")}
            doc |= {"run_id": run_id, "clock_mode": "batch", "duration_s": int(run["sim_time_s"]), "speed": 1.0, "steps_per_second": 0.0, "control_owner": None,
                    "inputs": was["inputs"], "config": was["config"], "replay_of": run["run_id"]}
            revisions.pin_run(run_id, run["model_sha256"])
            try:
                return enrich_run(launch(doc, files, table, was["time"]["start_at"], was["time"]["utc_offset_h"], (scope, key, request), repo.commands(run["run_id"])))
            except BaseException:
                release_models([run_id])
                raise

    @app.get("/api/runs/{run_id}/compare/{other_id}", tags=["runs"])
    def compare_runs(other_id: uuid.UUID, run: dict = Depends(get_run)):
        """Largest and mean difference of every point over the steps both runs have, and which inputs were not the same."""
        other = get_run(other_id)
        parts = [revisions.run_inputs(r["run_id"]) for r in (run, other)]
        names = sorted((parts[0].keys() | parts[1].keys()) - {MANIFEST})
        return {"first": run["run_id"], "second": other["run_id"], "different_inputs": [n for n in names if parts[0].get(n) != parts[1].get(n)],
                **manifest.compare(repo.samples(run["run_id"]), repo.samples(other["run_id"]))}

    @app.get("/api/runs/{run_id}/control", tags=["runs"])
    def control_state(run: dict = Depends(get_run)):
        """Every writable point with the value asked for, the value the EnergyPlus actuator held, and the matching reading."""
        table = table_of(run["run_id"])
        if table is None:
            raise fail(404, "not found", "this run has no stored point table")
        engine, applied = ({v["point_name"]: v["value"] for v in repo.values(run["run_id"], source=s, limit=10000)} for s in ("engine", "applied"))
        touched = {name for c in repo.commands(run["run_id"]) for name in c["values"]}
        rows = []
        for name, p in table.inputs.items():
            asked, held = engine.get(name), applied.get(name)
            rows.append({"name": name, "unit": p["unit"], "low": p["low"], "high": p["high"], "requested": asked, "applied": held, "sensed": engine.get(p.get("senses") or ""),
                         "sensed_by": p.get("senses"), "available": name in engine, "owner": "external" if asked is not None or held is not None else "released" if name in touched else "native"})
        return {"run_id": run["run_id"], "step_index": run["step_index"], "points": rows,
                "note": "native: the model decides. external: a client decides. released: a client decided earlier and gave it back. The reading belongs to the end of the last step."}

    @app.get("/api/runs/{run_id}/airside", tags=["runs"])
    def run_airside(run: dict = Depends(get_run)):
        """Heat balance of every coil, fan and terminal in the newest minute, and what each terminal is doing. A balance without enough air is not judged."""
        if not hasattr(adapter, "prepare"):
            raise fail(501, "not supported", "this engine does not read EnergyPlus models")
        latest = repo.values(run["run_id"], source="engine", limit=10000)
        text = model_workspace.resolve(f"run:{run['run_id']}").text
        return {"run_id": run["run_id"], "ts": max((v["ts"] for v in latest), default=None), **airside.describe(graph.build(idf.Model(text, idf.schema(adapter.root))), {v["point_name"]: v["value"] for v in latest})}

    @app.get("/api/runs/{run_id}/zones", tags=["runs"])
    def run_zones(run: dict = Depends(get_run), first: int = Query(0, ge=0), limit: int = Query(240, ge=1, le=1440)):
        """Zone temperatures of a plain run in the form of a comparison. Nothing is measured here, and it says so."""
        if not hasattr(adapter, "prepare"):
            raise fail(501, "not supported", "this engine does not read EnergyPlus models")
        snap, table = model_workspace.resolve(f"run:{run['run_id']}"), table_of(run["run_id"])
        built = graph.build(idf.Model(snap.text, idf.schema(adapter.root)))
        records = comparison.of_run(built, list(table.points.values()) if table else [], repo.samples(run["run_id"]))
        return {"id": run["run_id"], "model": snap.identity(), "claim": None, **comparison.build("simulation", built, [], records, None, origin=None, tz=None, first=first, limit=limit)}

    @app.get("/api/runs/{run_id}", tags=["runs"])
    def run_status(run: dict = Depends(get_run)):
        return run

    @app.post("/api/runs/{run_id}/advance", tags=["runs"], status_code=202, dependencies=[may_run])
    def advance(body: Advance, run: dict = Depends(get_run), key: Optional[str] = key_header, version: Optional[int] = version_header,
                control_owner: Optional[str] = owner_header):
        scope, text = "advance/" + run["run_id"], body.model_dump_json()
        with runner.once(scope, key):
            answer = repo.replay(scope, key, text)
            if answer:
                job = runner.jobs.get(answer["job_id"])
                if job is None:  # it ended since the look, or an earlier server process took it with it
                    answer = repo.replay(scope, key, text)
                    if answer["state"] not in ("done", "failed"):
                        answer = {**answer, "state": "failed", "error_text": "the server restarted before the steps were done"}
            else:
                check_inputs(body.inputs, table_of(run["run_id"]))
                job = runner.advance(run["run_id"], body.steps, body.inputs, control_owner, version,
                                     (lambda doc: repo.remember(scope, key, text, doc)) if key else None)
        if job is not None:
            if body.wait and waiting.acquire(blocking=False):  # when too many wait already, the answer is 202 at once
                try:
                    job.done.wait(120)
                finally:
                    waiting.release()
            answer = job.public()
        if body.wait and answer["state"] == "failed":
            raise fail(409, "conflict", answer.get("error_text") or "the step failed")
        return JSONResponse(answer, 200 if answer["state"] == "done" else 202)

    @app.post("/api/runs/{run_id}/stop", tags=["runs"], status_code=202, dependencies=[may_run])
    def stop(run: dict = Depends(get_run), wait: bool = True, control_owner: Optional[str] = owner_header):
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
        """The points this run was started with. object is an id of /api/model/graph."""
        table = table_of(run["run_id"])
        if table is None:
            return [vars(p) for p in adapter.points()]
        keys = ("name", "direction", "unit", "value_type", "writable")
        more = ("low", "high", "senses", "object", "label")
        return [{**{k: p[k] for k in keys}, **{k: p[k] for k in more if table.profile != profiles.HOUSE and p.get(k) is not None}} for p in table.points.values()]

    @app.get("/api/runs/{run_id}/values", tags=["runs"])
    def values(run: dict = Depends(get_run), point: list[str] = Query([]), source: Optional[Literal["engine", "measured", "input", "override", "applied"]] = None,
               start: Optional[str] = Query(None, alias="from"), end: Optional[str] = Query(None, alias="to"), limit: int = Query(1000, ge=1, le=10000)):
        """Without from and to: the latest value of every point. Times are model times."""
        return repo.values(run["run_id"], point, source, start, end, limit)

    @app.post("/api/runs/{run_id}/inputs", tags=["runs"], dependencies=[may_control])
    def write_inputs(body: Inputs, run: dict = Depends(get_run), key: Optional[str] = key_header, version: Optional[int] = version_header,
                     control_owner: Optional[str] = owner_header):
        if not key:
            raise fail(422, "invalid", "the Idempotency-Key header is required")
        scope, text = "inputs/" + run["run_id"], json.dumps(body.inputs, sort_keys=True)
        with runner.once(scope, key):
            old = repo.replay(scope, key, text)
            if old:
                return old
            check_inputs(body.inputs, table_of(run["run_id"]))
            try:
                answer = runner.write(run["run_id"], body.inputs, control_owner, version)
            except (KeyError, ValueError) as exc:
                raise fail(422, "invalid", str(exc).strip("'\"")) from exc
            repo.remember(scope, key, text, answer)
        return answer

    @app.get("/api/runs/{run_id}/commands", tags=["runs"])
    def commands(run: dict = Depends(get_run)):
        """Every request to the engine in the order it was applied. null released the point; kind stale is a release by the server."""
        return repo.commands(run["run_id"])

    # --- service ---------------------------------------------------------------------------------
    @app.get("/health", tags=["service"])
    def health():
        h = adapter.health()
        try:
            active, problem = model_workspace.active_revision(), None
            weather = catalog.weather_summary(active.get("weather_sha256"))
        except StoreError as exc:
            active, problem = None, str(exc)
            weather = None
        ok = h.ok and active is not None
        viewer = (VIEWER / "index.html").is_file()
        return JSONResponse({
            "ok": ok, "detail": problem or h.detail, "version": VERSION, "engine": adapter.engine, "engine_version": adapter.engine_version,
            "model_sha256": active and active["sha256"], "active_revision": active and active["revision"], "active_token": active and active["token"], "calibrated_sha256": default["sha256"],
            "active_runs": len(runner.threads), "max_runs": runner.max_runs, "viewer": viewer,
            "weather": weather, "auth": gate.public()["mode"], "clock": clock.CONVENTION,
            "defaults": {"step_seconds": catalog.default_step_seconds(), "clock_mode": "realtime"},
            "io_map": "/api/model/io_map",
            "agent": "/api/agent",
            "demo": "/api/demo",
            "controllers": "/api/controllers",
            "config": "/api/config",
        }, 200 if ok else 503)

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
