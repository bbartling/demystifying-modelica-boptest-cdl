"""Small offline SVG diagrams from node/edge JSON (CDL fixture, Modelica house overview)."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def _centers(positions: dict[str, tuple[int, int, int, int]], node: str) -> tuple[int, int]:
    x, y, w, h = positions[node]
    return x + w, y + h // 2


def _left_center(positions: dict[str, tuple[int, int, int, int]], node: str) -> tuple[int, int]:
    x, y, w, h = positions[node]
    return x, y + h // 2


def layout_from_positions(
    doc: dict[str, Any],
    *,
    width: int = 720,
    height: int = 340,
    w: int = 112,
    h: int = 40,
) -> str:
    nodes = {n["id"]: n for n in doc.get("nodes") or []}
    positions: dict[str, tuple[int, int, int, int]] = {}
    for n in doc.get("nodes") or []:
        nw = int(n.get("w", w))
        nh = int(n.get("h", h))
        positions[n["id"]] = (int(n["x"]), int(n["y"]), nw, nh)

    svg = ET.Element(
        "svg",
        attrib={
            "xmlns": "http://www.w3.org/2000/svg",
            "viewBox": f"0 0 {width} {height}",
            "role": "img",
            "aria-label": doc.get("title", "Diagram"),
            "class": "twin-diagram",
        },
    )
    defs = ET.SubElement(svg, "defs")
    marker = ET.SubElement(
        defs,
        "marker",
        attrib={"id": "arrow", "markerWidth": "8", "markerHeight": "8", "refX": "7", "refY": "3", "orient": "auto"},
    )
    ET.SubElement(marker, "path", attrib={"d": "M0,0 L7,3 L0,6", "fill": "var(--diagram-wire, #5b9fd4)"})

    for n in doc.get("nodes") or []:
        nid, kind, label = n["id"], n.get("kind", "block"), n.get("label", n["id"])
        x, y, nw, nh = positions[nid]
        g = ET.SubElement(svg, "g", attrib={"class": f"diagram-{kind}", "data-node": nid})
        ET.SubElement(g, "rect", attrib={"x": str(x), "y": str(y), "width": str(nw), "height": str(nh), "rx": "6"})
        t = ET.SubElement(
            g,
            "text",
            attrib={"x": str(x + nw // 2), "y": str(y + nh // 2 + 4), "text-anchor": "middle", "class": "diagram-label"},
        )
        t.text = label if len(label) <= 22 else f"{label[:20]}…"

    for conn in doc.get("connections") or []:
        src, dst = conn.get("from", ""), conn.get("to", "")
        if src not in positions or dst not in positions:
            continue
        x1, y1 = _centers(positions, src)
        x2, y2 = _left_center(positions, dst)
        _, sy, _, sh = positions[src]
        _, dy, _, dh = positions[dst]
        if x2 < x1 - 8:
            bend = max(sy + sh, dy + dh) + 36
            d = f"M{x1},{y1} L{x1},{bend} L{x2},{bend} L{x2},{y2}"
        else:
            mid = (x1 + x2) // 2
            d = f"M{x1},{y1} C{mid},{y1} {mid},{y2} {x2},{y2}"
        ET.SubElement(
            svg,
            "path",
            attrib={
                "class": "diagram-wire",
                "fill": "none",
                "stroke": "var(--diagram-wire, #5b9fd4)",
                "stroke-width": "1.4",
                "marker-end": "url(#arrow)",
                "d": d,
            },
        )

    return ET.tostring(svg, encoding="unicode")


def load_diagram(path: Path) -> str:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return layout_from_positions(doc)