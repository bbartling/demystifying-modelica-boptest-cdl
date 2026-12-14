"""Lesson 6: guided read-through of generated deployment artifacts (no new builds)."""
from __future__ import annotations

import json
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
T04 = LABS / "tutorial04"
RESULTS = T04 / "results"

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
print(f"Graph hand-off: {len(nodes)} CDL blocks, {len(edges)} connections")
for edge in edges:
    print(f"  {edge['from']} -> {edge['to']}")

with zipfile.ZipFile(RESULTS / "HeatingThermostat.bog") as archive:
    xml = ET.fromstring(archive.read("file.xml"))
links = xml.findall(".//p[@t='control:Link']")
print(f"\nNiagara .bog contains {len(links)} control links (open in Workbench to verify labels).")
print(f"Normal Framework hook at {T04 / 'normal_hook.js'} (tracked) and {RESULTS / 'normal_hook.js'} (may use Lesson 0 setpoints).")
print("\nPASS: Lesson 6 complete — read README.md for a file-by-file tour.")