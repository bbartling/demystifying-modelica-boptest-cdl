"""Lesson 8: CDL virtual commissioning heat/cool blast test + Normal Framework hook.

Runs blast.py (OpenModelica FMU + EnergyPlus actuator callbacks) and the
JavaScript / Normal Framework hook self-test. Skips cleanly when OpenModelica,
FMPy, Node, or OpenStudio and EnergyPlus (for the Lesson 1 house) are not
installed, because CI runs without them.
"""
from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def missing_tools() -> list[str]:
    missing = []
    sys.path.insert(0, str(ROOT.parent / "tutorial02"))
    try:
        from export_fmu import find_omc
        find_omc()
    except Exception:
        missing.append("OpenModelica (omc)")
    if importlib.util.find_spec("fmpy") is None:
        missing.append("FMPy")
    if shutil.which("node") is None:
        missing.append("Node.js")
    sys.path.insert(0, str(ROOT.parent / "tutorial01"))
    try:
        from paths import epw_path, find_openstudio
        find_openstudio()
        epw_path()
    except (Exception, SystemExit):
        missing.append("OpenStudio and EnergyPlus")
    return missing


def main() -> int:
    missing = missing_tools()
    if missing:
        print("SKIP: Lesson 8 needs " + ", ".join(missing))
        return 0
    steps = [
        ("blast test: CDL FMU writes EnergyPlus actuators", [sys.executable, str(ROOT / "blast.py")]),
        ("Normal Framework hook + offline JS schedule self-test", ["node", str(ROOT / "normal_hook.js")]),
    ]
    for label, cmd in steps:
        print(f"LESSON 8: {label}", flush=True)
        code = subprocess.run(cmd, cwd=ROOT).returncode
        if code:
            print(f"FAIL: Lesson 8 {label} exited {code}")
            return code
    print("PASS: Lesson 8 complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
