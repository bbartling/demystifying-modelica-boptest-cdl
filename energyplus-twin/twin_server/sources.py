"""Bundled model sources served to the viewer (offline-safe, no network)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import cdl_diagram, model
from . import model_workspace

SOURCES_DIR = model.LAB / "data" / "sources"
INDEX = {
    "idf": {
        "title": "EnergyPlus input (working copy)",
        "mime": "text/plain",
        "license": "Course example; EnergyPlus example license applies to IDF patterns.",
        "viewer": "idf",
    },
    "idf_calibrated": {
        "title": "EnergyPlus input (Guideline 14 scored baseline)",
        "mime": "text/plain",
        "license": "Course example",
        "viewer": "idf",
    },
    "modelica": {
        "title": "Modelica CDL thermostat",
        "path": "HeatingThermostat.mo",
        "mime": "text/plain",
        "license": "Course example; Buildings library blocks are BSD-3-Clause (LBNL).",
        "viewer": "modelica",
    },
    "cdl": {
        "title": "CDL structure (teaching fixture)",
        "path": "HeatingThermostat.cdl.json",
        "mime": "application/json",
        "license": "Course fixture; aligns with HeatingThermostat.mo, not full CXF.",
        "viewer": "cdl",
    },
    "cdl_diagram": {
        "title": "CDL block diagram (SVG)",
        "mime": "image/svg+xml",
        "license": "Generated offline from the CDL fixture",
        "viewer": "svg",
    },
}


def list_sources() -> list[dict[str, Any]]:
    out = []
    for key, meta in INDEX.items():
        row = {"id": key, **meta}
        if key == "idf":
            row["sha256"] = model.sha256(model_workspace.current_idf())
            row["href"] = "/api/sources/idf"
        elif key == "idf_calibrated":
            row["sha256"] = model.calibration()["model"]["idf_sha256"]
            row["href"] = f"/api/models/{{model_id}}/artifact"
        elif key == "cdl_diagram":
            row["href"] = "/api/sources/cdl_diagram"
        else:
            row["href"] = f"/api/sources/{key}"
        out.append(row)
    return out


def read_source(source_id: str) -> tuple[str, str]:
    if source_id == "idf":
        return model_workspace.current_idf(), INDEX["idf"]["mime"]
    if source_id == "idf_calibrated":
        return model.calibrated_idf(), INDEX["idf_calibrated"]["mime"]
    if source_id == "modelica":
        path = SOURCES_DIR / "HeatingThermostat.mo"
        return path.read_text(encoding="utf-8"), INDEX["modelica"]["mime"]
    if source_id == "cdl":
        path = SOURCES_DIR / "HeatingThermostat.cdl.json"
        return path.read_text(encoding="utf-8"), INDEX["cdl"]["mime"]
    if source_id == "cdl_diagram":
        return cdl_diagram.svg(), INDEX["cdl_diagram"]["mime"]
    raise KeyError(source_id)


def cdl_bundle() -> dict[str, Any]:
    return {
        "fixture": cdl_diagram.fixture(),
        "diagram_svg": "/api/sources/cdl_diagram",
        "note": "LBNL modelica-json exports CXF JSON-LD when run on a workstation; this image ships the course fixture for offline viewing.",
    }