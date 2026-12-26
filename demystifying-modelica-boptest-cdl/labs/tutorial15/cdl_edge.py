"""External CDL thermostat at the IoT edge (Lesson 2 band, no FMU).

Mirrors energyplus-twin/controller/thermostat_core.js and Lesson 3 cosim commands.
"""
from __future__ import annotations

from dataclasses import dataclass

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
    u_heat = heat_sp_k - zone_k
    u_cool = zone_k - cool_sp_k
    memory.heating = True if u_heat > band_k else False if u_heat < -band_k else memory.heating
    memory.cooling = True if u_cool > band_k else False if u_cool < -band_k else memory.cooling
    return memory.heating, memory.cooling