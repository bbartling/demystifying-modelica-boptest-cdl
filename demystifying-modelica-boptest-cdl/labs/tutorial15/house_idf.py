"""EnergyPlus IDFs for Lesson 15 (canonical single-zone writer — no OpenStudio)."""
from __future__ import annotations

from pathlib import Path

from canonical_house_idf import (  # noqa: WPS433
    BASELINE_ACH,
    BASELINE_LIGHTS_W_M2,
    TRUTH_ACH,
    TRUTH_LIGHTS_W_M2,
    write_annual_idf,
    write_freefloat_idf,
)

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results" / "idf"

__all__ = [
    "BASELINE_ACH",
    "BASELINE_LIGHTS_W_M2",
    "TRUTH_ACH",
    "TRUTH_LIGHTS_W_M2",
    "write_controlled_idf",
    "write_freefloat_idf",
]


def write_controlled_idf(*, ach: float, lights_w_m2: float, out: Path | None = None) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    target = out or (RESULTS / f"house_ach{ach}_lights{lights_w_m2}.idf")
    return write_annual_idf(ach=ach, lights_w_m2=lights_w_m2, path=target)