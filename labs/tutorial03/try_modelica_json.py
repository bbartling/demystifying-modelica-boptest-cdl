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
    OUT.unlink(missing_ok=True)  # A skip must never reuse a previous translation.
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
        raise SystemExit(f"FAIL: configured translator could not run: {exc}") from exc

    if completed.returncode != 0:
        raise SystemExit(f"FAIL: configured translator exited {completed.returncode}: {completed.stderr[:500]}")
    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"FAIL: translator stdout is not JSON: {exc}") from exc

    OUT.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"PASS: wrote {OUT} from modelica-json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
