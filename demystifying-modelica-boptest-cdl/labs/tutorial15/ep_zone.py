"""Pick the conditioned zone temperature column from EnergyPlus CSV exports."""
from __future__ import annotations

from canonical_house_idf import ZONE


def zone_mean_air_column(columns: list[str], *, zone: str = ZONE) -> str:
    exact = f"{zone}:Zone Mean Air Temperature"
    for col in columns:
        if col.startswith(exact):
            return col
    for col in columns:
        if zone in col and "Zone Mean Air Temperature" in col:
            return col
    raise RuntimeError(f"No Zone Mean Air Temperature for zone {zone!r} in columns: {columns}")