"""Lesson 6: guided read-through of generated deployment artifacts (no new builds)."""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
T04 = LABS / "tutorial04"
RESULTS = T04 / "results"
sys.path.insert(0, str(T04))
from bog_tools import count_bog_links  # noqa: E402

checks = [
    ("Niagara starter archive", RESULTS / "HeatingThermostat.bog"),
    ("wire sheet JSON", RESULTS / "wire_sheet.json"),
    ("generated Normal Framework hook", RESULTS / "normal_hook.js"),
    ("tracked NF hook (house defaults)", T04 / "normal_hook.js"),
    ("graph JSONL from Lesson 4", RESULTS / "HeatingThermostat.graph.jsonl"),
]

missing = [label for label, path in checks if not path.is_file()]
if missing:
    print("FAIL: run Lesson 4 first. Missing:")
    for label in missing:
        print(f"  - {label}")
    raise SystemExit(1)

wire = json.loads((RESULTS / "wire_sheet.json").read_text(encoding="utf-8"))
nodes = wire.get("nodes", [])
edges = wire.get("edges", [])
records = [json.loads(line) for line in (RESULTS / "HeatingThermostat.graph.jsonl").read_text(
    encoding="utf-8").splitlines() if line.strip()]
if (not nodes or not edges or nodes != [r for r in records if r["op"] == "node"]
        or edges != [r for r in records if r["op"] == "edge"]):
    raise SystemExit("FAIL: wire sheet differs from the course graph. Rerun Lesson 4.")
print(f"Graph hand-off: {len(nodes)} blocks and ports, {len(edges)} connections")
for edge in edges:
    print(f"  {edge['from']} -> {edge['to']}")

with zipfile.ZipFile(RESULTS / "HeatingThermostat.bog") as archive:
    raw_xml = archive.read("file.xml")
n_links, kind = count_bog_links(raw_xml)
if not n_links:
    raise SystemExit("FAIL: no Niagara links found. Rerun Lesson 4.")
print(f"\nNiagara .bog contains {n_links} link elements ({kind}; open in Workbench to verify).")
print(f"Normal Framework hook at {T04 / 'normal_hook.js'} (tracked) and {RESULTS / 'normal_hook.js'} (may use Lesson 0 setpoints).")
print("\nPASS: Lesson 6 complete.")