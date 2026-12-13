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
SEQUENCE_JSON = LABS / "tutorial02" / "results" / "sequence.json"
G36_JSON = LABS / "tutorial00" / "results" / "g36_controls.json"


def _lab_value(name: str) -> float | None:
    if SEQUENCE_JSON.is_file():
        data = json.loads(SEQUENCE_JSON.read_text(encoding="utf-8"))
        for item in data.get("inputs", []):
            if item.get("name") == name and "lab_value_C" in item:
                return float(item["lab_value_C"])
    return None


def documented_setpoints() -> tuple[float, float]:
    """labs/house.json only — stable defaults for tracked Lesson 4 artifacts."""
    house = json.loads(HOUSE_JSON.read_text(encoding="utf-8"))
    return float(house["heating_setpoint_c"]), float(house["cooling_setpoint_c"])


def live_setpoints() -> tuple[float, float]:
    """Prefer Lesson 2 sequence.json, then G36 results, then house.json."""
    heat = _lab_value("TSetHeat")
    cool = _lab_value("TSetCool")
    if heat is not None and cool is not None:
        return heat, cool
    legacy = _lab_value("TSet")
    if G36_JSON.is_file():
        g36 = json.loads(G36_JSON.read_text(encoding="utf-8"))
        if "heating_setpoint_c" in g36 and "cooling_setpoint_c" in g36:
            return float(g36["heating_setpoint_c"]), float(g36["cooling_setpoint_c"])
    heat_h, cool_h = documented_setpoints()
    return float(legacy if legacy is not None else heat_h), cool_h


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


# Scripted offsets used in Lesson 2 ThermostatTest (degrees from each setpoint).
STAIRCASE_OFFSETS_C = (0.0, -1.0, 0.0, 1.0, 0.0, -0.5, -1.0, 0.5, 1.0)
STAIRCASE_EXPECTED = (False, True, True, False, False, False, True, True, False)
COOL_STAIRCASE_OFFSETS_C = (0.0, 1.0, 0.0, -1.0, 0.0, 0.5, 1.0, -0.5, -1.0)
COOL_STAIRCASE_EXPECTED = (False, True, True, False, False, False, True, True, False)


def staircase_cases(t_set_C: float | None = None):
    ctl = HeatingThermostat(t_set_heat_C=t_set_C)
    rows = []
    for offset, want in zip(STAIRCASE_OFFSETS_C, STAIRCASE_EXPECTED):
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


def cool_staircase_cases(t_set_cool_C: float | None = None):
    ctl = HeatingThermostat(t_set_cool_C=t_set_cool_C)
    rows = []
    for offset, want in zip(COOL_STAIRCASE_OFFSETS_C, COOL_STAIRCASE_EXPECTED):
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
    for row in staircase_cases():
        status = "ok" if row["heating"] == row["expected"] else "FAIL"
        print(
            f"{status}: heat TSet={row['t_set_C']:.1f} TRoom={row['t_room_C']:.1f} "
            f"heating={row['heating']} cooling={row['cooling']}"
        )
    for row in cool_staircase_cases():
        status = "ok" if row["cooling"] == row["expected"] else "FAIL"
        print(
            f"{status}: cool TSet={row['t_set_cool_C']:.1f} TRoom={row['t_room_C']:.1f} "
            f"heating={row['heating']} cooling={row['cooling']}"
        )
