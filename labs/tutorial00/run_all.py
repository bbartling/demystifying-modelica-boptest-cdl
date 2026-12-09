"""Run Lesson 00 from any working directory.

Steps: synthetic bills from a hidden EnergyPlus model, then a two-parameter
grid search scored with ASHRAE Guideline 14 monthly NMBE and CV(RMSE).
Set ENERGYPLUS_DIR if EnergyPlus is not found on PATH.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
env = dict(os.environ, MPLBACKEND=os.environ.get("MPLBACKEND", "Agg"))

for step, filename in enumerate(("make_bills.py", "calibrate.py"), 1):
    print(f"\nLESSON 0 STEP {step}/2: {filename}", flush=True)
    subprocess.run([sys.executable, str(ROOT / filename)], cwd=ROOT, check=True, env=env)

print("\nPASS: Lesson 0 complete. Scorecard: labs/tutorial00/results/scorecard.csv")
