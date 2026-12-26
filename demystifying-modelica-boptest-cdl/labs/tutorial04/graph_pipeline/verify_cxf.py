"""Optional Lesson 4 lab. Export real CXF, compare the wiring and build an offline pybog archive."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from check_fixture import MO, compare
from json_to_graph import DEFAULT_JSON, RESULTS, cdl_json_to_graph_records, write_graph_jsonl


def course_document(flat: dict, cxf: dict) -> dict:
    """Adapt this thermostat's flat pybog document to the lesson's node/edge schema.

    pybog resolves the blocks and wires. Recover the kelvin metadata separately
    from the pinned translator's compact JSON-LD because the flat ports omit it.
    """
    if flat["name"] != MO.stem:
        raise ValueError(f"Expected {MO.stem}, got {flat['name']}")
    inputs = {entry["@id"]: entry for entry in cxf["@graph"] if entry.get("@type") == "S231:RealInput"}
    instances = []
    for port in flat["inputs"]:
        name = port["name"]
        raw = inputs[f"ex:{flat['name']}.{name}"]
        if (port["type"] != "real" or raw["qudt:hasUnit"]["@id"] != "unit:K"
                or raw["qudt:hasQuantityKind"]["@id"] != "q:ThermodynamicTemperature"):
            raise ValueError(f"Expected a temperature input in kelvin for {name}")
        instances.append({"name": name, "type": "Buildings.Controls.OBC.CDL.Interfaces.RealInput",
                          "kind": "input", "unit": "K", "quantity": "ThermodynamicTemperature"})
    for port in flat["outputs"]:
        if port["type"] != "boolean":
            raise ValueError(f"Expected a Boolean call for {port['name']}")
        instances.append({"name": port["name"], "type": "Buildings.Controls.OBC.CDL.Interfaces.BooleanOutput",
                          "kind": "output"})
    for block in flat["blocks"]:
        instances.append({"name": block["id"], "type": block["class"], "kind": "block",
                          "parameters": block["parameters"]})
    return {"instances": instances, "connections": flat["connections"]}


def graph_signature(doc: dict):
    """Ignore record order and generated wire IDs. Keep direction, port names and values."""
    records = cdl_json_to_graph_records(doc)
    nodes = sorted(json.dumps(r, sort_keys=True) for r in records if r["op"] == "node")
    wires = sorted((r["from"], r["to"]) for r in records if r["op"] == "edge")
    return nodes, wires


def verify(app: Path, library_root: Path):
    try:
        from bog_builder.cdl import cxf_to_cdl_document, import_cxf
        from bog_builder.bog_inspect import assert_valid_bog
    except ImportError as exc:
        raise SystemExit("Install a CXF-capable pybog in this Python environment. See CXF.md.") from exc

    fixture = json.loads(DEFAULT_JSON.read_text(encoding="utf-8"))
    problems = compare(MO.read_text(encoding="utf-8"), fixture)
    if problems:
        raise ValueError("\n".join(problems))
    if not app.is_file() or not (library_root / "Buildings" / "package.mo").is_file():
        raise ValueError("Supply modelica-json/app.js and a library root containing Buildings/package.mo")
    out = RESULTS / "exchange"
    out.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, MODELICAPATH=os.pathsep.join((str(library_root.resolve()), str(MO.parent))))
    # A unique directory prevents a previous export from satisfying this test.
    with TemporaryDirectory(dir=out) as temp:
        work = Path(temp)
        subprocess.run(["node", str(app.resolve()), "-i", str(MO), "-o", "json,cxf",
                        "--elementary", "-d", str(work)], cwd=work, env=env, check=True, timeout=120)
        source = work / "cxf" / f"{MO.stem}.jsonld"
        raw = work / "json" / f"{MO.stem}.json"
        if not json.loads(raw.read_text(encoding="utf-8")):
            raise ValueError("Empty Modelica parse output")
        cxf = json.loads(source.read_text(encoding="utf-8"))
        flat = cxf_to_cdl_document(str(source))
        real = course_document(flat, cxf)
        nodes, wires = graph_signature(real)
        if (nodes, wires) != graph_signature(fixture):
            raise ValueError("The CXF-derived graph differs from the checked thermostat fixture")
        print(f"PASS: CXF matches the course graph on {len(nodes)} nodes and {len(wires)} wires")
        # Import CXF directly. The lesson JSONL is for comparison, not the pybog input.
        builder = import_cxf(str(source), policy="commissioning")
        archive = work / f"{MO.stem}.pybog.bog"
        builder.save(str(archive))
        assert_valid_bog(archive)
        for finding in builder.export_diagnostics:
            print(f"{finding.block_id} -> {finding.niagara_target}: {finding.message}")
        write_graph_jsonl(real, work / f"{MO.stem}.graph.jsonl")
        (work / f"{MO.stem}.cdl.json").write_text(json.dumps(flat, indent=2) + "\n", encoding="utf-8")
        # Publish only verified files. Keep the CXF class directory intact.
        for path in list(work.rglob("*")):
            if path.is_file() and path.suffix in {".json", ".jsonld", ".jsonl", ".bog"}:
                dest = out / path.relative_to(work)
                dest.parent.mkdir(parents=True, exist_ok=True)
                path.replace(dest)
    print(f"PASS: offline pybog archive checks under {out}")
    print("Workbench startup behavior, station execution and field points remain unverified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True, help="Path to modelica-json/app.js")
    parser.add_argument("--library-root", type=Path, required=True, help="Folder containing Buildings/package.mo")
    args = parser.parse_args()
    try:
        verify(args.app, args.library_root)
    except (KeyError, ValueError, OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"FAIL: CXF check failed: {exc}") from exc
