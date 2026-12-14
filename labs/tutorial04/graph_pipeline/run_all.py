"""Lesson 4 graph step: CDL Modelica -> JSON -> graph JSONL.

Always produces results/HeatingThermostat.graph.jsonl from the checked-in
fixture or a compatible stdout wrapper. See verify_cxf.py for real file-based CXF export.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from json_to_graph import DEFAULT_JSON, load_graph_jsonl, write_graph_jsonl
from check_fixture import compare

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT.parent / "results"
PY = sys.executable
LABS = ROOT.parent.parent
MO = LABS / "tutorial02" / "models" / "HeatingThermostat.mo"


def main() -> int:
    RESULTS.mkdir(parents=True, exist_ok=True)

    print("LESSON 4 STEP 1/3: optional JSON stdout wrapper (see CXF.md for file export)", flush=True)
    subprocess.run([PY, str(ROOT / "try_modelica_json.py")], cwd=ROOT, check=True)

    print("\nLESSON 4 STEP 1b/3: fixture must match HeatingThermostat.mo", flush=True)
    subprocess.run([PY, str(ROOT / "check_fixture.py")], cwd=ROOT, check=True)

    print("\nLESSON 4 STEP 2/3: course JSON -> graph JSONL", flush=True)
    live = RESULTS / "HeatingThermostat.modelica-json.json"
    source = DEFAULT_JSON
    if live.is_file():
        try:
            candidate = json.loads(live.read_text(encoding="utf-8"))
            if isinstance(candidate, dict) and "instances" in candidate and "connections" in candidate:
                problems = compare(MO.read_text(encoding="utf-8"), candidate)
                if problems:
                    details = "\n".join(f"  - {problem}" for problem in problems)
                    raise SystemExit(
                        "FAIL: wrapper output uses the fixture graph shape but "
                        f"does not match HeatingThermostat.mo:\n{details}"
                    )
                source = live
                print(f"Using wrapper output: {live}")
            else:
                print(
                    "Live wrapper output is not the lesson graph schema; "
                    "using the checked-in fixture. Raw translator JSON is not parsed here."
                )
        except json.JSONDecodeError:
            print("Live JSON not parseable; using fixture")
    else:
        print(f"Using checked-in fixture: {DEFAULT_JSON}")

    doc = json.loads(source.read_text(encoding="utf-8"))
    graph_path = RESULTS / "HeatingThermostat.graph.jsonl"
    write_graph_jsonl(doc, graph_path)
    rows = load_graph_jsonl(graph_path)
    nodes = [r for r in rows if r.get("op") == "node"]
    edges = [r for r in rows if r.get("op") == "edge"]
    source_nodes = doc.get("instances", [])
    source_edges = doc.get("connections", [])
    if len(nodes) != len(source_nodes) or len(edges) != len(source_edges):
        raise SystemExit(
            "FAIL: graph JSONL record counts do not match its selected JSON source "
            f"(nodes {len(nodes)}/{len(source_nodes)}, edges {len(edges)}/{len(source_edges)})"
        )
    node_ids = [node.get("id") for node in nodes]
    if len(set(node_ids)) != len(node_ids):
        raise SystemExit("FAIL: graph JSONL contains duplicate node IDs")
    endpoints = {node_id for node_id in node_ids}
    for edge in edges:
        for endpoint in (edge.get("from", "").split(".", 1)[0], edge.get("to", "").split(".", 1)[0]):
            if endpoint not in endpoints:
                raise SystemExit(f"FAIL: graph edge references unknown node {endpoint!r}: {edge}")
    types = {n.get("cdl") for n in nodes}
    if "CDL.Reals.Subtract" not in types or "CDL.Reals.Hysteresis" not in types:
        raise SystemExit(f"FAIL: graph missing Subtract/Hysteresis, got {types}")
    if sorted((e["from"], e["to"]) for e in edges) != sorted((c["from"], c["to"]) for c in source_edges):
        raise SystemExit("FAIL: graph wiring changed during conversion")
    by_id = {node["id"]: node for node in nodes}
    for inst in source_nodes:
        node = by_id[inst["name"]]
        expected = {"modelica_type": inst["type"], "kind": inst.get("kind", "block"),
                    **inst.get("parameters", {})}
        expected.update({key: inst[key] for key in ("unit", "quantity") if key in inst})
        if any(node.get(key) != value for key, value in expected.items()):
            raise SystemExit(f"FAIL: graph changed {inst['name']} metadata or parameters")
    source_label = "configured stdout wrapper" if source == live else "checked-in fixture"
    print(
        f"PASS: graph JSONL has {len(nodes)} nodes and {len(edges)} edges "
        f"(source: {source_label})"
    )

    # Side-by-side snapshot for the README
    snapshot = RESULTS / "side_by_side.md"
    mo_text = MO.read_text(encoding="utf-8") if MO.is_file() else "(missing HeatingThermostat.mo)"
    json_text = source.read_text(encoding="utf-8")
    graph_text = graph_path.read_text(encoding="utf-8")
    snapshot.write_text(
        "# HeatingThermostat: .mo / JSON / graph JSONL\n\n"
        f"JSON source: {source_label}. The checked-in JSON is a hand-written fixture. "
        "See CXF.md for the separate exchange-format check.\n\n"
        "## Modelica (Lesson 2)\n\n```modelica\n"
        + mo_text.rstrip()
        + "\n```\n\n## Course JSON (fixture or wrapper)\n\n```json\n"
        + json_text.rstrip()
        + "\n```\n\n## Graph JSONL (nodes and edges)\n\n```jsonl\n"
        + graph_text.rstrip()
        + "\n```\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"PASS: wrote {snapshot}")

    print("\nLESSON 4 STEP 3/3: trace signals in the deploy graph", flush=True)
    for edge in edges:
        print(f"  {edge['from']} -> {edge['to']}")
    print(f"Lesson 4 reads {graph_path}")
    handoff = RESULTS / "for_deploy.graph.jsonl"
    shutil.copyfile(graph_path, handoff)
    print(f"Extra copy: {handoff}")
    print("\nPASS: Lesson 4 graph pipeline complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
