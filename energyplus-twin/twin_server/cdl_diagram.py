"""Offline SVG for the course CDL thermostat fixture."""
from __future__ import annotations

import json
from pathlib import Path

from . import model
from .diagram_svg import layout_from_positions

FIXTURE = model.LAB / "data" / "sources" / "HeatingThermostat.cdl.json"

# Left-to-right signal flow (heat path upper, cool path lower; TRoom fans both).
_CDL_LAYOUT = {
    "title": "CDL thermostat",
    "nodes": [
        {"id": "TSetHeat", "label": "TSetHeat", "kind": "input", "x": 24, "y": 44},
        {"id": "TRoom", "label": "TRoom", "kind": "input", "x": 24, "y": 132},
        {"id": "TSetCool", "label": "TSetCool", "kind": "input", "x": 24, "y": 220},
        {"id": "errHea", "label": "errHea", "kind": "block", "x": 200, "y": 72},
        {"id": "hysHea", "label": "hysHea", "kind": "block", "x": 360, "y": 72},
        {"id": "heating", "label": "heating", "kind": "output", "x": 520, "y": 72},
        {"id": "errCoo", "label": "errCoo", "kind": "block", "x": 200, "y": 188},
        {"id": "hysCoo", "label": "hysCoo", "kind": "block", "x": 360, "y": 188},
        {"id": "cooling", "label": "cooling", "kind": "output", "x": 520, "y": 188},
    ],
    "connections": [
        {"from": "TSetHeat", "to": "errHea"},
        {"from": "TRoom", "to": "errHea"},
        {"from": "errHea", "to": "hysHea"},
        {"from": "hysHea", "to": "heating"},
        {"from": "TRoom", "to": "errCoo"},
        {"from": "TSetCool", "to": "errCoo"},
        {"from": "errCoo", "to": "hysCoo"},
        {"from": "hysCoo", "to": "cooling"},
    ],
}


def _block_id(port: str) -> str:
    return port.split(".", 1)[0]


def _doc() -> dict:
    base = json.loads(FIXTURE.read_text(encoding="utf-8"))
    raw = base.get("connections") or _CDL_LAYOUT["connections"]
    conns = [{"from": _block_id(c["from"]), "to": _block_id(c["to"])} for c in raw]
    return {**_CDL_LAYOUT, "connections": conns}


def svg() -> str:
    return layout_from_positions(_doc())


def fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))