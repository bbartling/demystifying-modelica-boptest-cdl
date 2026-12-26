"""Offline SVG block diagram for the course CDL thermostat fixture (not CXF JSON-LD)."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

from . import model

FIXTURE = model.LAB / "data" / "sources" / "HeatingThermostat.cdl.json"


def _layout(doc: dict) -> str:
    instances = doc.get("instances") or []
    inputs = [i for i in instances if i.get("kind") == "input"]
    outputs = [i for i in instances if i.get("kind") == "output"]
    blocks = [i for i in instances if i.get("kind") == "block"]
    w, h, gap = 118, 42, 28
    col_x = [40, 200, 360, 520]

    def box(x: int, y: int, label: str, kind: str) -> ET.Element:
        g = ET.Element("g", attrib={"class": f"cdl-{kind}"})
        ET.SubElement(g, "rect", attrib={"x": str(x), "y": str(y), "width": str(w), "height": str(h), "rx": "6"})
        t = ET.SubElement(g, "text", attrib={"x": str(x + w // 2), "y": str(y + h // 2 + 5), "text-anchor": "middle"})
        t.text = label
        return g

    svg = ET.Element(
        "svg",
        attrib={
            "xmlns": "http://www.w3.org/2000/svg",
            "viewBox": "0 0 680 320",
            "role": "img",
            "aria-label": "CDL thermostat connections",
        },
    )
    style = ET.SubElement(
        svg,
        "style",
    )
    style.text = (
        ".cdl-input rect{fill:#1b3a5c;stroke:#6db3ff;stroke-width:1.5}"
        ".cdl-block rect{fill:#243040;stroke:#8fa3b8}"
        ".cdl-output rect{fill:#3a2a12;stroke:#ffb020;stroke-width:1.5}"
        "text{font:600 12px Outfit,system-ui,sans-serif;fill:#e8eef4}"
    )
    y0 = 36
    for i, node in enumerate(inputs):
        svg.append(box(col_x[0], y0 + i * (h + gap), node["name"], "input"))
    for i, node in enumerate(blocks):
        svg.append(box(col_x[1 + (i % 2)], 50 + i * (h + 16), node["name"], "block"))
    for i, node in enumerate(outputs):
        svg.append(box(col_x[3], y0 + i * (h + gap), node["name"], "output"))

    conn_notes = ET.SubElement(svg, "text", attrib={"x": "40", "y": "300", "class": "cdl-notes"})
    conn_notes.text = f"{len(doc.get('connections') or [])} CDL connections (see source JSON)"

    return ET.tostring(svg, encoding="unicode")


def svg() -> str:
    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return _layout(doc)


def fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))