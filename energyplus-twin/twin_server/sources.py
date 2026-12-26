"""Bundled model sources served to the viewer (offline-safe, no network)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import cdl_diagram, model, modelica_diagram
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
        "title": "Modelica house (Lesson 15 overview)",
        "path": "LittleHouseStage06_ModelicaOnly.mo",
        "mime": "text/plain",
        "license": "Course example; full plant needs Modelica Buildings (BSD-3-Clause) on a worker.",
        "viewer": "modelica",
    },
    "modelica_diagram": {
        "title": "Modelica house block diagram (SVG)",
        "mime": "image/svg+xml",
        "license": "Generated offline from LittleHouse.diagram.json",
        "viewer": "svg",
    },
    "cdl": {
        "title": "CDL thermostat structure (teaching fixture)",
        "path": "HeatingThermostat.cdl.json",
        "mime": "application/json",
        "license": "Course fixture; aligns with HeatingThermostat.mo, not full CXF.",
        "viewer": "cdl",
    },
    "cdl_diagram": {
        "title": "CDL thermostat diagram (SVG)",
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
        elif key == "modelica_diagram":
            row["href"] = "/api/sources/modelica_diagram"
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
        path = SOURCES_DIR / "LittleHouseStage06_ModelicaOnly.mo"
        return path.read_text(encoding="utf-8"), INDEX["modelica"]["mime"]
    if source_id == "modelica_diagram":
        return modelica_diagram.svg(), INDEX["modelica_diagram"]["mime"]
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
        "note": "Thermostat-only CDL. LBNL modelica-json exports CXF on a dev machine; this image ships the course fixture.",
    }