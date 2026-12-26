#!/usr/bin/env python3
"""Run course lessons (demystifying-modelica-boptest-cdl/). The EnergyPlus app is in energyplus-twin/."""
from __future__ import annotations

import sys
from pathlib import Path

_COURSE = Path(__file__).resolve().parent / "demystifying-modelica-boptest-cdl"
sys.path.insert(0, str(_COURSE))
from run_all import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())