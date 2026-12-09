import csv
import math
from pathlib import Path


C = 1_000_000
UA = 200
T_OUT = 273.15
T_INITIAL = 294.15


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

    with open(filename, newline="") as f:
        rows = list(csv.DictReader(f))

    assert rows, "No simulation data"

    errors = []

    for row in rows:

        t = float(row["time"])
        actual = float(row["TRoomF"])
        expected = analytical_temperature(t, q_heater)

        errors.append(abs(actual - expected))

    max_error = max(errors)

    print(f"\nModel: {filename}")
    print(f"Samples: {len(rows)}")
    print(f"Final temperature: {rows[-1]['TRoomF']}")
    print(f"Maximum error: {max_error:.8f} F")

    assert float(rows[-1]["time"]) == 14400
    assert max_error < 0.01

    print("PASS")


validate("RoomCooling_res.csv", 0)

if Path("RoomHeating_res.csv").exists():
    validate("RoomHeating_res.csv", 6000)