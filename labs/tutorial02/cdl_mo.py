"""Read CDL hysteresis parameters from HeatingThermostat.mo."""
from __future__ import annotations

import re
from pathlib import Path

HYST = re.compile(
    r"Hysteresis\s+hysHea\s*\(\s*uLow\s*=\s*(?P<low>[-\d.]+)\s*,\s*uHigh\s*=\s*(?P<high>[-\d.]+)",
    re.MULTILINE,
)


def hysteresis_params(mo_path: Path | None = None) -> tuple[float, float]:
    mo_path = mo_path or Path(__file__).resolve().parent / "models" / "HeatingThermostat.mo"
    text = mo_path.read_text(encoding="utf-8")
    match = HYST.search(text)
    if not match:
        raise ValueError(f"Could not find hysHea Hysteresis parameters in {mo_path}")
    return float(match.group("low")), float(match.group("high"))


def hysteresis_band_k(mo_path: Path | None = None) -> float:
    """Positive band in kelvin (magnitude of uHigh)."""
    _low, high = hysteresis_params(mo_path)
    return abs(high)