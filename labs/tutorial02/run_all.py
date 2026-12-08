"""Run the whole Day 2 lab from any working directory."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

for step, filename in enumerate((
    "generate_energyplus.py", "calibrate.py",
    "run_modelica.py", "compare_models.py",
), 1):
    print(f"\nDAY 2 STEP {step}/4: {filename}", flush=True)
    subprocess.run([sys.executable, str(ROOT/"scripts"/filename)],
                   cwd=ROOT, check=True)
print("\nPASS: Day 2 complete. Review labs/tutorial02/results/.")
