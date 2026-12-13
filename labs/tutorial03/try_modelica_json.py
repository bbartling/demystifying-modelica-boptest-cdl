"""Optional: run LBNL modelica-json if MODELICA_JSON_CMD is set.

Most Windows lab PCs will not have modelica-json. Set MODELICA_JSON_CMD to a
working CLI (for example a local clone of lbl-srg/modelica-json). Without it,
this script prints SKIP and exits 0 so the lesson uses the checked-in fixture.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MO = ROOT.parent / "tutorial02" / "models" / "HeatingThermostat.mo"
OUT = ROOT / "results" / "HeatingThermostat.modelica-json.json"
RESULTS = ROOT / "results"


def main() -> int:
    RESULTS.mkdir(parents=True, exist_ok=True)
    if not MO.is_file():
        print(f"SKIP: Modelica source missing at {MO}")
        return 0

    custom = os.environ.get("MODELICA_JSON_CMD", "").strip()
    if not custom:
        print(
            "SKIP: set MODELICA_JSON_CMD to run LBNL modelica-json; "
            "using fixtures/HeatingThermostat.cdl.json instead"
        )
        return 0

    cmd = custom.split() + [str(MO)]
    print("Trying:", " ".join(cmd), flush=True)
    try:
        completed = subprocess.run(
            cmd,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"SKIP: modelica-json did not run ({exc})")
        return 0

    if completed.returncode != 0:
        print("SKIP: modelica-json exited non-zero")
        if completed.stderr:
            print(completed.stderr[:500], file=sys.stderr)
        return 0

    text = completed.stdout.strip()
    if not text:
        print("SKIP: modelica-json produced no stdout")
        return 0
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        OUT.write_text(text + "\n", encoding="utf-8", newline="\n")
        print(f"SKIP: stdout was not JSON; wrote raw text to {OUT}")
        return 0

    OUT.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"PASS: wrote {OUT} from modelica-json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
