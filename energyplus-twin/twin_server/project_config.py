"""Single Pydantic source for twin project settings, site/weather checks, and agent-facing JSON Schema."""
from __future__ import annotations

import json
import os
import re
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from . import model
from .weather_label import from_epw_header

CONFIG_PATH = model.LAB / "data" / "project_config.json"
SOURCES_DIR = model.LAB / "data" / "sources"
_MISMATCH_DEG = 0.35


class SimulationMode(str, Enum):
    energyplus_only = "energyplus_only"
    modelica_only = "modelica_only"
    mixed = "mixed"


class HandoffMode(str, Enum):
    monitor_readonly = "monitor_readonly"
    propose_calibration = "propose_calibration"


class AlgorithmHost(str, Enum):
    energyplus = "energyplus"
    modelica = "modelica"
    iot_edge = "iot_edge"
    external_controller = "external_controller"
    fmu_cosim = "fmu_cosim"


class AlgorithmSlice(BaseModel):
    role: str
    runs_on: AlgorithmHost
    label: str
    implementation: str
    required_for_mode: list[SimulationMode] = Field(default_factory=list)


class HandoffPolicy(BaseModel):
    mode: HandoffMode = HandoffMode.monitor_readonly
    writes_equipment: bool = False
    note: str = "Live field relays on the viewer stay manual; the twin never drives real equipment without an explicit operator step."


class BuildingSite(BaseModel):
    label: str = "Chicago O'Hare area (course example)"
    latitude: float | None = None
    longitude: float | None = None
    time_zone_hours: float | None = None
    elevation_m: float | None = None
    idf_site_name: str | None = None


class WeatherRef(BaseModel):
    epw_file: str
    station_label: str = ""
    latitude: float | None = None
    longitude: float | None = None
    time_zone_hours: float | None = None
    kind: str = "TMY3 typical meteorological year"
    source: str = "EnergyPlus WeatherData in the twin image"


class TwinProjectConfig(BaseModel):
    simulation_mode: SimulationMode = SimulationMode.energyplus_only
    handoff: HandoffPolicy = Field(default_factory=HandoffPolicy)
    building: BuildingSite = Field(default_factory=BuildingSite)
    weather: WeatherRef | None = None
    algorithms: list[AlgorithmSlice] = Field(default_factory=list)
    fmu_required: bool = False
    modelica_solver_available: bool = False

    model_config = {"extra": "forbid"}


def _parse_idf_site(idf: str) -> BuildingSite:
    m = re.search(
        r"Site:Location,\s*\n\s*([^,\n]+),\s*\n\s*([-\d.]+),\s*([-\d.]+),\s*([-\d.]+),\s*([-\d.]+);",
        idf,
        re.I,
    )
    if not m:
        raise ValueError("IDF has no Site:Location block")
    name, lat, lon, tz, elev = m.groups()
    return BuildingSite(
        label=name.strip(),
        idf_site_name=name.strip(),
        latitude=float(lat),
        longitude=float(lon),
        time_zone_hours=float(tz),
        elevation_m=float(elev),
    )


def _weather_from_epw() -> WeatherRef:
    meta = model.calibration()["model"]
    fn = meta["weather_file"]
    label = "Chicago O'Hare, IL"
    lat = lon = tz = elev = None
    try:
        epw = model.weather_file()
        if epw.is_file():
            lines = epw.read_text(encoding="utf-8", errors="replace").splitlines()
            label = from_epw_header(lines[0])
            if lines[0].startswith("LOCATION"):
                parts = lines[0].split(",")
                lat, lon, tz, elev = float(parts[6]), float(parts[7]), float(parts[8]), float(parts[9])
    except (OSError, RuntimeError, ValueError, IndexError):
        pass
    return WeatherRef(
        epw_file=fn,
        station_label=label,
        latitude=lat,
        longitude=lon,
        time_zone_hours=tz,
    )


def _site_weather_mismatch(site: BuildingSite, weather: WeatherRef) -> dict[str, Any] | None:
    if site.latitude is None or weather.latitude is None:
        return None
    dlat = abs(site.latitude - weather.latitude)
    dlon = abs(site.longitude - weather.longitude)  # type: ignore[operator]
    dtz = abs((site.time_zone_hours or 0) - (weather.time_zone_hours or 0))
    if dlat <= _MISMATCH_DEG and dlon <= _MISMATCH_DEG and dtz < 0.01:
        return None
    return {
        "kind": "site_weather_location",
        "message": "Site:Location in the IDF and the EPW station differ beyond the configured tolerance.",
        "idf": {
            "name": site.idf_site_name,
            "latitude": site.latitude,
            "longitude": site.longitude,
            "time_zone_hours": site.time_zone_hours,
        },
        "epw": {
            "file": weather.epw_file,
            "label": weather.station_label,
            "latitude": weather.latitude,
            "longitude": weather.longitude,
            "time_zone_hours": weather.time_zone_hours,
        },
        "tolerance_deg": _MISMATCH_DEG,
    }


def _default_algorithms() -> list[AlgorithmSlice]:
    return [
        AlgorithmSlice(
            role="envelope_and_hvac_physics",
            runs_on=AlgorithmHost.energyplus,
            label="Envelope, PTHP, fans",
            implementation="EnergyPlus house.idf on the twin host",
            required_for_mode=[SimulationMode.energyplus_only, SimulationMode.mixed],
        ),
        AlgorithmSlice(
            role="zone_thermostat",
            runs_on=AlgorithmHost.iot_edge,
            label="CDL thermostat",
            implementation="thermostat_core.js on an edge hook or HTTP client (see examples/ and course Lesson 10)",
            required_for_mode=[SimulationMode.energyplus_only, SimulationMode.mixed, SimulationMode.modelica_only],
        ),
        AlgorithmSlice(
            role="full_building_modelica",
            runs_on=AlgorithmHost.modelica,
            label="Modelica house (optional)",
            implementation="Not in the default Docker image; see course Lesson 15 for a separate worker.",
            required_for_mode=[SimulationMode.modelica_only],
        ),
        AlgorithmSlice(
            role="spawn_cosim",
            runs_on=AlgorithmHost.fmu_cosim,
            label="Spawn / FMU co-simulation",
            implementation="docker compose --profile fmu; envelope in EnergyPlus or IDF, CDL or HVAC in FMU.",
            required_for_mode=[SimulationMode.mixed],
        ),
    ]


def _fmu_profile_configured() -> bool:
    return bool(os.environ.get("CONTROLLER_FMU_URL", "").strip()) or (model.LAB / "fmu" / "controller.fmu").is_file()


@lru_cache(maxsize=1)
def load_file_config() -> dict[str, Any]:
    if CONFIG_PATH.is_file():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return {}


def resolved_config() -> TwinProjectConfig:
    """Merge on-disk JSON with live IDF site, EPW weather, and runtime capability flags."""
    raw = load_file_config()
    site = _parse_idf_site(model_workspace_safe_idf())
    weather = _weather_from_epw()
    if not raw.get("building"):
        site.label = weather.station_label or site.idf_site_name or site.label
    building = {**site.model_dump(), **(raw.get("building") or {})}
    cfg = TwinProjectConfig.model_validate(
        {
            **raw,
            "building": building,
            "weather": {**weather.model_dump(), **(raw.get("weather") or {})},
            "algorithms": raw.get("algorithms") or [a.model_dump() for a in _default_algorithms()],
            "modelica_solver_available": os.environ.get("TWIN_MODELICA", "").strip() == "1",
        }
    )
    return cfg.model_copy(
        update={
            "fmu_required": cfg.simulation_mode == SimulationMode.mixed,
            "modelica_solver_available": os.environ.get("TWIN_MODELICA", "").strip() == "1",
        }
    )


def model_workspace_safe_idf() -> str:
    try:
        from . import model_workspace

        model_workspace.ensure_baseline()
        return model_workspace.current_idf()
    except Exception:  # noqa: BLE001 — fallback for tests before workspace init
        return model.calibrated_idf()


def validate_runtime(cfg: TwinProjectConfig) -> list[dict[str, str]]:
    """Human-readable blockers for the selected simulation mode."""
    issues: list[dict[str, str]] = []
    if cfg.simulation_mode == SimulationMode.mixed and not _fmu_profile_configured():
        issues.append(
            {
                "level": "error",
                "code": "fmu_required",
                "detail": "simulation_mode mixed needs an FMU sidecar (docker compose --profile fmu) or fmu/controller.fmu on the host.",
            }
        )
    if cfg.simulation_mode == SimulationMode.modelica_only and not cfg.modelica_solver_available:
        issues.append(
            {
                "level": "info",
                "code": "modelica_not_in_image",
                "detail": "The default twin image runs EnergyPlus only. Modelica-only mode is a design target for a separate worker (course Lesson 15).",
            }
        )
    if cfg.handoff.writes_equipment:
        issues.append(
            {
                "level": "error",
                "code": "handoff_writes_forbidden",
                "detail": "writes_equipment must stay false; equipment control stays operator-gated in the viewer.",
            }
        )
    return issues


def public_bundle() -> dict[str, Any]:
    cfg = resolved_config()
    weather = cfg.weather or _weather_from_epw()
    mismatch = _site_weather_mismatch(cfg.building, weather)
    issues = validate_runtime(cfg)
    runnable = not any(i["level"] == "error" for i in issues)
    return {
        "schema": "energyplus-twin-config/v1",
        "config": cfg.model_dump(mode="json"),
        "weather": weather.model_dump(),
        "building": cfg.building.model_dump(),
        "site_weather_mismatch": mismatch,
        "validation": {"ok": runnable, "issues": issues},
        "sources_index": "/api/sources",
        "json_schema": "/api/config/schema",
    }


def json_schema() -> dict[str, Any]:
    return TwinProjectConfig.model_json_schema()