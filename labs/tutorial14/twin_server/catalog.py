"""Catalog of models, controllers and weather for the Lesson 14 demo API."""
from __future__ import annotations

import os
from typing import Any

from . import model
from .weather_label import from_epw_header

# id is stored on each run (controller_id). runs_on tells humans and agents where the algorithm executes.
CONTROLLERS: list[dict[str, Any]] = [
    {
        "id": "energyplus_builtin",
        "label": "EnergyPlus built-in thermostat",
        "runs_on": "twin_host",
        "algorithm": "Dual setpoint schedules in house.idf (21 °C heat / 24 °C cool); API setpoints drive actuators.",
        "select_on": "POST /api/runs with controller_id energyplus_builtin (default).",
        "compose_profile": None,
    },
    {
        "id": "cdl_edge_hook",
        "label": "CDL (edge hook)",
        "runs_on": "edge_device",
        "algorithm": "Hand-written JavaScript port of Lesson 2 CDL (thermostat_core.js); hook reads zone temp and writes twin inputs.",
        "select_on": "POST /api/runs with controller_id cdl_edge_hook; the eplus-twin hook on the edge device (external clock or live).",
        "compose_profile": None,
    },
    {
        "id": "cdl_python",
        "label": "CDL (Python)",
        "runs_on": "twin_host",
        "algorithm": "Same thermostat as thermostat_core.js, executed inside the twin server each step.",
        "select_on": "POST /api/runs with controller_id cdl_python (batch or realtime on the twin host).",
        "compose_profile": None,
    },
    {
        "id": "cdl_compose",
        "label": "CDL (compose sidecar)",
        "runs_on": "controller_cdl_container",
        "algorithm": "Same CDL as thermostat_core.js, in controller_service.py; HTTP client that calls /advance on an external-clock run.",
        "select_on": "docker compose --profile cdl; the sidecar posts controller_id cdl_compose when it creates the twin run.",
        "compose_profile": "cdl",
    },
    {
        "id": "fmu_native",
        "label": "CDL FMU (host)",
        "runs_on": "client_host",
        "algorithm": "Lesson 2 HeatingThermostat.fmu via FMPy on the same machine that runs controller_service.py; HTTP client of the twin.",
        "select_on": "controller_service.py --run --backend fmu on Windows or Linux (not inside the compose container); clock_mode external and controller_id fmu_native.",
        "compose_profile": None,
    },
    {
        "id": "fmu_compose",
        "label": "CDL FMU (compose container)",
        "runs_on": "controller_fmu_container",
        "algorithm": "Same FMU via FMPy in the controller-fmu Docker service; decides heat/cool and writes twin inputs each minute.",
        "select_on": "docker compose --profile fmu; controller_id fmu_compose on the external-clock run the container creates.",
        "compose_profile": "fmu",
    },
]

CONTROLLER_BY_ID = {c["id"]: c for c in CONTROLLERS}
DEFAULT_CONTROLLER = "energyplus_builtin"
EXTERNAL_CLIENT_IDS = frozenset({"cdl_compose", "fmu_compose", "fmu_native"})
EDGE_CLIENT_IDS = frozenset({"cdl_edge_hook"})


def validate_controller_clock(controller_id: str, clock_mode: str) -> str | None:
    if controller_id in EXTERNAL_CLIENT_IDS and clock_mode != "external":
        return f"controller_id {controller_id} needs clock_mode external (the client calls /advance)"
    if controller_id == "cdl_python" and clock_mode == "external":
        return "controller_id cdl_python runs on the twin host; use batch or realtime"
    if controller_id in EDGE_CLIENT_IDS and clock_mode == "batch":
        return "controller_id cdl_edge_hook runs on the edge device; use external or realtime"
    return None


def weather_summary() -> dict[str, str]:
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
    fmu_url = os.environ.get("CONTROLLER_FMU_URL", "").rstrip("/")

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

    return {"cdl_compose": probe(cdl_url), "fmu_compose": probe(fmu_url)}


def controller_public(controller_id: str) -> dict[str, Any]:
    row = CONTROLLER_BY_ID.get(controller_id, CONTROLLER_BY_ID[DEFAULT_CONTROLLER])
    return {"controller_id": controller_id, **{k: row[k] for k in ("label", "runs_on", "algorithm", "compose_profile")}}


def demo_bundle(adapter, default_model: dict, viewer_ok: bool, active_runs: int, max_runs: int, version: str) -> dict[str, Any]:
    h = adapter.health()
    return {
        "version": version,
        "engine": {"ok": h.ok, "detail": h.detail, "name": adapter.engine, "engine_version": adapter.engine_version},
        "weather": weather_summary(),
        "models": [default_model],
        "controllers": CONTROLLERS,
        "sidecars": sidecar_status(),
        "viewer": {
            "available_on_twin_host": viewer_ok,
            "twin_host_path": "/viewer/",
            "edge_app": "energyplus-twin",
            "builtin_page_thermostat": "energyplus_builtin",
            "edge_page_thermostat": "cdl_edge_hook",
        },
        "control_sources": [
            {"id": "energyplus_builtin", "summary": "Twin host schedules plus HTTP setpoint actuators."},
            {"id": "cdl_python", "summary": "CDL on the twin host inside the API process."},
            {"id": "cdl_edge_hook", "summary": "CDL on an edge device; calls the twin API (remote twin URL supported)."},
            {"id": "field_mirror", "summary": "Field BAS owns equipment; the viewer reads the network only (?control=field on the page)."},
            {"id": "api_external", "summary": "External-clock client owns /advance; browser is view-only for that run."},
        ],
        "active_runs": active_runs,
        "max_runs": max_runs,
    }