"""SVG overview parsed from Modelica connect() lines in the bundled plant model."""
from __future__ import annotations

import re
from pathlib import Path

from . import model
from .diagram_svg import layout_from_positions

PLANT = model.LAB / "data" / "sources" / "Stage06_Plant.mo"

# Instances shown in the viewer diagram (must appear in the .mo source).
_OVERVIEW = frozenset(
    {
        "uHeat",
        "uCool",
        "TRoomSensor",
        "weaDat",
        "weaBus",
        "roo",
        "zone",
        "hvac",
        "senHvac",
        "infilHeat",
        "infil",
        "multiplexGains",
        "qRadGai_per_m2",
        "qConGai_per_m2",
        "gainRad",
        "gainConv",
    }
)

_CONNECT = re.compile(
    r"connect\s*\(\s*([\w]+)(?:\[[^\]]*\])?(?:\.\w+)?\s*,\s*([\w]+)(?:\[[^\]]*\])?(?:\.\w+)?\s*\)\s*;",
    re.I,
)
_DECL = re.compile(
    r"^\s+(?:Modelica|Buildings|Real)\.[\w.]+\s+(\w+)\s*[;(\[]",
    re.M,
)


def _instance(port: str) -> str:
    return port.split("[", 1)[0].strip()


def _labels(mo: str) -> dict[str, str]:
    labels: dict[str, str] = {}
    for m in _DECL.finditer(mo):
        name = m.group(1)
        if name in _OVERVIEW:
            labels[name] = name
    for line in mo.splitlines():
        if "BooleanInput" in line and "uHeat" in line:
            labels["uHeat"] = "uHeat"
        if "BooleanInput" in line and "uCool" in line:
            labels["uCool"] = "uCool"
        if "RealOutput" in line and "TRoomSensor" in line:
            labels["TRoomSensor"] = "TRoomSensor"
        if "ReaderTMY3" in line and "weaDat" in line:
            labels["weaDat"] = "weaDat"
        if "FourElements" in line and "zone" in line:
            labels["zone"] = "zone"
        if "MixedAir" in line and "roo" in line:
            labels["roo"] = "MixedAir zone"
    return labels


def _edges(mo: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for a, b in _CONNECT.findall(mo):
        src, dst = _instance(a), _instance(b)
        if src in _OVERVIEW and dst in _OVERVIEW:
            out.append((src, dst))
    return out


def _kind(name: str, mo: str) -> str:
    if name in ("uHeat", "uCool"):
        return "input"
    if name == "TRoomSensor":
        return "output"
    return "block"


def _layout(nodes: list[str], edges: list[tuple[str, str]]) -> dict[str, tuple[int, int]]:
    rank: dict[str, int] = {n: 0 for n in nodes}
    for _ in range(len(nodes) + 2):
        for src, dst in edges:
            if rank[dst] < rank[src] + 1:
                rank[dst] = rank[src] + 1
    layers: dict[int, list[str]] = {}
    for n in nodes:
        layers.setdefault(rank[n], []).append(n)
    order = [
        "uHeat",
        "uCool",
        "weaDat",
        "weaBus",
        "qRadGai_per_m2",
        "multiplexGains",
        "gainRad",
        "gainConv",
        "infilHeat",
        "infil",
        "hvac",
        "senHvac",
        "roo",
        "zone",
        "TRoomSensor",
    ]
    pos: dict[str, tuple[int, int]] = {}
    col_w = 138
    row_h = 52
    for layer, ids in sorted(layers.items()):
        ids.sort(key=lambda x: order.index(x) if x in order else 99)
        for i, nid in enumerate(ids):
            pos[nid] = (24 + layer * col_w, 32 + i * row_h)
    return pos


def doc_from_source(mo: str) -> dict:
    labels = _labels(mo)
    present = [n for n in sorted(_OVERVIEW) if n in labels or n in mo]
    edges = _edges(mo)
    for src, dst in edges:
        if src not in present:
            present.append(src)
        if dst not in present:
            present.append(dst)
    positions = _layout(present, edges)
    nodes = []
    for nid in present:
        if nid not in positions:
            continue
        x, y = positions[nid]
        label = labels.get(nid, nid)
        nodes.append(
            {
                "id": nid,
                "label": label,
                "kind": _kind(nid, mo),
                "x": x,
                "y": y,
                "w": min(124, max(72, 7 * len(label) + 16)),
            }
        )
    return {
        "title": "Stage06_Plant connect overview",
        "nodes": nodes,
        "connections": [{"from": a, "to": b} for a, b in edges],
    }


def svg() -> str:
    mo = PLANT.read_text(encoding="utf-8")
    doc = doc_from_source(mo)
    max_x = max((n["x"] + n.get("w", 112) for n in doc["nodes"]), default=400)
    max_y = max((n["y"] + 48 for n in doc["nodes"]), default=280)
    return layout_from_positions(doc, width=max(720, max_x + 48), height=max(320, max_y + 40))