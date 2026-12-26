"""Read the two hysteresis blocks used by this lesson, not arbitrary Modelica."""
from __future__ import annotations

import math
import re
from pathlib import Path


def hysteresis_params(mo_path: Path | None = None) -> tuple[float, float]:
    """The Python examples support one shared symmetric band and start OFF."""
    mo_path = mo_path or Path(__file__).resolve().parent / "models" / "HeatingThermostat.mo"
    text = re.sub(r"//[^\n]*|/\*.*?\*/", "", mo_path.read_text(encoding="utf-8"), flags=re.S)
    bands = []
    for name in ("hysHea", "hysCoo"):
        matches = re.findall(rf"\bHysteresis\s+{name}\s*\(([^()]*)\)", text)
        if len(matches) != 1:
            raise ValueError(f"Expected one Hysteresis {name} declaration in {mo_path}")
        fields = [item.partition("=") for item in matches[0].split(",")]
        values = {key.strip(): value.strip() for key, _, value in fields}
        if len(fields) != 3 or set(values) != {"uLow", "uHigh", "pre_y_start"}:
            raise ValueError(f"{name} requires uLow, uHigh and pre_y_start in this lesson")
        low, high = float(values["uLow"]), float(values["uHigh"])
        if not math.isfinite(high) or high <= 0 or low != -high or values["pre_y_start"] != "false":
            raise ValueError(f"{name} needs symmetric thresholds and pre_y_start=false in this lesson")
        bands.append((low, high))
    if bands[0] != bands[1]:
        raise ValueError("Use the same hysteresis thresholds on hysHea and hysCoo in this lesson")
    return bands[0]


def hysteresis_band_k(mo_path: Path | None = None) -> float:
    """Half the hysteresis width in kelvin."""
    return hysteresis_params(mo_path)[1]
