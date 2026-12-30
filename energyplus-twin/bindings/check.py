"""Check a bindings file and a schematic before a page uses them. Standard library only.

  python energyplus-twin/bindings/check.py bindings.json [schematic.json] [--points points.json]

points.json is the answer of the twin server to GET /api/runs/{id}/points; with it every simulator name is checked too.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
TYPES = {"object": dict, "array": list, "string": str, "number": (int, float), "integer": int, "null": type(None), "boolean": bool}


def against(schema: dict, value, where: str = "file") -> list[str]:
    """The part of JSON Schema that the two schemas here use."""
    if "const" in schema and value != schema["const"]:
        return [f"{where}: must be {schema['const']!r}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{where}: {value!r} is not one of {', '.join(schema['enum'])}"]
    kinds = schema.get("type", [])
    kinds = [kinds] if isinstance(kinds, str) else kinds
    if kinds and not any(isinstance(value, TYPES[k]) and isinstance(value, bool) == (k == "boolean") for k in kinds):
        return [f"{where}: must be {' or '.join(kinds)}"]
    out = []
    if isinstance(value, str) and "pattern" in schema and not re.search(schema["pattern"], value):
        out.append(f"{where}: {value!r} does not match {schema['pattern']}")
    if isinstance(value, list):
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", len(value)):
            out.append(f"{where}: has {len(value)} entries")
        for i, item in enumerate(value):
            name = item.get("id", i) if isinstance(item, dict) else i
            out += against(schema.get("items", {}), item, f"{where}.{name}")
    if isinstance(value, dict):
        known = schema.get("properties", {})
        out += [f"{where}: {key} is missing" for key in schema.get("required", []) if key not in value]
        if schema.get("additionalProperties") is False:
            out += [f"{where}: {key} is unknown" for key in value if key not in known]
        for key, item in value.items():
            out += against(known.get(key, {}), item, f"{where}.{key}")
    return out


def problems(bindings: dict, schematic: dict | None = None, sim_points: set[str] | None = None) -> list[str]:
    """Everything that is wrong, as text. An empty list means both files fit together."""
    out = against(json.loads((HERE / "schema.json").read_text(encoding="utf-8")), bindings, "bindings")
    if schematic is not None:
        out += against(json.loads((HERE / "schematic.schema.json").read_text(encoding="utf-8")), schematic, "schematic")
    if out:
        return out
    rows, nodes, edges = bindings["bindings"], (schematic or {}).get("nodes", []), (schematic or {}).get("edges", [])
    for kind, items in (("binding", rows), ("node", nodes), ("edge", edges)):
        ids = [i["id"] for i in items]
        out += [f"two {kind}s are called {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    known, places = {r["id"] for r in rows}, {n["id"] for n in nodes}
    used = [(f"binding {r['id']}", r["sim_point"]) for r in rows]
    for n in nodes:
        bind = n.get("bind", {})
        used += [(f"node {n['id']}", bind.get(key)) for key in ("sim", "active")]
        if "real" in bind and bind["real"] not in known:
            out.append(f"node {n['id']}: no binding is called {bind['real']}")
    for e in edges:
        used.append((f"edge {e['id']}", e.get("active")))
        out += [f"edge {e['id']}: no node is called {end}" for end in (e["from"], e["to"]) if end not in places]
    if sim_points is not None:
        out += [f"{who}: the simulator has no point {point}" for who, point in used if point and point not in sim_points]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bindings", type=Path)
    ap.add_argument("schematic", type=Path, nargs="?")
    ap.add_argument("--points", type=Path)
    args = ap.parse_args()
    load = lambda p: json.loads(p.read_text(encoding="utf-8")) if p else None
    listed = load(args.points)
    found = problems(load(args.bindings), load(args.schematic), {p.get("name") or p.get("point_name") for p in listed} if listed else None)
    print("\n".join(found) or "PASS")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
