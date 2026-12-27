"""ASHRAE 231 CDL zone thermostat (Lesson 2 Hysteresis blocks), Python twin of edge_cdl.js."""
from __future__ import annotations

import os
from dataclasses import dataclass

# Same 600 s Lesson 2 cadence is too coarse for MixedAir edge plant; 60 s matches EP zone timesteps.
CONTROL_DT_S = float(os.environ.get("LESSON15_CDL_DT_S", "60"))
BAND_K = 0.5


@dataclass
class EdgeMemory:
    heating: bool = False
    cooling: bool = False


def step(
    memory: EdgeMemory,
    *,
    heat_sp_k: float,
    cool_sp_k: float,
    zone_k: float,
    band_k: float = BAND_K,
) -> tuple[bool, bool]:
    """One CDL step: two independent Reals.Hysteresis (uLow=-band, uHigh=+band)."""
    u_heat = heat_sp_k - zone_k
    u_cool = zone_k - cool_sp_k
    memory.heating = True if u_heat > band_k else False if u_heat < -band_k else memory.heating
    memory.cooling = True if u_cool > band_k else False if u_cool < -band_k else memory.cooling
    if memory.heating and memory.cooling:
        raise RuntimeError("CDL heating and cooling both true")
    return memory.heating, memory.cooling