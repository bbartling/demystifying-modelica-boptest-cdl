"""A controller for the twin server in plain Python: the Lesson 2 CDL thermostat runs here, the house runs there.

  python labs/tutorial14/examples/cdl_controller.py --url http://127.0.0.1:5010 --minutes 1440

This is the loop of ../controller/controller_service.py (--backend cdl), kept here under its old name and flags.
Any language that can send JSON can do the same. The server never sees which one it is.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "controller"))
import controller_service  # noqa: E402

BAND_K = controller_service.BAND_K
MARGIN_K = controller_service.MARGIN_K


def hysteresis(error_k: float, before: bool) -> bool:
    return True if error_k > BAND_K else False if error_k < -BAND_K else before


def commands(heat_c: float, cool_c: float, heating: bool, cooling: bool) -> dict:
    out = controller_service.commands({"heating": heating, "cooling": cooling}, heat_c, cool_c)
    return {k: out[k] for k in ("heating_setpoint_c", "cooling_setpoint_c", "unit_enable")}


def main(argv: list[str] | None = None) -> int:
    return controller_service.main(["--run", "--backend", "cdl", *(sys.argv[1:] if argv is None else argv)])


if __name__ == "__main__":
    raise SystemExit(main())
