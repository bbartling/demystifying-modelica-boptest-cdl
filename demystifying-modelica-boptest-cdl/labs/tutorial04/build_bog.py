"""Prefer modelica-json + CXF + pybog for Niagara .bog; fall back to generate_bog.py."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from bog_tools import discover_tools, pybog_available

ROOT = Path(__file__).resolve().parent
GRAPH_PIPELINE = ROOT / "graph_pipeline"
RESULTS = ROOT / "results"
PYBOG_BOG = RESULTS / "exchange" / "HeatingThermostat.pybog.bog"
PRIMARY_BOG = RESULTS / "HeatingThermostat.bog"
SOURCE_STAMP = RESULTS / "bog_source.txt"


def _write_source(label: str) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    SOURCE_STAMP.write_text(label.strip() + "\n", encoding="utf-8")


def try_pybog() -> tuple[bool, str]:
    """Return false only when optional primary-path tools are unavailable."""
    tools = discover_tools()
    if tools is None:
        return False, "modelica-json app or Buildings library not found"
    if not pybog_available(tools.pybog_python):
        return False, f"pybog not importable in {tools.pybog_python} (install pybog or set PYBOG_PYTHON)"
    print(
        f"LESSON 4: primary path - modelica-json -> CXF -> pybog ({tools.source})",
        flush=True,
    )
    cmd = [
        tools.pybog_python,
        str(GRAPH_PIPELINE / "verify_cxf.py"),
        "--app",
        str(tools.app_js),
        "--library-root",
        str(tools.library_root),
    ]
    PYBOG_BOG.unlink(missing_ok=True)
    try:
        completed = subprocess.run(cmd, cwd=GRAPH_PIPELINE, capture_output=False, text=True)
    except OSError as exc:
        raise SystemExit(f"FAIL: could not run configured verify_cxf.py: {exc}") from exc
    if completed.returncode != 0:
        raise SystemExit(f"FAIL: configured verify_cxf.py exited {completed.returncode}")
    if not PYBOG_BOG.is_file():
        raise SystemExit(f"FAIL: verify_cxf.py passed but did not create {PYBOG_BOG}")
    PRIMARY_BOG.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PYBOG_BOG, PRIMARY_BOG)
    _write_source("pybog")
    print(f"PASS: copied pybog archive to {PRIMARY_BOG}", flush=True)
    wire = subprocess.run(
        [sys.executable, str(ROOT / "generate_bog.py"), "--wire-sheet-only"],
        cwd=ROOT,
    )
    if wire.returncode != 0:
        raise SystemExit("FAIL: wire_sheet.json step failed after pybog export")
    return True, "pybog"


def fallback_bog(graph: Path) -> None:
    print(
        "\nNOTE: Using generate_bog.py fallback - illustrative kitControl mapping only. "
        "For the real path, install tools per labs/tutorial04/README.md "
        "(MODELICA_JSON_APP, BUILDINGS_LIBRARY_ROOT, pybog in .venv or PYBOG_PYTHON).",
        flush=True,
    )
    completed = subprocess.run(
        [sys.executable, str(ROOT / "generate_bog.py"), "--graph", str(graph)],
        cwd=ROOT,
    )
    if completed.returncode != 0:
        raise SystemExit("FAIL: generate_bog.py fallback failed")
    _write_source("fallback")
