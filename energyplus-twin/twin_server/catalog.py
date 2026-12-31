"""Catalog for the generic EnergyPlus service demo API."""
from __future__ import annotations

import os
from typing import Any

from . import model
from .weather_label import from_epw_header

SERVICE_CONTROLLER = "energyplus_builtin"
CONTROLLERS: list[dict[str, Any]] = [
    {
        "id": SERVICE_CONTROLLER,
        "label": "EnergyPlus (IDF schedules + API actuators)",
        "runs_on": "client_or_edge",
        "algorithm": "Physics in EnergyPlus; control logic runs outside this service and writes generic inputs.",
        "select_on": "POST /api/runs (controller_id is legacy metadata; control is always external).",
        "compose_profile": None,
    },
]

# Examples that ship in this repo but are not part of the container image.
EXTERNAL_CONTROL_EXAMPLES: list[dict[str, str]] = [
    {
        "id": "generic_timer",
        "summary": "Any host: POST /api/runs/{id}/inputs on your step interval — see examples/edge_client.py.",
    },
    {
        "id": "thermostat_client",
        "summary": "Course Lesson 10 edge hook or examples/cdl_controller.py stepping an external-clock run.",
    },
    {
        "id": "compose_sidecar",
        "summary": "Optional docker compose --profile cdl or fmu: separate HTTP client container.",
    },
]

CONTROLLER_BY_ID = {c["id"]: c for c in CONTROLLERS}
DEFAULT_CONTROLLER = SERVICE_CONTROLLER


def default_step_seconds() -> int:
    raw = (os.environ.get("TWIN_STEP_SECONDS") or "60").strip()
    try:
        step = int(raw)
    except ValueError:
        step = 60
    return max(60, step - step % 60)


def validate_controller_clock(_controller_id: str, _clock_mode: str) -> str | None:
    return None


def weather_summary(weather_sha: str | None = None) -> dict[str, str]:
    if weather_sha:
        from . import model_workspace, project_config

        ref = project_config._weather_from_epw(model_workspace.ensure_baseline().blob(weather_sha))
        return {"file": ref.epw_file, "location": ref.station_label, "kind": ref.kind, "source": ref.source}
    meta = model.calibration()["model"]
    fn = meta["weather_file"]
    location = "Chicago O'Hare, IL"
    try:
        epw = model.weather_file()
        if epw.is_file():
            first = epw.read_text(encoding="utf-8", errors="replace").splitlines()[0]
            location = from_epw_header(first)
    except (OSError, RuntimeError, ValueError):
        pass
    return {
        "file": fn,
        "location": location,
        "kind": "TMY3 typical meteorological year",
        "source": "EnergyPlus WeatherData directory in the twin Docker image",
    }


def sidecar_status() -> dict[str, Any]:
    cdl_url = os.environ.get("CONTROLLER_CDL_URL", "").rstrip("/")

    def probe(url: str) -> dict[str, Any]:
        if not url:
            return {"configured": False, "reachable": False}
        try:
            import urllib.request

            with urllib.request.urlopen(url + "/health", timeout=2) as resp:
                body = resp.read()
            return {"configured": True, "reachable": True, "url": url, "health": __import__("json").loads(body)}
        except Exception as exc:  # noqa: BLE001 — best-effort probe for the demo API
            return {"configured": True, "reachable": False, "url": url, "detail": str(exc)}

    return {"cdl_compose": probe(cdl_url)}


def controller_public(controller_id: str) -> dict[str, Any]:
    row = CONTROLLER_BY_ID.get(controller_id, CONTROLLER_BY_ID[DEFAULT_CONTROLLER])
    return {"controller_id": controller_id or DEFAULT_CONTROLLER, **{k: row[k] for k in ("label", "runs_on", "algorithm", "compose_profile")}}


def demo_bundle(adapter, default_model: dict, viewer_ok: bool, active_runs: int, max_runs: int, version: str) -> dict[str, Any]:
    h = adapter.health()
    step = default_step_seconds()
    return {
        "version": version,
        "engine": {"ok": h.ok, "detail": h.detail, "name": adapter.engine, "engine_version": adapter.engine_version},
        "weather": weather_summary(),
        "models": [default_model],
        "controllers": CONTROLLERS,
        "external_control_examples": EXTERNAL_CONTROL_EXAMPLES,
        "defaults": {"step_seconds": step, "clock_mode": "realtime", "io_map": "/model/io_map.json"},
        "sidecars": sidecar_status(),
        "viewer": {
            "available_on_twin_host": viewer_ok,
            "twin_host_path": "/viewer/",
        },
        "control_sources": [
            {"id": "api_inputs", "summary": "POST /api/runs/{id}/inputs with generic names from model/io_map.json."},
            {"id": "external_advance", "summary": "external clock: client calls /advance each step."},
            {"id": "field_mirror", "summary": "Viewer reads a field sensor only (?control=field); relays stay manual."},
        ],
        "active_runs": active_runs,
        "max_runs": max_runs,
        "agent": "/api/agent",
        "config": "/api/config",
        "sources": "/api/sources",
    }
