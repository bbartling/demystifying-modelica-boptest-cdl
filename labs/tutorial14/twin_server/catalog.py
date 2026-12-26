"""Catalog of models, controllers and weather for the Lesson 14 demo API."""
from __future__ import annotations

import os
from typing import Any

from . import model

# id is stored on each run (controller_id). runs_on tells humans and agents where the algorithm executes.
CONTROLLERS: list[dict[str, Any]] = [
    {
        "id": "energyplus_builtin",
        "label": "EnergyPlus built-in thermostat",
        "runs_on": "twin_host",
        "algorithm": "Dual setpoint schedules in house.idf (21 °C heat / 24 °C cool); API setpoints drive actuators.",
        "select_on": "POST /v1/runs with controller_id energyplus_builtin (default). Used by /viewer/ on the twin host.",
        "compose_profile": None,
    },
    {
        "id": "cdl_edge_hook",
        "label": "CDL (edge hook)",
        "runs_on": "edge_device",
        "algorithm": "Hand-written JavaScript port of Lesson 2 CDL (thermostat_core.js); hook reads zone temp and writes twin inputs.",
        "select_on": "POST /v1/runs with controller_id cdl_edge_hook; the eplus-twin hook on the edge device (external clock or live).",
        "compose_profile": None,
    },
    {
        "id": "cdl_python",
        "label": "CDL (Python)",
        "runs_on": "twin_host",
        "algorithm": "Same thermostat as thermostat_core.js, executed inside the twin server each step.",
        "select_on": "POST /v1/runs with controller_id cdl_python (batch or realtime on the twin host, or from the /viewer/ controller picker).",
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
        "id": "fmu_compose",
        "label": "CDL FMU (compose sidecar)",
        "runs_on": "controller_fmu_container",
        "algorithm": "Lesson 2 HeatingThermostat.fmu via FMPy; decides heat/cool and writes twin inputs each minute.",
        "select_on": "docker compose --profile fmu; the sidecar posts controller_id energyplus_builtin on an external-clock run (do not pass fmu_compose to POST /v1/runs).",
        "compose_profile": "fmu",
    },
]

CONTROLLER_BY_ID = {c["id"]: c for c in CONTROLLERS}
DEFAULT_CONTROLLER = "energyplus_builtin"


def weather_summary() -> dict[str, str]:
    meta = model.calibration()["model"]
    fn = meta["weather_file"]
    location = "Chicago O'Hare, IL"
    try:
        epw = model.weather_file()
        if epw.is_file():
            fields = epw.read_text(encoding="utf-8", errors="replace").splitlines()[0].split(",")
            if fields[0] == "LOCATION" and len(fields) > 3:
                city, state = fields[1].strip(), fields[3].strip()
                city = city.replace(" Intl AP", "").replace(" International Airport", "")
                location = f"{city}, {state}" if state else city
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
            "available": viewer_ok,
            "builtin_page_thermostat": "energyplus_builtin",
            "edge_page_thermostat": "cdl_edge_hook",
        },
        "active_runs": active_runs,
        "max_runs": max_runs,
    }