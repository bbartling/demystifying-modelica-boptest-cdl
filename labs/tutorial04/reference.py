"""Shared heating-thermostat logic matching Lesson 2 CDL / sequence.py.

error = TSet - TRoom (C). Turn ON when error > band, OFF when error < -band.
"""
from __future__ import annotations

from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
HOUSE_JSON = LABS / "house.json"
SEQUENCE_JSON = LABS / "tutorial02" / "results" / "sequence.json"


def default_setpoint_C() -> float:
    if SEQUENCE_JSON.is_file():
        data = json.loads(SEQUENCE_JSON.read_text(encoding="utf-8"))
        for item in data.get("inputs", []):
            if item.get("name") == "TSet" and "lab_value_C" in item:
                return float(item["lab_value_C"])
    house = json.loads(HOUSE_JSON.read_text(encoding="utf-8"))
    return float(house["heating_setpoint_c"])


class HeatingThermostat:
    def __init__(self, t_set_C: float | None = None, band_K: float = 0.5):
        self.t_set_C = default_setpoint_C() if t_set_C is None else float(t_set_C)
        self.band_K = float(band_K)
        self.heating = False

    def step(self, t_room_C: float) -> bool:
        error_K = self.t_set_C - float(t_room_C)
        if (not self.heating) and error_K > self.band_K:
            self.heating = True
        elif self.heating and error_K < -self.band_K:
            self.heating = False
        return self.heating


# Scripted offsets used in Lesson 2 ThermostatTest (degrees from setpoint).
STAIRCASE_OFFSETS_C = (0.0, -1.0, 0.0, 1.0, 0.0, -0.5, -1.0, 0.5, 1.0)
STAIRCASE_EXPECTED = (False, True, True, False, False, False, True, True, False)


def staircase_cases(t_set_C: float | None = None):
    ctl = HeatingThermostat(t_set_C=t_set_C)
    rows = []
    for offset, want in zip(STAIRCASE_OFFSETS_C, STAIRCASE_EXPECTED):
        t_room = ctl.t_set_C + offset
        got = ctl.step(t_room)
        rows.append({"t_set_C": ctl.t_set_C, "t_room_C": t_room, "heating": got, "expected": want})
    return rows


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    for row in staircase_cases():
        status = "ok" if row["heating"] == row["expected"] else "FAIL"
        print(
            f"{status}: TSet={row['t_set_C']:.1f} TRoom={row['t_room_C']:.1f} "
            f"heating={row['heating']}"
        )
