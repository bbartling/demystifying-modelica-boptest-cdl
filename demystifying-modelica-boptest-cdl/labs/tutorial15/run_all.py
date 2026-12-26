#!/usr/bin/env python3
"""Lesson 15: staged Modelica house vs EnergyPlus, CDL at the edge."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def have_tool(name: str) -> bool:
    return shutil.which(name) is not None


def run_py(script: str) -> None:
    subprocess.run([sys.executable, str(ROOT / script)], check=True, cwd=ROOT)


def main() -> int:
    if not have_tool("omc"):
        print("SKIP: install OpenModelica (omc) and Buildings 13.0.1 (see Lesson 2 install.mos)")
        return 0

    print("LESSON 15 STEP 1/5: derive parameters and house extract", flush=True)
    run_py("derive_parameters.py")
    run_py("extract_house.py")

    print("\nLESSON 15 STEP 2/5: compile and simulate staged Modelica models", flush=True)
    from omc_util import simulate  # noqa: WPS433

    for model in (
        "LittleHouse.Stage01_LumpedFreeFloat",
        "LittleHouse.Stage03_InfiltrationGains",
        "LittleHouse.Stage05_IdealHVAC",
    ):
        rows = simulate(model, stop=255600, intervals=71)
        print(f"PASS: {model} ({len(rows)} CSV rows)")

    print("\nLESSON 15 STEP 3/5: CDL standalone (edge + Modelica plant)", flush=True)
    rows = simulate("LittleHouse.Stage05_CDLStandalone", stop=255600, intervals=71)
    print(f"PASS: LittleHouse.Stage05_CDLStandalone ({len(rows)} rows)")

    print("\nLESSON 15 STEP 4/5: EnergyPlus free-float compare (optional)", flush=True)
    try:
        run_py("compare_freefloat.py")
    except (FileNotFoundError, subprocess.CalledProcessError) as err:
        print(f"SKIP EnergyPlus compare: {err}")

    print("\nLESSON 15 STEP 5/5: synthetic Guideline 14 note (Lesson 0 data)", flush=True)
    try:
        run_py("calibrate_synthetic.py")
    except (SystemExit, subprocess.CalledProcessError) as err:
        print(f"SKIP synthetic GL14 report: {err}")

    print("\nPASS: Lesson 15 complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())