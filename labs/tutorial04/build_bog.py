"""Prefer pybog + modelica-json CXF for the Niagara .bog; fall back to generate_bog.py."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GRAPH_PIPELINE = ROOT / "graph_pipeline"
RESULTS = ROOT / "results"
LABS = ROOT.parent
MO = LABS / "tutorial02" / "models" / "HeatingThermostat.mo"
PYBOG_BOG = RESULTS / "exchange" / "HeatingThermostat.pybog.bog"
PRIMARY_BOG = RESULTS / "HeatingThermostat.bog"


def try_pybog(app: Path | None, library_root: Path | None) -> bool:
    """Run verify_cxf when optional tools are configured. Return True if primary .bog is pybog."""
    app = app or (os.environ.get("MODELICA_JSON_APP") and Path(os.environ["MODELICA_JSON_APP"]))
    library_root = library_root or (
        os.environ.get("BUILDINGS_LIBRARY_ROOT") and Path(os.environ["BUILDINGS_LIBRARY_ROOT"])
    )
    if not app or not library_root:
        return False
    if not app.is_file() or not (library_root / "Buildings" / "package.mo").is_file():
        return False
    print("LESSON 4: primary path — modelica-json CXF → pybog .bog", flush=True)
    subprocess.run(
        [
            sys.executable,
            str(GRAPH_PIPELINE / "verify_cxf.py"),
            "--app",
            str(app),
            "--library-root",
            str(library_root),
        ],
        cwd=GRAPH_PIPELINE,
        check=True,
    )
    if not PYBOG_BOG.is_file():
        return False
    PRIMARY_BOG.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PYBOG_BOG, PRIMARY_BOG)
    print(f"PASS: copied pybog archive to {PRIMARY_BOG}")
    subprocess.run(
        [sys.executable, str(ROOT / "generate_bog.py"), "--wire-sheet-only"],
        cwd=ROOT,
        check=True,
    )
    return True


def fallback_bog(graph: Path) -> None:
    print(
        "\nNOTE: modelica-json/pybog not configured (set MODELICA_JSON_APP and "
        "BUILDINGS_LIBRARY_ROOT, or run verify_cxf.py by hand). "
        "Using generate_bog.py fallback — illustrative kitControl mapping only.",
        flush=True,
    )
    subprocess.run(
        [os.environ.get("PYTHON", "python"), str(ROOT / "generate_bog.py"), "--graph", str(graph)],
        cwd=ROOT,
        check=True,
    )