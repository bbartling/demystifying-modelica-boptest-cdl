"""Turn CDL/CXF-style JSON into a graph JSONL for pybog / Normal Framework tooling.

Each line is one JSON object:
  {"op":"node", ...}  — a block or connector
  {"op":"edge", ...}  — a connection

Reads fixtures/HeatingThermostat.cdl.json by default (or --json PATH).
Writes results/HeatingThermostat.graph.jsonl.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_JSON = ROOT / "fixtures" / "HeatingThermostat.cdl.json"
RESULTS = ROOT / "results"


def short_type(full: str) -> str:
    if "CDL.Reals.Subtract" in full or full.endswith(".Subtract"):
        return "CDL.Reals.Subtract"
    if "CDL.Reals.Hysteresis" in full or full.endswith(".Hysteresis"):
        return "CDL.Reals.Hysteresis"
    if "RealInput" in full:
        return "RealInput"
    if "BooleanOutput" in full:
        return "BooleanOutput"
    return full.rsplit(".", 1)[-1]


def cdl_json_to_graph_records(doc: dict) -> list[dict]:
    records: list[dict] = []
    for inst in doc.get("instances", []):
        name = inst["name"]
        cdl = short_type(inst.get("type", ""))
        node = {
            "op": "node",
            "id": name,
            "cdl": cdl,
            "kind": inst.get("kind", "block"),
            "modelica_type": inst.get("type"),
        }
        params = inst.get("parameters") or {}
        if "uHigh" in params:
            node["uHigh"] = params["uHigh"]
            node["uLow"] = params["uLow"]
            node["pre_y_start"] = params.get("pre_y_start", False)
        records.append(node)

    for i, conn in enumerate(doc.get("connections", [])):
        records.append(
            {
                "op": "edge",
                "id": f"e{i}",
                "from": conn["from"],
                "to": conn["to"],
            }
        )
    return records


def write_graph_jsonl(doc: dict, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    records = cdl_json_to_graph_records(doc)
    lines = [json.dumps(rec, separators=(",", ":")) for rec in records]
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return out_path


def load_graph_jsonl(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json",
        type=Path,
        default=DEFAULT_JSON,
        help="CDL/CXF-style JSON (default: fixtures/HeatingThermostat.cdl.json)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=RESULTS / "HeatingThermostat.graph.jsonl",
        help="Output graph JSONL path",
    )
    args = parser.parse_args(argv)
    if not args.json.is_file():
        raise SystemExit(f"FAIL: missing JSON input {args.json}")
    doc = json.loads(args.json.read_text(encoding="utf-8"))
    path = write_graph_jsonl(doc, args.out)
    nodes = sum(1 for r in load_graph_jsonl(path) if r.get("op") == "node")
    edges = sum(1 for r in load_graph_jsonl(path) if r.get("op") == "edge")
    print(f"PASS: wrote {path} ({nodes} nodes, {edges} edges)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
