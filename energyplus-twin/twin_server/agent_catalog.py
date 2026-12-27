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
                         "model-status", "model-backup", "model-restore", "model-import", "model-init", "model-prune"],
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
            "runs_reset": "POST /api/runs/reset",
            "config": "/api/config",
            "sources": "/api/sources",
        },
        "paths": {
            "idf_file": "energyplus-twin/model/house.idf",
            "io_map_file": "energyplus-twin/model/io_map.json",
            "model_store": "TWIN_MODEL_DB; /data/models.db in the container, energyplus-twin/data/model_workspace/models.db in a checkout",
        },
        "errors": {"shape": {"error": "code", "detail": "human message"}, "http": {"invalid": 422, "conflict": 409, "stale version": 412, "model store": 503, "unauthorized": 401}},
    }
