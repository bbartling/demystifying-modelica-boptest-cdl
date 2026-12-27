"""External modulating CDL for the IoT edge (Lesson 15).

Proportional–integral output drives heat-pump availability / ideal plant
fractions on both EnergyPlus and Modelica edge FMUs. Band semantics match
Lesson 2 CDL (±0.5 K around the active setpoint edge).
"""
from __future__ import annotations

import os
from dataclasses import dataclass

BAND_K = 0.5
CONTROL_DT_S = float(os.environ.get("LESSON15_CDL_DT_S", "600"))
FULL_LOAD_SPAN_K = 3.0
KP = 0.45
KI = 1.0 / 14400.0  # slow integral (~4 h time scale)
FRAC_EPS = 0.05
COOL_ARM_K = 1.0  # require zone this far above cooling setpoint before cooling


@dataclass
class EdgeMemory:
    heat_i: float = 0.0
    cool_i: float = 0.0


def step(
    memory: EdgeMemory,
    *,
    heat_sp_k: float,
    cool_sp_k: float,
    zone_k: float,
    dt_s: float = CONTROL_DT_S,
) -> tuple[float, float]:
    """Return (heat_frac, cool_frac) in [0, 1], mutually exclusive."""
    heat_frac = 0.0
    cool_frac = 0.0
    if zone_k < heat_sp_k + BAND_K:
        err = heat_sp_k + BAND_K - zone_k
        p = min(1.0, max(0.0, err / FULL_LOAD_SPAN_K))
        memory.heat_i = min(1.0, max(0.0, memory.heat_i + KI * err * dt_s))
        memory.cool_i = 0.0
        heat_frac = min(1.0, p + memory.heat_i)
    elif zone_k > cool_sp_k + max(BAND_K, COOL_ARM_K):
        err = zone_k - cool_sp_k
        p = min(1.0, max(0.0, err / FULL_LOAD_SPAN_K))
        memory.cool_i = min(1.0, max(0.0, memory.cool_i + KI * err * dt_s))
        memory.heat_i = 0.0
        cool_frac = min(1.0, p + memory.cool_i)
    else:
        memory.heat_i *= 0.25
        memory.cool_i *= 0.25
    if heat_frac > 0.0 and cool_frac > 0.0:
        raise RuntimeError("CDL modulating heat and cool fractions both positive")
    return heat_frac, cool_frac


def fractions_to_calls(heat_frac: float, cool_frac: float) -> tuple[bool, bool]:
    return heat_frac > FRAC_EPS, cool_frac > FRAC_EPS