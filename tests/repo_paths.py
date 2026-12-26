"""Repository layout after the course / application split."""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
COURSE = REPO / "demystifying-modelica-boptest-cdl"
LABS = COURSE / "labs"
APP = REPO / "energyplus-twin"