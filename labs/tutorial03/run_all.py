"""Lesson 3: CDL FMU drives the Lesson 1 EnergyPlus house (co-simulation).

Requires Lesson 2 (FMU on disk), FMPy, and EnergyPlus (OpenStudio bundle or ENERGYPLUS_DIR).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LESSON02 = ROOT.parent / "tutorial02"
FMU = LESSON02 / "build" / "HeatingThermostat.fmu"

if not FMU.is_file():
    print("Lesson 2 FMU missing; running tutorial02/export_fmu.py first", flush=True)
    subprocess.run([sys.executable, str(LESSON02 / "export_fmu.py")], cwd=LESSON02, check=True)

print("LESSON 3: EnergyPlus plant + CDL FMU controller (winter + summer windows)", flush=True)
subprocess.run(
    [sys.executable, str(ROOT / "run_cosim.py"), "--controller", "fmu"],
    cwd=ROOT,
    check=True,
)
print(
    "\nPASS: Lesson 3 complete. Plots: labs/tutorial03/results/cosim_january.png, "
    "cosim_heating.png (use run_cosim.py --update-images to refresh tracked images/)"
)