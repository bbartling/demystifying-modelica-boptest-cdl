"""Shared heat+cool thermostat logic matching Lesson 2 CDL / sequence.py.

Heating: error = TSetHeat - TRoom. ON when error > band, OFF when error < -band.
Cooling: error = TRoom - TSetCool. ON when error > band, OFF when error < -band.
"""
from __future__ import annotations

from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
HOUSE_JSON = LABS / "house.json"
sys.path.insert(0, str(LABS / "tutorial02"))
from house_setpoint import load_setpoints  # noqa: E402


def documented_setpoints() -> tuple[float, float]:
    """labs/house.json only — stable defaults for tracked Lesson 4 artifacts."""
    house = json.loads(HOUSE_JSON.read_text(encoding="utf-8"))
    return float(house["heating_setpoint_c"]), float(house["cooling_setpoint_c"])


def live_setpoints() -> tuple[float, float]:
    """Resolve exactly as Lesson 2 does, without reading its last exported example."""
    values = load_setpoints()
    return float(values["heating_setpoint_c"]), float(values["cooling_setpoint_c"])


def default_setpoints() -> tuple[float, float]:
    """Alias of documented_setpoints for callers that must stay git-stable."""
    return documented_setpoints()


def default_setpoint_C() -> float:
    return documented_setpoints()[0]


class HeatingThermostat:
    def __init__(
        self,
        t_set_C: float | None = None,
        t_set_heat_C: float | None = None,
        t_set_cool_C: float | None = None,
        band_K: float = 0.5,
    ):
        heat_default, cool_default = default_setpoints()
        if t_set_heat_C is None and t_set_C is not None:
            t_set_heat_C = t_set_C
        self.t_set_heat_C = heat_default if t_set_heat_C is None else float(t_set_heat_C)
        self.t_set_cool_C = cool_default if t_set_cool_C is None else float(t_set_cool_C)
        self.t_set_C = self.t_set_heat_C
        self.band_K = float(band_K)
        self.heating = False
        self.cooling = False

    def step(self, t_room_C: float) -> tuple[bool, bool]:
        heat_error_K = self.t_set_heat_C - float(t_room_C)
        if (not self.heating) and heat_error_K > self.band_K:
            self.heating = True
        elif self.heating and heat_error_K < -self.band_K:
            self.heating = False

        cool_error_K = float(t_room_C) - self.t_set_cool_C
        if (not self.cooling) and cool_error_K > self.band_K:
            self.cooling = True
        elif self.cooling and cool_error_K < -self.band_K:
            self.cooling = False
        return self.heating, self.cooling


# Scripted offsets in Lesson 2 ThermostatTest.mo (degrees from each setpoint).
DEADBAND_BENCH_OFFSETS_C = (0.0, -1.0, 0.0, 1.0, 0.0, -0.5, -1.0, 0.5, 1.0)
DEADBAND_BENCH_EXPECTED = (False, True, True, False, False, False, True, True, False)
COOL_DEADBAND_BENCH_OFFSETS_C = (0.0, 1.0, 0.0, -1.0, 0.0, 0.5, 1.0, -0.5, -1.0)
COOL_DEADBAND_BENCH_EXPECTED = (False, True, True, False, False, False, True, True, False)

def deadband_bench_cases(t_set_C: float | None = None):
    ctl = HeatingThermostat(t_set_heat_C=t_set_C)
    rows = []
    for offset, want in zip(DEADBAND_BENCH_OFFSETS_C, DEADBAND_BENCH_EXPECTED):
        t_room = ctl.t_set_heat_C + offset
        heat, cool = ctl.step(t_room)
        rows.append(
            {
                "t_set_C": ctl.t_set_heat_C,
                "t_room_C": t_room,
                "heating": heat,
                "cooling": cool,
                "expected": want,
            }
        )
    return rows


def cool_deadband_bench_cases(t_set_cool_C: float | None = None):
    ctl = HeatingThermostat(t_set_cool_C=t_set_cool_C)
    rows = []
    for offset, want in zip(COOL_DEADBAND_BENCH_OFFSETS_C, COOL_DEADBAND_BENCH_EXPECTED):
        t_room = ctl.t_set_cool_C + offset
        heat, cool = ctl.step(t_room)
        rows.append(
            {
                "t_set_cool_C": ctl.t_set_cool_C,
                "t_room_C": t_room,
                "heating": heat,
                "cooling": cool,
                "expected": want,
            }
        )
    return rows


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    for row in deadband_bench_cases():
        status = "ok" if row["heating"] == row["expected"] else "FAIL"
        print(
            f"{status}: heat TSet={row['t_set_C']:.1f} TRoom={row['t_room_C']:.1f} "
            f"heating={row['heating']} cooling={row['cooling']}"
        )
    for row in cool_deadband_bench_cases():
        status = "ok" if row["cooling"] == row["expected"] else "FAIL"
        print(
            f"{status}: cool TSet={row['t_set_cool_C']:.1f} TRoom={row['t_room_C']:.1f} "
            f"heating={row['heating']} cooling={row['cooling']}"
        )