"""Run Lesson 00 from any working directory.

Steps: synthetic bills from a hidden EnergyPlus model, a two-parameter
grid search scored with ASHRAE Guideline 14 monthly NMBE and CV(RMSE), then
a SciPy minimize calibration compared with the grid search. The winner is
written to results/best_model.json for Lesson 01 and later lessons.
Set ENERGYPLUS_DIR if EnergyPlus is not found on PATH.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
env = dict(os.environ, MPLBACKEND=os.environ.get("MPLBACKEND", "Agg"))

steps = ("make_bills.py", "calibrate.py", "calibrate_scipy.py")
started = time.perf_counter()
for step, filename in enumerate(steps, 1):
    print(f"\nLESSON 0 STEP {step}/{len(steps)}: {filename}", flush=True)
    t0 = time.perf_counter()
    subprocess.run([sys.executable, str(ROOT / filename)], cwd=ROOT, check=True, env=env)
    elapsed = time.perf_counter() - t0
    if filename == "calibrate.py":
        # Lets calibrate_scipy.py report the grid search runtime in its comparison.
        (RESULTS / "grid_runtime_s.txt").write_text(f"{elapsed:.2f}\n")
    print(f"STEP {step}/{len(steps)} done in {elapsed:.1f} s", flush=True)

best_file = RESULTS / "best_model.json"
if not best_file.exists():
    raise SystemExit("FAIL: calibrate_scipy.py did not write results/best_model.json")
best = json.loads(best_file.read_text(encoding="utf-8"))
if not best.get("gl14_pass"):
    raise SystemExit("FAIL: the winning model in best_model.json does not meet Guideline 14 monthly limits")
print(f"\nWinning model for Lesson 01 and later: {best['method']} ({best['n_runs']} runs), "
      f"{best['infiltration_ach']:.3f} ACH, {best['lighting_w_per_m2']:.2f} W/m2")
print(f"PASS: Lesson 0 complete in {time.perf_counter() - started:.1f} s. "
      "Scorecard: labs/tutorial00/results/scorecard.csv, "
      "comparison: labs/tutorial00/results/grid_vs_scipy.csv, "
      "hand-off: labs/tutorial00/results/best_model.json")
