"""Single Pydantic source for twin project settings, site/weather checks, and agent-facing JSON Schema."""
from __future__ import annotations

import json
import math
import os
import re
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from . import model
from .weather_label import from_epw_header

CONFIG_PATH = model.LAB / "data" / "project_config.json"
SOURCES_DIR = model.LAB / "data" / "sources"
_MISMATCH_DEG = 0.35
_PLACEHOLDER_SITES = frozenset({"weatherfilelocation", "site", "default"})

CONTROLLER_RUNS_ON: dict[str, dict[str, str]] = {
    "energyplus_builtin": {"host": "energyplus", "label": "EnergyPlus (twin host)", "algorithm": "IDF dual-setpoint + API actuator overrides"},
    "cdl_edge_hook": {"host": "iot_edge", "label": "IoT edge application", "algorithm": "CDL thermostat_core.js in edge hook"},
    "cdl_python": {"host": "twin_host", "label": "Twin host (Python client)", "algorithm": "CDL stepped inside an HTTP client on the twin host"},
}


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
    twin_host = "twin_host"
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
    display_name: str = ""
    latitude: float | None = None
    longitude: float | None = None
    time_zone_hours: float | None = None
    elevation_m: float | None = None
    idf_site_name: str | None = None
    idf_building_name: str | None = None


class WeatherRef(BaseModel):
    epw_file: str
    epw_path: str = ""
    station_label: str = ""
    latitude: float | None = None
    longitude: float | None = None
    time_zone_hours: float | None = None
    kind: str = "TMY3 typical meteorological year"
    source: str = "EnergyPlus WeatherData directory in the twin Docker image"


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
    idf = re.sub(r"![^\r\n]*", "", idf)
    m = re.search(
        r"(?:^|;)\s*Site:Location\s*,\s*([^,;]+),\s*([-+\d.e]+)\s*,\s*([-+\d.e]+)\s*,\s*([-+\d.e]+)\s*,\s*([-+\d.e]+)\s*;",
        idf,
        re.I,
    )
    if not m:
        # A weather-file run can legitimately omit Site:Location.
        site = BuildingSite(idf_building_name=_parse_idf_building(idf))
        site.display_name = _building_display_name(site)
        return site
    name, lat, lon, tz, elev = m.groups()
    bname = _parse_idf_building(idf)
    site = BuildingSite(
        idf_site_name=name.strip(),
        idf_building_name=bname,
        latitude=float(lat),
        longitude=float(lon),
        time_zone_hours=float(tz),
        elevation_m=float(elev),
    )
    site.display_name = _building_display_name(site)
    return site


def _parse_idf_building(idf: str) -> str:
    m = re.search(r"(?:^|;)\s*Building\s*,\s*([^,;]+)[,;]", idf, re.I)
    return m.group(1).strip() if m else "Building"


def _idf_site_is_placeholder(site: BuildingSite) -> bool:
    raw = (site.idf_site_name or "").strip()
    return not raw or raw.lower() in _PLACEHOLDER_SITES


def _site_display_name(site: BuildingSite, weather: WeatherRef | None) -> str:
    if not _idf_site_is_placeholder(site):
        return (site.idf_site_name or "").strip()
    if weather and weather.station_label:
        reason = "a placeholder" if site.idf_site_name else "absent"
        return f"{weather.station_label} (from EPW; IDF Site:Location is {reason})"
    if site.latitude is not None and site.longitude is not None:
        return f"Site {site.latitude:.2f}°, {site.longitude:.2f}°"
    return "Site (see EPW station)"


def _epw_station_differs_from_idf_site(site: BuildingSite, weather: WeatherRef) -> bool:
    if _idf_site_is_placeholder(site):
        return False
    if _site_weather_mismatch(site, weather) is not None:
        return True
    idf = (site.idf_site_name or "").strip().lower()
    label = (weather.station_label or "").strip().lower()
    if not idf or not label:
        return False
    return label not in idf and idf not in label


def _location_presentation(site: BuildingSite, weather: WeatherRef) -> dict[str, Any]:
    """Name and coordinates for the UI — always from the same source (IDF site or EPW)."""
    placeholder = _idf_site_is_placeholder(site)
    if placeholder:
        source, label = "epw", (weather.station_label or "EPW station").strip()
        lat, lon, tz = weather.latitude, weather.longitude, weather.time_zone_hours
    else:
        source, label = "idf", (site.idf_site_name or "").strip()
        lat, lon, tz = site.latitude, site.longitude, site.time_zone_hours
    weather_station: dict[str, Any] | None = None
    if _epw_station_differs_from_idf_site(site, weather):
        weather_station = {
            "label": weather.station_label,
            "latitude": weather.latitude,
            "longitude": weather.longitude,
            "time_zone_hours": weather.time_zone_hours,
        }
    return {
        "site_source": source,
        "idf_site_placeholder": placeholder,
        "site_label": label,
        "latitude": lat,
        "longitude": lon,
        "time_zone_hours": tz,
        "weather_station": weather_station,
    }


def _building_display_name(site: BuildingSite) -> str:
    raw = (site.idf_site_name or "").strip()
    if raw and raw.lower() not in _PLACEHOLDER_SITES:
        return raw
    parts = [site.idf_building_name or "Course little house"]
    if site.latitude is not None and site.longitude is not None:
        parts.append(f"({site.latitude:.2f}°, {site.longitude:.2f}°)")
    return " ".join(parts)


def _weather_from_epw(data: bytes | None = None) -> WeatherRef:
    if data is not None:
        header = data.partition(b"\n")[0].decode("utf-8-sig", errors="replace").strip()
        fields = header.split(",")
        ref = WeatherRef(epw_file="published.epw", source="Published model revision", kind="EPW",
                         station_label="Unknown EPW station")
        if len(fields) >= 9 and fields[0] == "LOCATION" and fields[1].strip():
            ref.station_label = from_epw_header(header)
            ref.kind = fields[4].strip() or "EPW"
            try:
                coords = tuple(float(x) for x in fields[6:9])
                if all(math.isfinite(x) for x in coords):
                    ref.latitude, ref.longitude, ref.time_zone_hours = coords
            except ValueError:
                pass
        return ref
    meta = model.calibration()["model"]
    fn = meta["weather_file"]
    label = "Chicago O'Hare, IL"
    lat = lon = tz = None
    epw_path = ""
    try:
        epw = model.weather_file()
        epw_path = str(epw) if epw.is_file() else ""
        if epw.is_file():
            lines = epw.read_text(encoding="utf-8", errors="replace").splitlines()
            label = from_epw_header(lines[0])
            if lines[0].startswith("LOCATION"):
                parts = lines[0].split(",")
                lat, lon, tz = float(parts[6]), float(parts[7]), float(parts[8])
    except (OSError, RuntimeError, ValueError, IndexError):
        pass
    return WeatherRef(
        epw_file=fn,
        epw_path=epw_path,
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
            "display_name": site.display_name,
            "latitude": site.latitude,
            "longitude": site.longitude,
            "time_zone_hours": site.time_zone_hours,
        },
        "epw": {
            "file": weather.epw_file,
            "path": weather.epw_path,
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
            implementation="EnergyPlus house.idf on the twin host (default image).",
            required_for_mode=[SimulationMode.energyplus_only, SimulationMode.mixed],
        ),
        AlgorithmSlice(
            role="zone_thermostat",
            runs_on=AlgorithmHost.iot_edge,
            label="Zone thermostat (CDL or IDF)",
            implementation="Configured for CDL on an edge hook; twin host viewer uses EnergyPlus built-in unless a client posts CDL inputs.",
            required_for_mode=[SimulationMode.energyplus_only, SimulationMode.mixed, SimulationMode.modelica_only],
        ),
        AlgorithmSlice(
            role="full_building_modelica",
            runs_on=AlgorithmHost.modelica,
            label="Modelica house plant",
            implementation="Lesson 15 LittleHouse stages — not executed in the default Docker image.",
            required_for_mode=[SimulationMode.modelica_only],
        ),
        AlgorithmSlice(
            role="spawn_cosim",
            runs_on=AlgorithmHost.fmu_cosim,
            label="Spawn / FMU co-simulation",
            implementation="Requires docker compose --profile fmu; not available in energyplus_only.",
            required_for_mode=[SimulationMode.mixed],
        ),
    ]


def _fmu_profile_configured() -> bool:
    return bool(os.environ.get("CONTROLLER_FMU_URL", "").strip()) or (model.LAB / "fmu" / "controller.fmu").is_file()


def _mode_implemented(mode: SimulationMode, cfg: TwinProjectConfig) -> bool:
    if mode == SimulationMode.energyplus_only:
        return True
    if mode == SimulationMode.modelica_only:
        return cfg.modelica_solver_available
    return _fmu_profile_configured()


def load_file_config() -> dict[str, Any]:
    if CONFIG_PATH.is_file():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return {}


def resolved_config(active: Any = None) -> TwinProjectConfig:
    raw = load_file_config()
    raw = {k: v for k, v in raw.items() if k != "building"}  # never freeze site label in JSON
    from . import model_workspace

    active = active or model_workspace.resolve("active")
    site = _parse_idf_site(active.text)
    weather = _weather_from_epw(active.weather)
    cfg = TwinProjectConfig.model_validate(
        {
            **raw,
            "building": site.model_dump(),
            "weather": weather.model_dump(),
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


def validate_runtime(cfg: TwinProjectConfig) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    mode = cfg.simulation_mode
    if mode == SimulationMode.mixed and not _fmu_profile_configured():
        issues.append(
            {
                "level": "error",
                "code": "fmu_required",
                "detail": "simulation_mode mixed is not available until an FMU sidecar is configured (compose profile fmu).",
            }
        )
    if mode == SimulationMode.modelica_only and not cfg.modelica_solver_available:
        issues.append(
            {
                "level": "warning",
                "code": "modelica_not_in_image",
                "detail": "Modelica-only mode is not implemented in the default twin image (set TWIN_MODELICA=1 only when a worker exists).",
            }
        )
    if mode == SimulationMode.energyplus_only:
        pass
    if cfg.handoff.writes_equipment:
        issues.append(
            {
                "level": "error",
                "code": "handoff_writes_forbidden",
                "detail": "writes_equipment must stay false; equipment control stays operator-gated in the viewer.",
            }
        )
    return issues


def _calibration_status(snap: Any, adapter: Any) -> dict[str, Any]:
    from . import model_workspace

    decision = model_workspace.score_of(snap, adapter)
    return {
        "matches_guideline14_baseline": decision["applies"] is True and decision["status"] == "reference",
        "score": decision,
        "active_sha256": snap.sha256,
        "active_weather_sha256": snap.weather_sha256,
        "baseline_sha256": model.calibration()["model"]["idf_sha256"],
        "applies_in_mode": "energyplus_only and mixed use this IDF; modelica_only does not score this EnergyPlus file.",
    }


def _algorithm_rows(cfg: TwinProjectConfig, active_controller: str | None) -> list[dict[str, Any]]:
    mode = cfg.simulation_mode
    active = active_controller or "energyplus_builtin"
    active_meta = CONTROLLER_RUNS_ON.get(active, CONTROLLER_RUNS_ON["energyplus_builtin"])
    rows: list[dict[str, Any]] = []
    for a in cfg.algorithms:
        in_mode = not a.required_for_mode or mode in a.required_for_mode
        if not in_mode:
            continue
        runtime = "available"
        if a.role == "envelope_and_hvac_physics":
            runtime = "active" if mode in (SimulationMode.energyplus_only, SimulationMode.mixed) else "not_applicable"
        elif a.role == "full_building_modelica":
            if mode != SimulationMode.modelica_only:
                runtime = "not_applicable"
            elif not cfg.modelica_solver_available:
                runtime = "not_implemented"
            else:
                runtime = "available"
        elif a.role == "spawn_cosim":
            runtime = "not_implemented" if not _fmu_profile_configured() else "available"
        elif a.role == "zone_thermostat":
            if mode == SimulationMode.modelica_only:
                runtime = "not_implemented"
            elif mode == SimulationMode.mixed:
                runtime = "not_implemented" if not _fmu_profile_configured() else "available"
            elif active in ("cdl_edge_hook", "cdl_python"):
                runtime = "active"
            elif active == "energyplus_builtin":
                runtime = "active"
            else:
                runtime = "available"
        row = {
                **a.model_dump(mode="json"),
                "mode": mode.value,
                "runtime_status": runtime,
                "status_label": {
                    "active": "Active for this viewer",
                    "available": "Available (not selected)",
                    "configured_elsewhere": "Configured on edge; not driving this session",
                    "not_implemented": "Not implemented in this image",
                    "not_applicable": "Not used in this simulation mode",
                }[runtime if runtime in ("active", "not_implemented", "not_applicable") else "available"],
        }
        if a.role == "zone_thermostat" and mode == SimulationMode.modelica_only:
            row["runs_on"] = AlgorithmHost.iot_edge.value
            row["implementation"] = (
                "ASHRAE CDL thermostat on the IoT edge (Lesson 2); publishes Boolean uHeat and uCool to "
                "Stage06_Plant (no HeatingThermostat in the plant). Modelica-only is not runnable in the "
                "default twin image."
            )
            row["status_label"] = "Planned (Lesson 15); not runnable in this image"
        elif a.role == "zone_thermostat" and mode == SimulationMode.mixed:
            row["runs_on"] = AlgorithmHost.iot_edge.value
            row["implementation"] = (
                "CDL thermostat on the IoT edge drives heat/cool through the FMU co-simulation sidecar; "
                "EnergyPlus keeps the envelope on the twin host."
            )
        elif a.role == "zone_thermostat" and active == "energyplus_builtin" and mode == SimulationMode.energyplus_only:
            row["runs_on"] = AlgorithmHost.energyplus.value
            row["implementation"] = "EnergyPlus dual-setpoint schedules in the IDF; API overrides each step."
        elif a.role == "zone_thermostat" and active == "cdl_edge_hook":
            row["runs_on"] = AlgorithmHost.iot_edge.value
        rows.append(row)

    session: dict[str, Any] = {
        "role": "active_controller",
        "runs_on": active_meta["host"],
        "controller_id": active,
        "runtime_status": "active",
    }
    if mode == SimulationMode.modelica_only:
        session["label"] = "Twin viewer session (EnergyPlus twin)"
        session["implementation"] = (
            f"{active_meta['label']} in this browser — runs the EnergyPlus twin API for the viewer only; "
            "it does not execute Modelica-only mode or drive Stage06_Plant."
        )
        session["status_label"] = "Current EnergyPlus session (orthogonal to selected mode)"
    elif mode == SimulationMode.mixed:
        session["label"] = "Twin viewer session (active controller)"
        session["implementation"] = (
            f"{active_meta['label']}: {active_meta['algorithm']} "
            "(mixed mode target uses CDL on the edge + FMU; this session may differ until co-sim is wired)."
        )
        session["status_label"] = "Reported by the viewer or latest run"
    else:
        session["label"] = "Active controller (this session)"
        session["implementation"] = f"{active_meta['label']}: {active_meta['algorithm']}"
        session["status_label"] = "Reported by the viewer or latest run"
    rows.append(session)
    return rows


def public_bundle(active_controller: str | None = None, adapter: Any = None) -> dict[str, Any]:
    from . import model_workspace

    model_workspace.ensure_baseline()
    active = model_workspace.resolve("active")
    cfg = resolved_config(active)
    weather = cfg.weather or _weather_from_epw()
    mismatch = _site_weather_mismatch(cfg.building, weather)
    issues = validate_runtime(cfg)
    mode_ok = _mode_implemented(cfg.simulation_mode, cfg)
    blocking = [i for i in issues if i["level"] == "error"]
    return {
        "schema": "energyplus-twin-config/v1",
        "config": cfg.model_dump(mode="json"),
        "weather": weather.model_dump(),
        "building": {
            **cfg.building.model_dump(),
            "site_display": _site_display_name(cfg.building, weather),
        },
        "location": _location_presentation(cfg.building, weather),
        "site_weather_mismatch": mismatch,
        "simulation_mode_status": {
            "selected": cfg.simulation_mode.value,
            "implemented_in_image": mode_ok,
            "label": "Runs in this container" if mode_ok else "Not available in the default image",
        },
        "calibration": _calibration_status(active, adapter),
        "validation": {"mode_configuration_ok": not blocking, "issues": issues},
        "algorithms": _algorithm_rows(cfg, active_controller),
        "model_revision": active.sha256,
        "sources_index": "/api/sources",
        "json_schema": "/api/config/schema",
    }


def json_schema() -> dict[str, Any]:
    return TwinProjectConfig.model_json_schema()


def load_file_config_clear() -> None:
    """Backward compat for tests; project JSON is read from disk on each bundle."""
    return
