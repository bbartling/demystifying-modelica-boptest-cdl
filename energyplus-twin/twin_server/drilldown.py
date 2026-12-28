"""One piece of equipment at one minute: what is before and after it in the air stream, and what is known about it.

Everything comes from the relations of the building graph. A value says where it is from: simulated, measured or command. What is not
known is "missing", with the reason and with what would supply it. A measurement is never filled with a simulated value.
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from . import airside

QUANTITIES = {"temp_c": ("degC", "System Node Temperature", "air temperature sensor"), "humidity_ratio": ("kg/kg", "System Node Humidity Ratio", "air humidity sensor"),
              "flow_kg_s": ("kg/s", "System Node Mass Flow Rate", "air flow sensor")}
HEAT = ("sensible_w", "total_w")


def value(v: Any, unit: str | None, source: str, point: str | None, ts: str | None = None, age_s: float | None = None, quality: str | None = None, receipt: str | None = None) -> dict[str, Any]:
    return {"value": v, "unit": unit, "source": source, "point": point, "ts": ts, "age_s": age_s, "quality": quality, **({"receipt": receipt} if receipt else {})}


def missing(unit: str | None, point: str | None, why: str, needed: str) -> dict[str, Any]:
    return {**value(None, unit, "missing", point), "why": why, "needed": needed}


def neighbours(graph: Mapping[str, Any], ident: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """What is directly upstream and downstream, and the parts. A part whose air goes on inside its equipment has that equipment as neighbour,
    and the two ends of an air loop are joined to its splitters and mixers, which the node names alone do not join."""
    items = {e["id"]: e for e in [*graph["equipment"], *graph["zones"]]}
    fold = lambda names: {n.casefold() for n in names or ()}
    links = [(c["from"], c["to"], f"node {c['node']}") for c in graph["connections"]]
    entered, left = {b for _, b, _ in links}, {a for a, _, _ in links}

    def loop_of(e: Mapping[str, Any]) -> str | None:
        while e and e.get("category") != "air loop":
            e = items.get(e.get("parent"))
        return e["id"] if e else None

    for loop in (e for e in graph["equipment"] if e["category"] == "air loop"):
        inside = [e for e in graph["equipment"] if e["id"] != loop["id"] and loop_of(e) == loop["id"]]
        for side, ends, other in (("outlets", fold(loop.get("outlets")), "splitter"), ("inlets", fold(loop.get("inlets")), "mixer")):
            end = [e for e in inside if ends & fold(e.get(side))]
            far = [e for e in inside if e["category"] in (other, "plenum") and e["id"] not in (entered if other == "splitter" else left)]
            for a in end:
                for b in far:
                    pair = (a["id"], b["id"]) if other == "splitter" else (b["id"], a["id"])
                    links.append((*pair, f"air loop {loop['name']}"))
            if ident == loop["id"] or not end:  # seen from the loop itself these are its neighbours
                links += [(loop["id"], b["id"], f"air loop {loop['name']}") if other == "splitter" else (b["id"], loop["id"], f"air loop {loop['name']}") for b in far]
    parts = [e["id"] for e in graph["equipment"] if e.get("parent") == ident]
    mine = {ident}
    while more := {e["id"] for e in graph["equipment"] if e.get("parent") in mine} - mine:
        mine |= more
    if items[ident].get("category") == "air loop":  # its parts are what it joins to
        mine = {ident}
    up = {a: via for a, b, via in links if b in mine and a not in mine}
    down = {b: via for a, b, via in links if a in mine and b not in mine}
    own, parent = items[ident], items.get(items[ident].get("parent"))
    if parent and parent.get("category") != "air loop":
        if not up and fold(parent.get("outlets")) & fold(own.get("inlets")) and not fold(parent.get("inlets")) & fold(own.get("inlets")):
            up[parent["id"]] = f"part of it, node {own['inlets'][0]}"
    name = lambda found: [{"id": i, "name": items[i]["name"], "category": items[i].get("category", "zone"), "via": via} for i, via in sorted(found.items())]
    return name(up), name(down), parts


def _node(item: Mapping[str, Any], side: str) -> str | None:
    """The one air node of a side. A terminal lists its damper outlet and then the outlet of the whole unit."""
    names = item.get("inlets" if side == "inlet" else "outlets") or []
    if side == "inlet":
        return names[0] if len(names) == 1 else None
    return names[-1] if names and item.get("category") not in ("splitter", "outdoor air mixer") else None


def _places(graph: Mapping[str, Any], item: Mapping[str, Any], side: str, quantity: str) -> list[str]:
    """The points of the model that stand for this quantity on this side: its own first, then those of others on the same node."""
    loop = item.get("category") == "air loop"
    leaf = f"{({'inlet': 'return', 'outlet': 'supply'}[side] if loop else side)}_{quantity}"
    own = [p["name"] for p in graph["points"] if p["object"] == item["id"] and p["name"].rpartition(".")[2] == leaf]
    node = None if loop else _node(item, side)
    same = [p["name"] for p in graph["points"] if node and p.get("variable") == QUANTITIES[quantity][1] and str(p.get("key", "")).casefold() == node.casefold()]
    return list(dict.fromkeys([*own, *same]))


def view(graph: Mapping[str, Any], ident: str, reader: Any) -> dict[str, Any]:
    """`reader` knows one minute: simulated(points, unit), measured(points, unit, what) and command(point) give values as above, and
    sample() gives the simulated values by point name. KeyError: the model has no such equipment or zone."""
    zone = next((z for z in graph["zones"] if z["id"] == ident), None)
    item = {**zone, "category": "zone", "inlets": zone.get("inlets") or []} if zone else next((e for e in graph["equipment"] if e["id"] == ident), None)
    if item is None:
        raise KeyError(ident)
    up, down, parts = neighbours(graph, ident)
    sides = {}
    for label, side in (("entering", "inlet"), ("leaving", "outlet")):
        sides[label] = {}
        for quantity, (unit, _, sensor) in QUANTITIES.items():
            places = _places(graph, item, side, quantity) if not (zone and side == "outlet") else []
            if places:
                sides[label][quantity] = {"simulated": reader.simulated(places, unit), "measured": reader.measured(places, unit, sensor)}
                continue
            why = "the model has no point for this at one air node of this equipment; the neighbours and the points list may show it"
            sides[label][quantity] = {s: missing(unit, None, why, f"an {sensor} at the {side} of {item['name']}") for s in ("simulated", "measured")}
    mine = {ident, *parts}
    rows = [r for r in airside.describe(graph, reader.sample())["balances"] if r["id"] == ident or r["id"] == item.get("parent") and r["what"] == "reheat" and item["category"] == "heating coil"]
    row = rows[0] if rows else None
    heat = {}
    for key in HEAT:
        sim = value(row["air"][key], "W", "simulated", None, reader.ts, 0.0, reader.quality) if row and row["air"] else missing(
            "W", None, (row["why"] or row["state"]) if row else "no heat balance can be made for this equipment from the model points", "temperature, humidity ratio and mass flow of the air on both sides")
        heat[key] = {"simulated": sim, "measured": missing("W", None, "heat is not measured here, and it is not made from a mix of measured and simulated values",
                                                           "air temperature, humidity and flow sensors on both sides")}
    points, commands = [], []
    for p in graph["points"]:
        if p["object"] not in mine:
            continue
        if p["direction"] == "input":
            commands.append({"point": p["name"], "label": p.get("label"), **reader.command(p["name"], p.get("unit"))})
        else:
            points.append({"point": p["name"], "label": p.get("label"), "simulated": reader.simulated([p["name"]], p.get("unit")), "measured": reader.measured([p["name"]], p.get("unit"), "sensor for this point")})
    return {"kind": "equipment", "equipment": {"id": ident, "name": item["name"], "category": item["category"], "type": item.get("type"), "parent": item.get("parent"), "parts": parts, "serves": item.get("serves") or []},
            "upstream": up, "downstream": down, **sides, "heat": {**heat, "what": row["what"] if row else None}, "points": points, "commands": commands}
