"""Run Lesson 00 from any working directory.

Step 1 (Guideline 14): synthetic bills, grid search + SciPy on ACH/lights,
winner in results/best_model.json for Lesson 01.

Step 2 (Guideline 36–style): on that calibrated envelope, grid + SciPy on zone
heating/cooling setpoints vs energy + comfort-hour penalty
(results/g36_controls.json).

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

# Steps 1-3 = G14 model calibration. Step 4 = G36 control tuning.
steps = (
    "make_bills.py",
    "calibrate.py",
    "calibrate_scipy.py",
    "calibrate_g36.py",
)
# A failed fresh run must not leave last run's winner available to later lessons.
for name in ("best_model.json", "g36_controls.json"):
    (RESULTS / name).unlink(missing_ok=True)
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

g36_file = RESULTS / "g36_controls.json"
if not g36_file.exists():
    raise SystemExit("FAIL: calibrate_g36.py did not write results/g36_controls.json")
g36 = json.loads(g36_file.read_text(encoding="utf-8"))

print(
    f"\nWinning G14 model for Lesson 01: {best['method']} ({best['n_runs']} runs), "
    f"{best['infiltration_ach']:.3f} ACH, {best['lighting_w_per_m2']:.2f} W/m2"
)
print(
    f"G36-style controls on that model: heat={g36['heating_setpoint_c']:g} C, "
    f"cool={g36['cooling_setpoint_c']:g} C ({g36['method']})"
)
print(
    f"PASS: Lesson 0 complete in {time.perf_counter() - started:.1f} s. "
    "G14 hand-off: labs/tutorial00/results/best_model.json, "
    "G36 controls: labs/tutorial00/results/g36_controls.json"
)
