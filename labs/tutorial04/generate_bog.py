"""Generate a starter Niagara .bog from Lesson 3 graph JSONL.

Reads labs/tutorial04/results/HeatingThermostat.graph.jsonl (or --graph).
Maps CDL node types onto kitControl-style components.

IMPORTANT: Open the generated .bog in Niagara Workbench and check the wire
sheet by hand before using it on a station.
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from deploy_paths import GRAPH_REL, repo_relative

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
DEFAULT_GRAPH = LABS / "tutorial04" / "results" / "HeatingThermostat.graph.jsonl"
OUT = ROOT / "results"
BOG_NAME = "HeatingThermostat.bog"

# Fixed ZIP timestamps so regenerating the .bog is byte-stable across machines.
_ZIP_DATE = (2026, 1, 1, 0, 0, 0)

CDL_TO_KIT = {
    "CDL.Reals.Subtract": "kitControl:NumericSubtract",
    "CDL.Reals.Hysteresis": "kitControl:Hysteresis",
    "RealInput": "control:NumericWritable",
    "BooleanOutput": "control:BooleanWritable",
}


def load_graph(path: Path) -> tuple[list[dict], list[dict]]:
    nodes, edges = [], []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        if row.get("op") == "node":
            nodes.append(row)
        elif row.get("op") == "edge":
            edges.append(row)
    return nodes, edges


def bog_xml(nodes: list[dict], edges: list[dict], graph_rel: str = GRAPH_REL) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<!-- GENERATED STARTER from graph JSONL — verify by hand in Niagara Workbench -->",
        '<bajaObjectGraph version="4.0">',
        '  <p name="HeatingThermostat" t="control:Folder">',
        '    <p name="displayName" v="HeatingThermostat"/>',
        f'    <p name="graphSource" v="{escape(graph_rel)}"/>',
    ]
    for node in nodes:
        bid = node["id"]
        ntype = CDL_TO_KIT.get(node.get("cdl", ""), "control:Component")
        lines.append(f'    <p name="{escape(bid)}" t="{escape(ntype)}">')
        if "uHigh" in node:
            lines.append(f'      <p name="highLimit" v="{node["uHigh"]}"/>')
            lines.append(f'      <p name="lowLimit" v="{node["uLow"]}"/>')
        lines.append(f'      <p name="cdlSource" v="{escape(str(node.get("cdl", "")))}"/>')
        lines.append("    </p>")
    lines.append('    <p name="wires" t="control:Folder">')
    for i, edge in enumerate(edges):
        lines.append(
            f'      <p name="link{i}" t="control:Link" '
            f'from="{escape(str(edge["from"]))}" to="{escape(str(edge["to"]))}"/>'
        )
    lines.append("    </p>")
    lines.append("  </p>")
    lines.append("</bajaObjectGraph>")
    lines.append("")
    return "\n".join(lines)


def _zip_write(zf: zipfile.ZipFile, name: str, data: str) -> None:
    info = zipfile.ZipInfo(name)
    info.date_time = _ZIP_DATE
    info.compress_type = zipfile.ZIP_DEFLATED
    zf.writestr(info, data.encode("utf-8"))


def write_outputs(graph_path: Path, out_dir: Path | None = None) -> dict:
    out_dir = out_dir or OUT
    out_dir.mkdir(parents=True, exist_ok=True)
    nodes, edges = load_graph(graph_path)
    graph_rel = repo_relative(graph_path, fallback=GRAPH_REL)
    xml = bog_xml(nodes, edges, graph_rel=graph_rel)
    wire = {
        "name": "HeatingThermostat",
        "graph": graph_rel,
        "note": "Starter kitControl mapping from graph JSONL. Check by hand in Workbench.",
        "nodes": nodes,
        "edges": edges,
        "niagara_map": CDL_TO_KIT,
    }
    json_path = out_dir / "wire_sheet.json"
    json_path.write_text(json.dumps(wire, indent=2) + "\n", encoding="utf-8", newline="\n")
    xml_path = out_dir / "HeatingThermostat.bog.xml"
    xml_path.write_text(xml, encoding="utf-8", newline="\n")
    bog_path = out_dir / BOG_NAME
    with zipfile.ZipFile(bog_path, "w") as zf:
        _zip_write(zf, "file.xml", xml)
        _zip_write(
            zf,
            "README.txt",
            "Starter HeatingThermostat from labs/tutorial04 graph JSONL.\n"
            "Verify every component and link by hand in Niagara Workbench.\n",
        )
    return {"bog": bog_path, "xml": xml_path, "json": json_path, "nodes": nodes, "edges": edges}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, default=DEFAULT_GRAPH)
    parser.add_argument(
        "--wire-sheet-only",
        action="store_true",
        help="Write wire_sheet.json only (used when the .bog came from pybog).",
    )
    args = parser.parse_args(argv)
    if not args.graph.is_file():
        raise SystemExit(
            f"FAIL: missing {args.graph}. Run labs/tutorial04/run_all.py first."
        )
    if args.wire_sheet_only:
        nodes, edges = load_graph(args.graph)
        wire = {
            "name": "HeatingThermostat",
            "graph": GRAPH_REL,
            "note": "Wire sheet from course graph JSONL (companion to pybog or fallback .bog).",
            "nodes": nodes,
            "edges": edges,
            "niagara_map": CDL_TO_KIT,
        }
        json_path = OUT / "wire_sheet.json"
        OUT.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(wire, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"PASS: wrote {json_path}")
        return 0
    paths = write_outputs(args.graph)
    print("NOTE: fallback .bog from generate_bog.py — verify pybog output when tools are installed.", flush=True)
    print(f"PASS: wrote {paths['json']}")
    print(f"PASS: wrote {paths['xml']}")
    print(f"PASS: wrote {paths['bog']} (zip; check by hand in Workbench)")
    print(
        f"PASS: mapped {len(paths['nodes'])} nodes and {len(paths['edges'])} edges from graph JSONL"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
