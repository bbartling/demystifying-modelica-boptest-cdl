"""Lesson 2B. Exercise the actual thermostat FMU without a building simulator."""
from __future__ import annotations

import argparse
import math
from contextlib import closing

import sys
from pathlib import Path

_LABS = Path(__file__).resolve().parent.parent
_T02 = _LABS / "tutorial02"
sys.path.insert(0, str(_LABS / "tutorial03"))
sys.path.insert(0, str(_T02))
from cdl_mo import hysteresis_params  # noqa: E402
from run_cosim import FMU_PATH, make_controller  # noqa: E402

U_LOW, U_HIGH = hysteresis_params(_T02 / "models" / "HeatingThermostat.mo")

def bench_cases(half_width):
    """Cross both thresholds even when the learner widens the band."""
    room = 22
    low, high = room - 2 * half_width, room + 2 * half_width
    cold_limit, warm_limit = min(20, low - 1), max(24, high + 1)
    # Heating setpoint, cooling setpoint, room (C), expected heat and cool calls
    return (
        (low, warm_limit, room, False, False),
        (high, warm_limit, room, True, False),
        (room, warm_limit, room, True, False),
        (low, warm_limit, room, False, False),
        (cold_limit, low, room, False, True),
        (cold_limit, room, room, False, True),
        (low, warm_limit, room, False, False),
    )


def show_interface(description):
    """Print ports and selected parameters from the compiled modelDescription.xml."""
    print(f"FMI {description.fmiVersion} co-simulation: {description.coSimulation.modelIdentifier}")
    for v in description.modelVariables:
        if v.causality in ("input", "output"):
            print(f"  {v.causality:6} {v.name:10} {v.type} {v.unit or ''}".rstrip())
        elif v.causality == "parameter" and v.name.endswith((".uHigh", ".uLow", ".pre_y_start")):
            print(f"  {v.variability} parameter {v.name} = {v.start}")


def exercise(controller, points=None):
    """Keep one instance alive so the previous call survives each step."""
    demo = points is None
    if demo:
        cases = bench_cases(U_HIGH)
        points = [row[:3] for row in cases]
    responses = []
    print("\nStep   Heat SP   Cool SP   Room (C)   Heating   Cooling")
    for step, (heat, cool, room) in enumerate(points, start=1):
        heating, cooling = controller.advance(heat, cool, room)
        responses.append((heating, cooling))
        print(f"{step:4}   {heat:7g}   {cool:7g}   {room:8g}   "
              f"{'ON' if heating else 'OFF':7}   {'ON' if cooling else 'OFF'}")
        if heating and cooling:
            raise RuntimeError(f"Step {step}: simultaneous heat and cool calls")
        if demo:
            want = cases[step - 1][3:]
            if (heating, cooling) != want:
                raise RuntimeError(f"Step {step}: expected heat/cool {want}")
    if demo:
        print("PASS: all seven FMU responses matched the predictions, including both memory checks.")
    return responses


def two_rooms(first, second):
    """Interleave two controller instances with different sensor histories."""
    print("Two independent controllers, heating at 21 C and cooling at 24 C.")
    low, high = 21 - 2 * U_HIGH, 21 + 2 * U_HIGH
    for room_a, room_b, expected in (
        (low, high, (True, False)),
        (21, 21, (True, False)),
        (high, low, (False, True)),
        (21, 21, (False, True)),
    ):
        a = first.advance(21, 24, room_a)
        b = second.advance(21, 24, room_b)
        print(f"A: {room_a} C, heating={a[0]}    B: {room_b} C, heating={b[0]}")
        if (a[0], b[0]) != expected or a[1] or b[1]:
            raise RuntimeError(f"Expected independent heat calls {expected} and no cooling")
    print("PASS: each FMU kept its own previous call at the same room temperature.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--point", action="append", nargs=3, type=float, metavar=("HEAT", "COOL", "ROOM"),
                      help="One sample in degrees C. Repeat for more steps on the same thermostat.")
    mode.add_argument("--two-rooms", action="store_true", help="Test two independent copies with scripted sensors.")
    args = parser.parse_args(argv)
    for heat, cool, room in args.point or []:
        if not all(math.isfinite(t) and t > -273.15 for t in (heat, cool, room)):
            parser.error("Enter finite temperatures in Celsius above absolute zero.")
        if cool - heat < 1:
            parser.error("Keep cooling at least 1 K above heating for this thermostat.")

    controller, _ = make_controller(FMU_PATH, dt=600, mode="fmu")
    with closing(controller):
        show_interface(controller.description)
        if args.two_rooms:
            if controller.description.coSimulation.canBeInstantiatedOnlyOncePerProcess:
                raise SystemExit("This FMU permits only one instance per process.")
            second, _ = make_controller(FMU_PATH, dt=600, mode="fmu")
            with closing(second):
                two_rooms(controller, second)
        else:
            exercise(controller, args.point)


if __name__ == "__main__":
    main()
