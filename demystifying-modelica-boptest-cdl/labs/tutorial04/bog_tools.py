"""Locate modelica-json / Buildings / pybog for Lesson 4."""
from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ToolPaths:
    app_js: Path
    library_root: Path
    pybog_python: str
    source: str


def _resolve_buildings_root(root: Path) -> Path | None:
    if (root / "Buildings" / "package.mo").is_file():
        return root
    if not root.is_dir():
        return None
    for child in sorted(root.iterdir()):
        if child.name.startswith("Buildings") and (child / "package.mo").is_file():
            return child.parent if (child.parent / "Buildings" / "package.mo").is_file() else None
    return None


def discover_tools() -> ToolPaths | None:
    app_env = os.environ.get("MODELICA_JSON_APP", "").strip()
    lib_env = os.environ.get("BUILDINGS_LIBRARY_ROOT", "").strip()
    pybog_py = os.environ.get("PYBOG_PYTHON", "").strip() or sys.executable
    sources: list[str] = []

    app_candidates: list[Path] = []
    if app_env:
        app_candidates.append(Path(app_env))
        sources.append("MODELICA_JSON_APP")
    app_candidates.append(Path.home() / "cdl-lab-tools" / "modelica-json" / "app.js")
    app_js = next((p for p in app_candidates if p.is_file()), None)

    lib_candidates: list[Path] = []
    if lib_env:
        lib_candidates.append(Path(lib_env))
        sources.append("BUILDINGS_LIBRARY_ROOT")
    lib_candidates.append(Path.home() / "cdl-lab-tools" / "libraries")
    om = Path(os.environ.get("APPDATA", "")) / ".openmodelica" / "libraries"
    if om.is_dir():
        lib_candidates.append(om)
    library_root = None
    for cand in lib_candidates:
        resolved = _resolve_buildings_root(cand)
        if resolved:
            library_root = resolved
            break

    if not app_js or not library_root:
        return None
    if not sources:
        sources.append("~/cdl-lab-tools defaults")
    return ToolPaths(app_js, library_root, pybog_py, ", ".join(sources))


def pybog_available(pybog_python: str) -> bool:
    completed = subprocess.run(
        [
            pybog_python,
            "-c",
            "from bog_builder.cdl import import_cxf; from bog_builder.bog_inspect import assert_valid_bog",
        ],
        capture_output=True,
        text=True,
    )
    return completed.returncode == 0


def count_bog_links(xml_bytes: bytes) -> tuple[int, str]:
    import xml.etree.ElementTree as ET

    root = ET.fromstring(xml_bytes)
    blink = len(root.findall(".//p[@t='b:Link']"))
    clink = len(root.findall(".//p[@t='control:Link']"))
    if blink:
        return blink, "b:Link (pybog)"
    if clink:
        return clink, "control:Link (fallback)"
    return 0, "none"