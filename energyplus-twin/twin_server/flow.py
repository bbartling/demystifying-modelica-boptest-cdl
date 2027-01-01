"""Air and water of a building as networks: what flows from where to where, read from the nodes, branches and connectors of the model.

A link exists only when the text has it: two parts name the same node, a connector names two branches, or the loop object joins its two halves.
Its `by` says which. A node that nothing takes up is listed as an open end and never joined to the nearest part. The answer does not depend
on the order of the objects in the text. Parts that repeat side by side are named as groups, so a drawing can fold 64 terminals into two.
"""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from typing import Any, Mapping

from . import graph
from .idf import Item, Model

FORMAT = "twin-flow/v1"
WATER_WORDS = ("water", "condenser", "plant", "steam", "evaporator", "hot_node", "source_side", "load_side", "demand_side", "supply_side")
OUTDOORS = "outdoors"


def _ports(m: Model, item: Item, expand: Any) -> list[tuple[str, str, str]]:
    """(side, node, medium) of an object, by the names of its fields. A field that says neither inlet nor outlet gives none."""
    out = []

    def add(key: str, value: Any) -> None:
        if not isinstance(value, str) or not value or "node" not in key or any(w in key for w in ("schedule", "sensor", "setpoint", "control", "actuator")):
            return
        side = "in" if "inlet" in key or key in ("outdoor_air_stream_node_name", "return_air_stream_node_name") else "out" if "outlet" in key or key in ("mixed_air_node_name", "relief_air_stream_node_name") else None
        if side:
            coil = item.kind.casefold().startswith("coil:") and key.startswith("evaporator_")  # the air side of a DX coil
            medium = "water" if not coil and any(w in key for w in WATER_WORDS) and "_air_" not in f"_{key}_" else "air"
            out.extend((side, n, medium) for n in expand(value))
    for key, value in m.row(item).items():
        if isinstance(value, list):
            for line in value:
                for k, v in line.items():
                    add(k, v)
        else:
            add(key, value)
    return out


def _words(kind: str) -> str:
    """GroundHeatExchanger: ground heat exchanger."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", kind).casefold().replace("coolingtower", "cooling tower")


class _Flow:
    def __init__(self, m: Model):
        self.m, self.doc = m, graph.build(m, [])
        self.lists = {i.get(0).casefold(): [f for f in i.fields[1:] if f] for i in m.all("NodeList")}
        self.items = {(i.kind.casefold(), i.get(0).casefold()): i for i in m.items}
        self.equipment = {e["id"]: e for e in self.doc["equipment"]}
        self.ids = {(e["type"].casefold(), e["name"].casefold()): e["id"] for e in self.doc["equipment"]}
        self.zones = {z["id"]: z for z in self.doc["zones"]}
        self.outside = {n.casefold() for i in m.all("OutdoorAir:Node", "OutdoorAir:NodeList") for f in (i.fields[:1] if i.kind.casefold() == "outdoorair:node" else i.fields) if f for n in self.expand(f)}
        self.children: dict[str, list[str]] = defaultdict(list)
        for e in self.doc["equipment"]:
            if e.get("parent"):
                self.children[e["parent"]].append(e["id"])
        self.points: dict[str, dict[str, str]] = defaultdict(dict)
        for p in self.doc["points"]:
            if (leaf := {"System Node Temperature": "temp_c", "System Node Mass Flow Rate": "flow_kg_s"}.get(p.get("variable", ""))):
                self.points[p["key"].casefold()].setdefault(leaf, p["name"])
        self.air = self.air_parts()

    def expand(self, name: str) -> list[str]:
        return self.lists.get(name.casefold(), [name]) if name else []

    def below(self, ident: str) -> list[str]:
        out, stack = [], list(self.children[ident])
        while stack:
            out.append(stack.pop())
            stack += self.children[out[-1]]
        return out

    def part(self, ident: str, item: Item | None, category: str, **more: Any) -> dict[str, Any]:
        return {"id": ident, "name": item.get(0) if item else ident, "category": category, "object": item.kind if item else None, "line": item.line if item else None, "bypass": False, **more}

    def air_parts(self) -> dict[str, dict[str, Any]]:
        """Every part with air in and out. A container gives a node to the part inside that has the same one."""
        ports = {}
        for e in self.doc["equipment"]:
            if e["category"] != "air loop":
                item = self.items[e["type"].casefold(), e["name"].casefold()]
                ports[e["id"]] = [(side, node) for side, node, medium in _ports(self.m, item, self.expand) if medium == "air"]
        out = {}
        for ident, mine in ports.items():
            inner = {(side, n.casefold()) for c in self.below(ident) for side, n in ports.get(c, ())}
            left = [(side, n) for side, n in mine if (side, n.casefold()) not in inner]
            if left:
                e = self.equipment[ident]
                out[ident] = {**self.part(ident, self.items[e["type"].casefold(), e["name"].casefold()], e["category"], zones=sorted(e.get("serves", ())) if len(e.get("serves", ())) == 1 else []), "ports": left}
        for z in self.zones.values():
            out[z["id"]] = {**self.part(z["id"], self.items.get(("zone", z["name"].casefold())), "zone", zones=[z["id"]]), "ports": [*(("in", n) for n in z.get("inlets", ())), *(("out", n) for n in z.get("returns", ()))]}
        return out

    # --- networks ------------------------------------------------------------------------------
    def link(self, a: str, b: str, node: str, by: str, section: str, **more: Any) -> dict[str, Any]:
        return {"from": a, "to": b, "node": node, "by": by, "section": section, "points": dict(self.points.get(node.casefold(), {})), **more}

    def air_loop(self, item: Item) -> dict[str, Any]:
        row, ident = self.m.row(item), self.ids["airloophvac", item.get(0).casefold()]
        takes, gives = defaultdict(list), defaultdict(list)
        for p in self.air.values():
            for side, node in p["ports"]:
                (takes if side == "in" else gives)[node.casefold()].append(p["id"])
        start = self.expand(row["supply_side_inlet_node_name"])
        hop = {n.casefold(): self.expand(row["demand_side_inlet_node_names"]) for n in self.expand(row["supply_side_outlet_node_names"])}
        back = self.expand(row["demand_side_outlet_node_name"])
        members = {i for i in self.below(ident) if i in self.air}
        links, gaps, seen, reached = [], [], set(), set()
        todo = [(None, n, "unit") for n in start]
        while todo:
            source, node, section = todo.pop()
            low = node.casefold()
            if (source, low, section) in seen:
                continue
            seen.add((source, low, section))
            if section == "unit" and low in hop:
                for n in hop[low]:
                    found = takes.get(n.casefold(), [])
                    links += [self.link(source, t, n, "loop", "supply", from_node=node) for t in found if source]
                    if not found:
                        gaps.append({"part": source, "node": n, "side": "out", "why": "the air system hands its air to this node and nothing takes it"})
                    reached.update(found)
                    todo += self.next(found, "supply")
                continue
            if section == "return" and low in {n.casefold() for n in back}:
                for n in start:
                    links += [self.link(source, t, n, "loop", "return", from_node=node) for t in takes.get(n.casefold(), []) if source]
                continue
            found = takes.get(low, [])
            if not found and source is not None:
                fields = [k for k, v in self.m.row(self.items[self.air[source]["object"].casefold(), self.air[source]["name"].casefold()]).items() if isinstance(v, str) and v.casefold() == low]
                gaps.append({"part": source, "node": node, "side": "out", "why": OUTDOORS} if any("relief" in k or "exhaust" in k for k in fields) else {"part": source, "node": node, "side": "out", "why": "no other part takes air from this node"})
            links += [self.link(source, t, node, "node", section) for t in found if source]
            reached.update(found)
            todo += self.next(found, section)
        links = [l for l in links if l["to"]]
        if not any(takes.get(n.casefold()) for n in start):
            gaps.append({"part": None, "node": ", ".join(start), "side": "in", "why": "nothing takes the return air of this air system"})
        ids = members | reached
        fed = {n.casefold() for i in ids for side, n in self.air[i]["ports"] if side == "out"} | {n.casefold() for n in start} | {n.casefold() for v in hop.values() for n in v}
        for i in sorted(ids):
            for side, n in self.air[i]["ports"]:
                if side == "in" and n.casefold() not in fed:
                    gaps.append({"part": i, "node": n, "side": "in", "why": OUTDOORS if n.casefold() in self.outside else "no part of this air system gives air to this node"})
        return self.network(ident, item, "air", ids, links, gaps, {i: {k: v for k, v in self.air[i].items() if k != "ports"} for i in ids})

    def next(self, found: list[str], section: str) -> list[tuple[str, str, str]]:
        return [(t, n, "return" if t in self.zones else section) for t in found for side, n in self.air[t]["ports"] if side == "out"]

    def water_loop(self, item: Item) -> dict[str, Any]:
        row, condenser = self.m.row(item), item.kind.casefold() == "condenserloop"
        words = {"supply": ("condenser_side" if condenser else "plant_side", "condenser_side" if condenser else "plant_side"), "demand": ("demand_side", "condenser_demand_side" if condenser else "demand_side")}
        ident = self.ids[item.kind.casefold(), item.get(0).casefold()]
        parts: dict[str, dict[str, Any]] = {}
        links: list[dict[str, Any]] = []
        gaps: list[dict[str, Any]] = []
        ends: dict[str, dict[str, list[tuple[str, str]]]] = {}
        for section, (nodes, lists) in words.items():
            inlet, outlet = row[f"{nodes}_inlet_node_name"], row[f"{nodes}_outlet_node_name"]
            branches: dict[str, list[tuple[str, str, str]]] = {}
            listed = self.items.get(("branchlist", row.get(f"{lists}_branch_list_name", "").casefold()))
            for name in (listed.fields[1:] if listed else ()):
                branch = self.items.get(("branch", name.casefold()))
                if branch is None:
                    if name:
                        gaps.append({"part": None, "node": name, "side": "in", "why": "the branch list names this branch and the model does not have it"})
                    continue
                rows = []
                for line in next((v for v in self.m.row(branch).values() if isinstance(v, list)), []):
                    kind, called = line.get("component_object_type", ""), line.get("component_name", "")
                    thing = self.items.get((kind.casefold(), called.casefold()))
                    i = self.ids.get((kind.casefold(), called.casefold())) or f"{graph.slug(kind)}:{graph.slug(called)}"
                    if thing is None:
                        gaps.append({"part": i, "node": called, "side": "in", "why": f"the branch {name} names it and the model does not have it"})
                    e = self.equipment.get(i, {})
                    parts.setdefault(i, {**self.part(i, thing, e.get("category") or _words((thing.kind if thing else kind).split(":")[0])), "name": called, "zones": sorted(e.get("serves", ())) if len(e.get("serves", ())) == 1 else []})
                    rows.append((i, line.get("component_inlet_node_name", ""), line.get("component_outlet_node_name", "")))
                    own = {n.casefold() for _, n, _ in _ports(self.m, thing, self.expand)} if thing else set()
                    gaps += [{"part": i, "node": n, "side": side, "why": f"the branch {name} says so, and the part itself does not have this node"} for side, n in (("in", rows[-1][1]), ("out", rows[-1][2])) if own and n.casefold() not in own]
                for (a, _, out), (b, into, _) in zip(rows, rows[1:]):
                    if out.casefold() == into.casefold():
                        links.append(self.link(a, b, out, "node", section))
                    else:
                        gaps += [{"part": a, "node": out, "side": "out", "why": f"the next part of its branch takes water from {into}"}, {"part": b, "node": into, "side": "in", "why": f"the part before it gives water to {out}"}]
                branches[name.casefold()] = rows
            joined_in, joined_out = set(), set()
            connectors = self.items.get(("connectorlist", row.get(f"{lists}_connector_list_name", "").casefold()))
            for n in (1, 2):
                line = self.m.row(connectors) if connectors else {}
                kind, called = line.get(f"connector_{n}_object_type", ""), line.get(f"connector_{n}_name", "")
                joint = self.items.get((kind.casefold(), called.casefold()))
                if joint is None:
                    if called:
                        gaps.append({"part": None, "node": called, "side": "in", "why": "the connector list names it and the model does not have it"})
                    continue
                split, r = kind.casefold().endswith("splitter"), self.m.row(joint)
                i = f"{graph.slug(kind)}:{graph.slug(called)}"
                parts[i] = self.part(i, joint, "splitter" if split else "mixer", zones=[])
                one = r["inlet_branch_name" if split else "outlet_branch_name"]
                many = [v for g in r.values() if isinstance(g, list) for x in g for v in x.values() if v]
                for name, before in ([(one, True)] + [(b, False) for b in many]) if split else ([(one, False)] + [(b, True) for b in many]):
                    rows = branches.get(name.casefold())
                    if not rows:
                        gaps.append({"part": i, "node": name, "side": "in" if before else "out", "why": "it names this branch, and the branch is not in the list of this side"})
                        continue
                    links.append(self.link(rows[-1][0], i, rows[-1][2], "connector", section) if before else self.link(i, rows[0][0], rows[0][1], "connector", section))
                    (joined_out if before else joined_in).add(name.casefold())
                if split:
                    for name in many:
                        rows = branches.get(name.casefold()) or []
                        if rows and all((parts[x]["object"] or "").casefold().startswith("pipe:") for x, _, _ in rows) and len(many) > 1:
                            for x, _, _ in rows:
                                parts[x]["bypass"] = True
            first = [(rows[0][0], rows[0][1]) for n, rows in branches.items() if rows and n not in joined_in]
            last = [(rows[-1][0], rows[-1][2]) for n, rows in branches.items() if rows and n not in joined_out]
            for (i, node), limit, side in [*((f, inlet, "in") for f in first), *((l, outlet, "out") for l in last)]:
                if node.casefold() != limit.casefold():
                    gaps.append({"part": i, "node": node, "side": side, "why": f"no connector names its branch, and the {section} side {'begins' if side == 'in' else 'ends'} at {limit}"})
            ends[section] = {"in": [f for f in first if f[1].casefold() == inlet.casefold()], "out": [l for l in last if l[1].casefold() == outlet.casefold()]}
        for a, b in (("supply", "demand"), ("demand", "supply")):
            links += [self.link(x, y, into, "loop", "supply" if a == "supply" else "return", from_node=out) for x, out in ends[a]["out"] for y, into in ends[b]["in"]]
            if not ends[a]["out"] or not ends[b]["in"]:
                gaps.append({"part": None, "node": row[f"{words[a][0]}_outlet_node_name"], "side": "out", "why": f"the {a} side does not reach the {b} side of this loop"})
        sizing = next((i for i in self.m.all("Sizing:Plant") if i.get(0).casefold() == item.get(0).casefold()), None)
        kind = "condenser water" if condenser else {"heating": "hot water", "cooling": "chilled water", "condenser": "condenser water", "steam": "steam"}.get(self.m.value(sizing, "loop_type").casefold() if sizing else "", "water")
        return self.network(ident, item, kind, set(parts), links, gaps, parts)

    def network(self, ident: str, item: Item, medium: str, ids: set[str], links: list[dict[str, Any]], gaps: list[dict[str, Any]], parts: Mapping[str, dict[str, Any]]) -> dict[str, Any]:
        unique = {(l["from"], l["to"], l["node"].casefold(), l["section"]): l for l in links}
        links = [unique[k] for k in sorted(unique)]
        gaps = sorted({(g["part"] or "", g["node"], g["side"]): g for g in gaps}.values(), key=lambda g: (g["part"] or "", g["node"], g["side"]))
        touched = {l["from"] for l in links} | {l["to"] for l in links}
        rows = [{**parts[i], "connected": i in touched} for i in sorted(ids)]
        return {"id": ident, "name": item.get(0), "medium": medium, "object": item.kind, "line": item.line, "parts": rows, "links": links, "missing": [g for g in gaps if g["why"] != OUTDOORS],
                "outdoors": [g for g in gaps if g["why"] == OUTDOORS], "groups": _groups(rows, links)}


def _groups(parts: list[dict[str, Any]], links: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Chains side by side after one part that have the same kinds of parts and end at the same one."""
    kind = {p["id"]: p for p in parts}
    after, before = defaultdict(list), defaultdict(list)
    for l in links:
        after[l["from"]].append(l["to"])
        before[l["to"]].append(l["from"])
    found: dict[tuple, list[list[str]]] = defaultdict(list)
    for start in sorted(after):
        if len(after[start]) < 3:
            continue
        for first in sorted(set(after[start])):
            chain, at = [], first
            while at not in chain and at != start and len(set(before[at])) == 1 and len(set(after[at])) <= 1:
                chain.append(at)
                if not after[at]:
                    break
                at = after[at][0]
            if chain and not any(kind[c]["bypass"] for c in chain):
                found[start, tuple(f"{kind[c]['object']}" for c in chain), at if at not in chain else ""].append(chain)
    return [{"id": "group:" + hashlib.sha256(repr(key).encode()).hexdigest()[:10], "after": key[0], "before": key[2] or None, "kinds": [kind[c]["category"] for c in chains[0]], "objects": list(key[1]), "members": chains}
            for key, chains in sorted(found.items(), key=lambda kv: repr(kv[0])) if len(chains) > 1]


# Objects that are a piece of equipment, also of kinds that nobody here has looked at. The second list only groups others that are drawn.
EQUIPMENT = re.compile(r"(coil|fan|pump|headeredpumps|chiller|boiler|airterminal|zonehvac|heatexchanger|humidifier|dehumidifier|coolingtower|fluidcooler|evaporativecooler|evaporativefluidcooler|waterheater|heatpump|"
                       r"district(cooling|heating)|groundheatexchanger|thermalstorage|centralheatpumpsystem|airconditioner|solarcollector|airloophvac:(unitary|dedicatedoutdoorairsystem)|refrigeration:(case|compressor|walkin))", re.IGNORECASE)
GROUPS = re.compile(r"(zonehvac:(equipment|airdistributionunit)|coilsystem:|airloophvac:outdoorairsystem|.*(:list|performance|:sizing|parameters|:speeddata|equipmentlist|:design|:speed|:operatingmode|:properties|responsefactors|:array)$|refrigeration:.*list)", re.IGNORECASE)


def not_drawn(m: Model, drawn: set[str]) -> list[dict[str, Any]]:
    """Equipment of the model that no drawing has. An empty list is a promise to whoever trusts the drawing."""
    return [{"name": i.get(0), "object": i.kind, "line": i.line} for i in m.items if EQUIPMENT.match(i.kind) and not GROUPS.match(i.kind) and i.get(0) and i.get(0).casefold() not in drawn]


def build(m: Model) -> dict[str, Any]:
    f = _Flow(m)
    nets = [f.air_loop(i) for i in m.all("AirLoopHVAC")] + [f.water_loop(i) for i in m.all("PlantLoop", "CondenserLoop")]
    nets.sort(key=lambda n: (n["medium"] != "air", n["medium"], n["id"]))
    where: dict[str, list[str]] = defaultdict(list)
    for n in nets:
        for p in n["parts"]:
            where[p["id"]].append(n["id"])
    for n in nets:
        for p in n["parts"]:
            p["also_in"] = [x for x in where[p["id"]] if x != n["id"]]
    alone = [{"id": e["id"], "name": e["name"], "category": e["category"], "zones": sorted(e.get("serves", ())), "why": "it works in its room without an air system" if e["category"] == "zone unit" and e.get("serves") else "its nodes meet no air or water system"}
             for e in f.doc["equipment"] if (e["id"] in f.air or e["category"] == "zone unit") and e["id"] not in where and e["category"] != "air loop"]
    there = set(where) | {e["id"] for e in alone}
    for e in alone:
        e["whole"] = not any(i in there for i in f.below(e["id"]))  # nothing of it has a place of its own, so that the unit itself has to be drawn
    drawn = {p["name"].casefold() for n in nets for p in n["parts"]} | {e["name"].casefold() for e in alone}
    drawn |= {e["name"].casefold() for e in f.doc["equipment"] if any(f.equipment[i]["name"].casefold() in drawn for i in f.below(e["id"]))}  # a unit is drawn by what is in it
    return {"format": FORMAT, "networks": nets, "alone": sorted(alone, key=lambda e: e["id"]), "not_drawn": not_drawn(m, drawn), "note": "A link is drawn only where the model has it. An open end is listed under missing."}
