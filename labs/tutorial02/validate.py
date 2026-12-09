"""Check the Modelica cooling and heating runs against the closed-form answer.

The house numbers (UA, C, heater) come from house_rc.json, written by house_rc.py.
"""
import csv
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RC = json.loads((ROOT / "house_rc.json").read_text(encoding="utf-8"))
C = RC["C_J_per_K"]
UA = RC["UA_W_per_K"]
Q_HEATER = RC["heater_W"]
T_OUT = 273.15
T_INITIAL = RC["heating_setpoint_C"] + 273.15
STOP = 259200


def kelvin_to_fahrenheit(value):
    return (value - 273.15) * 1.8 + 32


def analytical_temperature(t, q_heater):

    equilibrium = T_OUT + q_heater / UA

    temperature = (
        equilibrium
        + (T_INITIAL - equilibrium)
        * math.exp(-UA * t / C)
    )

    return kelvin_to_fahrenheit(temperature)


def validate(filename, q_heater):

    with open(ROOT / filename, newline="") as f:
        rows = list(csv.DictReader(f))

    assert rows, "No simulation data"

    errors = []

    for row in rows:

        t = float(row["time"])
        actual = float(row["TRoomF"])
        expected = analytical_temperature(t, q_heater)

        errors.append(abs(actual - expected))

    max_error = max(errors)
    final_f = float(rows[-1]["TRoomF"])

    print(f"\nModel: {filename}")
    print(f"Samples: {len(rows)}")
    print(f"Temperature after 72 h: {final_f:.3f} F ({(final_f - 32) / 1.8:.3f} C)")
    print(f"Maximum error: {max_error:.8f} F")

    assert float(rows[-1]["time"]) == STOP
    assert max_error < 0.01

    print("PASS")


validate("RoomCooling_res.csv", 0)
validate("RoomHeating_res.csv", Q_HEATER)
