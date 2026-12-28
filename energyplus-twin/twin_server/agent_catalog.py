"""Single JSON document agents read first."""
from __future__ import annotations

import json
from pathlib import Path

from . import catalog, model


def bundle(*, version: str, base_url: str = "", viewer: bool = False, openapi: bool = True) -> dict:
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
                         "check-idf", "import-model", "model-export", "graph", "run-manifest", "run-control", "run-reproduce", "run-compare",
                         "physics", "physics-preview", "physics-stage", "experiments", "experiment", "experiment-start", "experiment-cancel", "identifiability", "calibration-tiers", "uncertainty", "residuals",
                         "model-downgrade", "model-status", "model-backup", "model-restore", "model-import", "model-init", "model-prune"],
        },
        "api": {
            "demo": "/api/demo",
            "openapi": "/openapi.json" if openapi else "/docs",
            "io_map": "/api/model/io_map",
            "heat_transfer": "/api/model/heat-transfer",
            "idf": "/api/model/idf",
            "validate": "POST /api/model/validate",
            "apply": "POST /api/model/apply",
            "history": "/api/model/history",
            "stale_edit_guard": "send active_token of the history as If-Match-Version on apply, revert and candidates",
            "revert": "POST /api/model/revert",
            "compare": "GET /api/model/compare?a=&b=",
            "candidates": "/api/model/candidates",
            "publish_candidate": "POST /api/model/candidates/{candidate_id}/publish",
            "graph": "/api/model/graph",
            "check": "POST /api/model/check",
            "report": "/api/model/report",
            "export": "/api/model/export",
            "imports": "/api/model/imports",
            "candidate_check": "POST /api/model/candidates/{candidate_id}/check",
            "physics": "/api/model/physics",
            "physics_catalog": "/api/physics/catalog",
            "physics_preview": "POST /api/model/physics/preview",
            "physics_stage": "POST /api/model/physics/stage",
            "experiments": "/api/experiments",
            "identifiability": "POST /api/calibration/identifiability",
            "calibration_tiers": "/api/calibration/tiers",
            "uncertainty": "/api/uncertainty",
            "residuals": "POST /api/uncertainty/residuals",
            "run_manifest": "/api/runs/{run_id}/manifest",
            "run_control": "/api/runs/{run_id}/control",
            "run_reproduce": "POST /api/runs/{run_id}/reproduce",
            "run_compare": "/api/runs/{run_id}/compare/{other_id}",
            "runs_reset": "POST /api/runs/reset",
            "config": "/api/config",
            "sources": "/api/sources",
        },
        "workflow": [
            {"step": "inspect", "call": "GET /api/model/physics", "gives": "settings that count, findings, and answers with evidence under facts"},
            {"step": "propose", "call": "POST /api/model/physics/stage or POST /api/model/candidates", "gives": "a candidate; the active model stays"},
            {"step": "validate", "call": "POST /api/model/candidates/{candidate_id}/check", "gives": "findings with line and recommendation, and a short simulation"},
            {"step": "simulate", "call": "POST /api/experiments", "gives": "variants over the same period, in the background"},
            {"step": "preview", "call": "POST /api/model/physics/preview", "gives": "text difference, and whether the calibration ends"},
            {"step": "compare", "call": "GET /api/experiments/{experiment_id}", "gives": "differences between simulations; none of them is a measurement"},
            {"step": "publish", "call": "POST /api/model/candidates/{candidate_id}/publish", "gives": "a new active model, only after the check passed"},
            {"step": "revert", "call": "POST /api/model/revert", "gives": "an earlier version; history stays"},
        ],
        "rules": ["Never change the active model without a candidate and its check.", "A solver that agrees with another solver is not proven right.", "Ask /api/calibration/identifiability before fitting parameters.",
                  "Do not name a fault from a residual. Name the test that would decide.", "Every answer here comes from stored data and rules. No language model is needed."],
        "paths": {
            "idf_file": "energyplus-twin/model/house.idf",
            "io_map_file": "energyplus-twin/model/io_map.json",
            "model_store": "TWIN_MODEL_DB; /data/models.db in the container, energyplus-twin/data/model_workspace/models.db in a checkout",
        },
        "errors": {"shape": {"error": "code", "detail": "human message"}, "http": {"invalid": 422, "conflict": 409, "stale version": 412, "model store": 503, "unauthorized": 401}},
    }
