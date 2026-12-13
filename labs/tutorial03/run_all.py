"""Lesson 3: deploy the Lesson 2 CDL sequence as Niagara .bog + Normal Framework JS.

Does not need OpenModelica, EnergyPlus, or Workbench installed for the automated
checks. The generated .bog must still be opened and checked by hand in Workbench.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
PY = sys.executable


def main() -> int:
    print("LESSON 3 STEP 1/3: generate Niagara starter .bog from the CDL block graph", flush=True)
    subprocess.run([PY, str(ROOT / "generate_bog.py")], cwd=ROOT, check=True)
    bog = RESULTS / "HeatingThermostat.bog"
    wire = RESULTS / "wire_sheet.json"
    if not bog.is_file() or not wire.is_file():
        raise SystemExit("FAIL: generate_bog.py did not write results/")
    graph = json.loads(wire.read_text(encoding="utf-8"))
    types = {b["cdl"] for b in graph["blocks"]}
    if "CDL.Reals.Subtract" not in types or "CDL.Reals.Hysteresis" not in types:
        raise SystemExit("FAIL: wire sheet missing CDL Subtract/Hysteresis blocks")
    print("PASS: wire sheet includes Subtract and Hysteresis")

    print("\nLESSON 3 STEP 2/3: smoke-check the Normal Framework JS hook with Node", flush=True)
    hook = ROOT / "normal_hook.js"
    completed = subprocess.run(["node", str(hook)], cwd=ROOT, capture_output=True, text=True)
    print(completed.stdout, end="")
    if completed.returncode != 0:
        print(completed.stderr, file=sys.stderr)
        raise SystemExit("FAIL: normal_hook.js staircase did not pass")
    print("PASS: Normal Framework hook smoke check")

    print("\nLESSON 3 STEP 3/3: Python reference staircase", flush=True)
    subprocess.run([PY, str(ROOT / "reference.py")], cwd=ROOT, check=True)
    print("PASS: Python reference staircase")

    print(
        "\nNOTE: Open labs/tutorial03/results/HeatingThermostat.bog in Niagara "
        "Workbench and verify the wire sheet by hand before use."
    )
    print("PASS: Lesson 3 complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
