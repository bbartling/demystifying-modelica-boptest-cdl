"""Modelica house overview diagram (Lesson 15 topology, bundled for offline viewer)."""
from __future__ import annotations

from . import model
from .diagram_svg import load_diagram

DIAGRAM = model.LAB / "data" / "sources" / "LittleHouse.diagram.json"


def svg() -> str:
    return load_diagram(DIAGRAM)