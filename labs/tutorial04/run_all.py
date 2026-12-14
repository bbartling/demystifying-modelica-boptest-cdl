"""Build the Lesson 4 examples. Optionally compare the generated JS with the FMU."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
GRAPH = ROOT.parent / "tutorial03" / "results" / "HeatingThermostat.graph.jsonl"
PY = sys.executable


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare-fmu", action="store_true",
                        help="Replay the same inputs on the generated JS and the real Lesson 2 FMU.")
    args = parser.parse_args()
    # Refresh the graph so a stale file cannot bypass the source checks.
    subprocess.run([PY, str(ROOT.parent / "tutorial03" / "run_all.py")],
                   cwd=ROOT.parent / "tutorial03", check=True)

    print("LESSON 4 STEP 1/3: generate Niagara starter .bog from graph JSONL", flush=True)
    subprocess.run([PY, str(ROOT / "generate_bog.py"), "--graph", str(GRAPH)], cwd=ROOT, check=True)
    bog = RESULTS / "HeatingThermostat.bog"
    wire = RESULTS / "wire_sheet.json"
    if not bog.is_file() or not wire.is_file():
        raise SystemExit("FAIL: generate_bog.py did not write results/")
    graph = json.loads(wire.read_text(encoding="utf-8"))
    cdl_types = {n.get("cdl") for n in graph.get("nodes", [])}
    if "CDL.Reals.Subtract" not in cdl_types or "CDL.Reals.Hysteresis" not in cdl_types:
        raise SystemExit("FAIL: wire sheet missing CDL Subtract/Hysteresis")
    with zipfile.ZipFile(bog) as archive:
        xml = ET.fromstring(archive.read("file.xml"))
    wires = sorted((link.get("from"), link.get("to")) for link in xml.findall(".//p[@t='control:Link']"))
    if not wires or wires != sorted((edge["from"], edge["to"]) for edge in graph["edges"]):
        raise SystemExit("FAIL: starter XML links differ from the wire sheet")
    print(f"PASS: wire sheet block types and {len(wires)} starter XML links checked")

    print("\nLESSON 4 STEP 2/3: generate Normal Framework JS hook from the same graph", flush=True)
    # Live (possibly G36) hook goes under gitignored results/. Tracked normal_hook.js
    # keeps labs/house.json defaults so Lesson 0 cannot dirty git.
    subprocess.run(
        [PY, str(ROOT / "generate_nf_hook.py"), "--graph", str(GRAPH)],
        cwd=ROOT,
        check=True,
    )
    live_hook = RESULTS / "normal_hook.js"
    if not live_hook.is_file():
        raise SystemExit("FAIL: generate_nf_hook.py did not write results/normal_hook.js")

    print("\nLESSON 4 STEP 3/3: smoke-check the tracked NF hook with Node", flush=True)
    completed = subprocess.run(
        ["node", str(ROOT / "normal_hook.js")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    print(completed.stdout, end="")
    if completed.returncode != 0:
        print(completed.stderr, file=sys.stderr)
        raise SystemExit("FAIL: normal_hook.js staircase did not pass")
    print("PASS: Normal Framework hook smoke check (tracked house.json defaults)")
    live_check = subprocess.run(
        ["node", str(live_hook)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if live_check.returncode != 0:
        print(live_check.stdout, end="")
        print(live_check.stderr, file=sys.stderr)
        raise SystemExit("FAIL: results/normal_hook.js staircase did not pass")
    print("PASS: results/normal_hook.js smoke check")

    if args.compare_fmu:
        from compare_fmu import compare_hook
        compare_hook(live_hook)

    print(
        "\nNOTE: Open labs/tutorial04/results/HeatingThermostat.bog in Niagara "
        "Workbench and verify the wire sheet by hand before use."
    )
    print("PASS: Lesson 4 complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
