"""Ids of a building before and after an edit.

An id of the graph is the kind of a thing with its EnergyPlus name, so a renamed object gets another id. A binding to a real point must not
follow by guesswork: this module lists what could be meant and why, and never decides.
"""
from __future__ import annotations

from typing import Any, Mapping


def _signs(doc: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """What describes a thing apart from its own name: its kind, its nodes, and the names around it."""
    out = {}
    for z in doc["zones"]:
        out[z["id"]] = {"name": z["name"], "kind": "zone", "nodes": {n.casefold() for n in (z.get("air_node"), *z.get("inlets", ()), *z.get("returns", ())) if n},
                        "near": {("equipment", e) for e in z.get("equipment", ())} | {("surface", s.casefold()) for s in z.get("surfaces", ())}}
    for e in doc["equipment"]:
        out[e["id"]] = {"name": e["name"], "kind": e["type"].casefold(), "nodes": {n.casefold() for n in (*e.get("inlets", ()), *e.get("outlets", ()))},
                        "near": {("serves", z) for z in e.get("serves", ())} | ({("parent", e["parent"])} if e.get("parent") else set())}
    return out


def compare(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    old, new = _signs(before), _signs(after)
    gone, fresh = [i for i in old if i not in new], [i for i in new if i not in old]
    moved, rows = [], []
    for i in (i for i in old if i in new):
        if old[i]["kind"] != new[i]["kind"] or (old[i]["nodes"] and not old[i]["nodes"] & new[i]["nodes"]):
            moved.append({"id": i, "name": new[i]["name"], "why": "it has another type now" if old[i]["kind"] != new[i]["kind"] else "none of its nodes is the same, so it can be in another place"})
    for i in gone:
        options = []
        for j in fresh:
            if new[j]["kind"] != old[i]["kind"]:
                continue
            nodes, near = old[i]["nodes"] & new[j]["nodes"], old[i]["near"] & new[j]["near"]
            if nodes or near:
                options.append({"id": j, "name": new[j]["name"], "same_nodes": len(nodes), "same_neighbours": len(near)})
        options.sort(key=lambda o: (-o["same_nodes"], -o["same_neighbours"], o["id"]))
        rows.append({"id": i, "name": old[i]["name"], "kind": old[i]["kind"], "options": options[:10], "more_options": max(0, len(options) - 10),
                     "state": "gone" if not options else "one possibility" if len(options) == 1 else "ambiguous",
                     "ask": f"{old[i]['name']} is not in the new model." + ("" if not options else f" Is it {options[0]['name']} now?" if len(options) == 1 else f" {len(options)} new objects could be it. Which one?")})
    points_new = {p["name"] for p in after["points"]}
    return {"kept": sum(i in new for i in old), "gone": rows, "new": fresh, "moved": moved, "points_gone": sorted(p["name"] for p in before["points"] if p["name"] not in points_new),
            "note": "Nothing is mapped by itself. A binding to a point that is gone gives no value until somebody chooses."}
