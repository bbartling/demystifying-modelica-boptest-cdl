"""Single JSON document agents read first."""
from __future__ import annotations

import json
from pathlib import Path

from . import api_diagnosis, api_storage, auth, catalog, model


def permissions(routes) -> list[dict]:
    """Every call with the permission that the route itself asks for."""
    out = []
    for route in routes:
        if not getattr(route, "methods", None) or not route.path.startswith("/api") or not getattr(route, "dependant", None):
            continue
        scopes = [d.call.scope for d in route.dependant.dependencies if hasattr(d.call, "scope")]
        need = scopes[0] if scopes else "read"
        out += [{"call": f"{method} {route.path}", "permission": need, "roles": [r for r, has in auth.ROLES.items() if need in has]} for method in sorted(route.methods - {"HEAD", "OPTIONS"})]
    return out


# A step is complete by itself: {name} stands for a value that an earlier step took, or for what the caller brings.
WORKFLOW = [
    {"step": "import", "call": "POST /api/model/imports", "body": {"kind": "fresh", "model": {"name": "building.idf", "text": "{idf_text}"}}, "take": {"import_id": "id"},
     "gives": "the original files, kept as they are. Add weather {name, text} for an EPW. The active model stays. With the finding `version`, GET and then POST /api/model/imports/{id}/conversion before the next step"},
    {"step": "stage import", "call": "POST /api/model/imports/{import_id}/candidate", "take": {"candidate_id": "id"}, "gives": "a candidate; the active model stays"},
    {"step": "inspect", "call": "GET /api/model/physics/answers", "query": {"version": "candidate:{candidate_id}"}, "gives": "per zone, surface, layer and sensor: what is declared, valid, effective and unknown, with evidence; experiments that can run"},
    {"step": "settings", "call": "GET /api/model/physics", "query": {"version": "candidate:{candidate_id}"}, "take": {"steps_now": "facts.timestep.answer.declared_per_hour"}, "gives": "every setting with its allowed values, and findings"},
    {"step": "preview", "call": "POST /api/model/physics/preview", "body": {"version": "candidate:{candidate_id}", "changes": "{changes}"}, "take": {"sha256": "before_sha256"}, "gives": "the text difference, and whether the calibration score ends"},
    {"step": "stage change", "call": "POST /api/model/physics/stage", "body": {"version": "candidate:{candidate_id}", "changes": "{changes}", "expected_sha256": "{sha256}"}, "take": {"candidate_id": "id"}, "gives": "a second candidate with the change"},
    {"step": "check", "call": "POST /api/model/candidates/{candidate_id}/check", "gives": "readiness, findings with line and recommendation, and a short simulation. Repeat inspect: the basis is then engine"},
    {"step": "publish", "call": "POST /api/model/candidates/{candidate_id}/publish", "gives": "a new active model, only after the check passed. It stops running runs unless reset_runs=false; ask the owner first"},
    {"step": "run", "call": "POST /api/runs", "body": {"clock_mode": "external", "config": {"start_at": "07-15T12:00"}}, "take": {"run_id": "run_id"}, "gives": "a run that waits for steps"},
    {"step": "advance", "call": "POST /api/runs/{run_id}/advance", "body": {"steps": 3, "wait": True}, "gives": "values of each point after the steps"},
    {"step": "stop", "call": "POST /api/runs/{run_id}/stop", "gives": "a finished run with its manifest"},
    {"step": "repeat", "call": "POST /api/runs/{run_id}/reproduce", "take": {"other_id": "run_id"}, "gives": "the same run again from its stored inputs"},
    {"step": "compare runs", "call": "GET /api/runs/{run_id}/compare/{other_id}", "gives": "differences of both runs, when the second has ended"},
    {"step": "revert", "call": "POST /api/model/revert", "body": {"version_id": "baseline"}, "gives": "an earlier version with its weather file; history stays"},
]


def steps(routes, workflow=None) -> list[dict]:
    need = {p["call"]: p for p in permissions(routes)} if routes else {}
    return [{**s, **{k: need[s["call"]][k] for k in ("permission", "roles") if s["call"] in need}} for s in (WORKFLOW if workflow is None else workflow)]


def bundle(*, version: str, base_url: str = "", viewer: bool = False, openapi: bool = True, routes=()) -> dict:
    base = base_url.rstrip("/")
    step = catalog.default_step_seconds()
    return {
        "schema": "energyplus-twin-agent/v1",
        "calibration": json.loads((Path(__file__).resolve().parents[1] / "data" / "calibration_policy.json").read_text(encoding="utf-8")),
        "service_version": version,
        "title": "Generic EnergyPlus simulation service",
        "summary": "Run a calibrated house IDF behind a stable HTTP API. Control logic stays outside the container.",
        "bootstrap": {
            "docker_compose": "docker compose -f energyplus-twin/docker-compose.yml up --build",
            "health_wait": f"{base}/health" if base else "http://127.0.0.1:5010/health",
            "viewer": f"{base}/viewer/" if base and viewer else "/viewer/",
            "docs": f"{base}/docs" if base else "/docs",
            "defaults": {"step_seconds": step, "clock_mode": "realtime"},
        },
        "cli": {
            "module": "python -m twin_server.cli",
            "commands": ["bootstrap", "health", "validate-idf", "apply-idf", "history", "revert", "compare", "reset-model",
                         "check-idf", "import-model", "model-export", "graph", "run-manifest", "run-control", "run-reproduce", "run-compare", "run-airside", "traces", "trace-add", "trace", "forecasts", "forecast-start", "forecast", "forecast-resume", "forecast-cancel",
                         "physics", "physics-answers", "score", "identity", "physics-preview", "physics-stage", "experiments", "experiment", "experiment-start", "experiment-cancel", "identifiability", "calibration-tiers", "uncertainty", "residuals",
                         "model-downgrade", "model-status", "model-backup", "model-restore", "model-import", "model-init", "model-prune"],
        },
        "api": {
            "demo": "/api/demo",
            "openapi": "/openapi.json" if openapi else "/docs",
            "io_map": "/api/model/io_map",
            "heat_transfer": "/api/model/heat-transfer",
            "idf": "/api/model/idf",
            "weather": "/api/model/weather",
            "validate": "POST /api/model/validate",
            "apply": "POST /api/model/apply",
            "history": "/api/model/history",
            "stale_edit_guard": "send active_token of the history as If-Match-Version on apply, revert and candidates",
            "revert": "POST /api/model/revert",
            "compare": "GET /api/model/compare?a=&b=",
            "candidates": "/api/model/candidates",
            "publish_candidate": "POST /api/model/candidates/{candidate_id}/publish",
            "graph": "/api/model/graph",
            "graph_changes": "/api/model/graph/changes?before=&after=",
            "surface_points": "/api/model/points",
            "surface_points_preview": "POST /api/model/points/preview",
            "surface_points_choose": "PUT /api/model/points",
            "hvac_questions": "/api/model/plausibility?version=&run_id=",
            "air_and_water": "/api/model/flow",
            "check": "POST /api/model/check",
            "report": "/api/model/report",
            "export": "/api/model/export",
            "imports": "/api/model/imports",
            "candidate_check": "POST /api/model/candidates/{candidate_id}/check",
            "physics": "/api/model/physics",
            "physics_answers": "/api/model/physics/answers",
            "physics_sensor": "/api/model/physics/sensor?zone=&location=",
            "score": "/api/model/score",
            "verify_calibration": "POST /api/model/imports/{import_id}/verify-calibration",
            "identity": "/api/model/identity",
            "geometry": "/api/model/geometry",
            "physics_catalog": "/api/physics/catalog",
            "physics_preview": "POST /api/model/physics/preview",
            "physics_stage": "POST /api/model/physics/stage",
            "experiments": "/api/experiments",
            "timesteps": "POST /api/experiments/timesteps",
            "engineering_report": "/api/model/engineering-report?version=&experiment_id=",
            "identifiability": "POST /api/calibration/identifiability",
            "calibration_tiers": "/api/calibration/tiers",
            "calibration_start": "/api/calibration/start?version=",
            "calibration_bills": "/api/calibration/bills",
            "calibration_bills_add": "POST /api/calibration/bills",
            "calibration_plans": "/api/calibration/plans",
            "calibration_plan_add": "POST /api/calibration/plans",
            "calibration_plan": "/api/calibration/plans/{plan_id}",
            "calibration_fit_start": "POST /api/calibration/plans/{plan_id}/fit",
            "calibration_fits": "/api/calibration/fits",
            "calibration_fit": "/api/calibration/fits/{fit_id}",
            "calibration_candidate": "POST /api/calibration/fits/{fit_id}/candidate",
            "uncertainty": "/api/uncertainty",
            "residuals": "POST /api/uncertainty/residuals",
            "run_manifest": "/api/runs/{run_id}/manifest",
            "run_control": "/api/runs/{run_id}/control",
            "run_reproduce": "POST /api/runs/{run_id}/reproduce",
            "run_compare": "/api/runs/{run_id}/compare/{other_id}",
            "run_airside": "/api/runs/{run_id}/airside",
            "traces": "/api/traces",
            "trace_add": "POST /api/traces",
            "trace": "/api/traces/{trace_id}?version=",
            "forecasts": "/api/forecasts",
            "forecast_start": "POST /api/forecasts",
            "forecast": "/api/forecasts/{forecast_id}",
            "forecast_zones": "/api/forecasts/{forecast_id}/zones?first=&limit=&zone=",
            "live_latest": "/api/live/latest",
            "live_zones": "/api/live/zones?minutes=&zone=",
            "live_ahead": "/api/live/ahead",
            "live_look_ahead": "POST /api/live/ahead",
            "live_storage": "/api/live/storage",
            "live_segments": "/api/live/storage/segments?before=&limit=",
            "live_storage_policy": "PUT /api/live/storage/policy",
            "live_export": "POST /api/live/storage/export",
            "live_archive_verify": "POST /api/live/storage/archives/{archive_id}/verify",
            "live_archive_copy": "POST /api/live/storage/archives/{archive_id}/copy",
            "live_segment_close": "POST /api/live/segment/close",
            "live_cleanup_plan": "POST /api/live/storage/cleanup/plan",
            "live_cleanup_apply": "POST /api/live/storage/cleanup/apply",
            "calibration_repeat_preview": "/api/calibration/imports/{import_id}/repeat",
            "calibration_repeat_start": "POST /api/calibration/imports/{import_id}/repeat",
            "calibration_repeats": "/api/calibration/repeats?import_id=",
            "calibration_repeat": "/api/calibration/repeats/{repeat_id}",
            "run_zones": "/api/runs/{run_id}/zones?first=&limit=",
            "forecast_series": "/api/forecasts/{forecast_id}/series?point=",
            "forecast_commands": "/api/forecasts/{forecast_id}/commands",
            "forecast_step": "/api/forecasts/{forecast_id}/steps/{k}",
            "forecast_graph": "/api/forecasts/{forecast_id}/graph",
            "forecast_resume": "POST /api/forecasts/{forecast_id}/resume",
            "diagnosis_references": "/api/diagnosis/references",
            "diagnosis_reference_add": "POST /api/diagnosis/references",
            "diagnosis_reference": "/api/diagnosis/references/{reference_id}",
            "forecast_events": "/api/forecasts/{forecast_id}/events?reference=&limit=&cursor=",
            "forecast_diagnosis": "/api/forecasts/{forecast_id}/diagnosis?reference=",
            "forecast_equipment": "/api/forecasts/{forecast_id}/equipment/{equipment_id}?k=",
            "run_equipment": "/api/runs/{run_id}/equipment/{equipment_id}",
            "storage": "/api/storage",
            "storage_policy": "/api/storage/policy",
            "storage_export": "POST /api/storage/export",
            "storage_archives": "/api/storage/archives",
            "storage_archive_verify": "POST /api/storage/archives/{archive_id}/verify",
            "storage_archive_copy": "POST /api/storage/archives/{archive_id}/copy",
            "storage_cleanup_plan": "POST /api/storage/cleanup/plan",
            "storage_cleanup_apply": "POST /api/storage/cleanup/apply",
            "runs_reset": "POST /api/runs/reset",
            "config": "/api/config",
            "sources": "/api/sources",
        },
        "workflow": steps(routes),
        "workflow_reading": "Replace {name} in call, query and body with a value that you bring (idf_text, changes) or that take names in an earlier answer. A path in take is a field of the answer; in a list, the row with that id.",
        "sensitivity": "GET /api/model/physics/answers gives ready bodies under experiments; send one to POST /api/experiments and read GET /api/experiments/{experiment_id}. Differences there are between simulations, not measurements.",
        "forecast": "Send a recording to POST /api/traces, look at bindings in GET /api/traces/{trace_id}, then POST /api/forecasts. Only claim causal is a forecast; retrospective used weather that was not known yet, conditional assumed weather. origin says whether the data is synthetic.",
        "diagnosis": {"reading": api_diagnosis.READING, "steps": steps(routes, api_diagnosis.STEPS)},
        "calibration_workbench": "GET /api/calibration/start says whether a claimed calibration has to be verified first, and the next call. Then POST /api/calibration/bills, POST /api/calibration/plans with a holdout, POST /api/calibration/plans/{plan_id}/fit and, after reading improves_holdout and the warnings, POST /api/calibration/fits/{fit_id}/candidate. Bills support at most two numbers. A calibrated import can be repeated: show GET /api/calibration/imports/{import_id}/repeat to a person and start with its preview_sha256. A repetition is no holdout. A plan never changes, and a holdout that was looked at before is named in the next plan.",
        "storage": {"reading": api_storage.READING, "cli": "python -m twin_server.retention report|export|verify|read|copy|plan|apply", "live": "Live predictions have a budget and archives of their own under /api/live/storage. level paused means that they stopped for lack of room and go on by themselves"},
        "permissions": permissions(routes),
        "roles": {role: list(scopes) for role, scopes in auth.ROLES.items()},
        "rules": ["Never change the active model without a candidate and its check.", "A solver or a timestep is never fitted to measurements.", "Say that something is unknown when the answer says so; do not fill it in.", "A solver that agrees with another solver is not proven right.", "A verified score counts only for the text, weather, EnergyPlus and bills of its receipt.", "Ask /api/calibration/identifiability before fitting parameters.",
                  "Do not name a fault from a residual. Name the test that would decide.", "Every answer here comes from stored data and rules. No language model is needed."],
        "paths": {
            "idf_file": "energyplus-twin/model/house.idf",
            "io_map_file": "energyplus-twin/model/io_map.json",
            "model_store": "TWIN_MODEL_DB; /data/models.db in the container, energyplus-twin/data/model_workspace/models.db in a checkout",
        },
        "errors": {"shape": {"error": "code", "detail": "human message"}, "http": {"invalid": 422, "conflict": 409, "stale version": 412, "model store": 503, "unauthorized": 401, "role too low": 403}},
    }
