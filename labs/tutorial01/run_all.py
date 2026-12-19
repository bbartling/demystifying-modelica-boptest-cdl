"""Run Lesson 01 from any working directory.

Steps: build the Lesson 00 box and the house (roof, window, door) with the
OpenStudio SDK, run both with the OpenStudio CLI, then compare them with
Lesson 00. Set OPENSTUDIO_DIR if the openstudio CLI is not found.
"""
import os
import subprocess
import sys
from pathlib import Path

from paths import epw_path, find_openstudio

ROOT = Path(__file__).resolve().parent
LESSON00 = ROOT.parent / "tutorial00"
cli, epw = find_openstudio(), epw_path()
print("OpenStudio CLI:", cli)
print("Weather file:", epw)
subprocess.run([str(cli), "openstudio_version"], check=True)
subprocess.run([str(cli), "energyplus_version"], check=True)

if not (LESSON00 / "results" / "utility_bills.csv").exists():
    print("\nLESSON 1 STEP 0: Lesson 00 results are missing, running tutorial00/make_bills.py", flush=True)
    subprocess.run([sys.executable, str(LESSON00 / "make_bills.py")], cwd=LESSON00, check=True)

for step, variant in enumerate(("box", "house"), 1):
    out = ROOT / "openstudio" / variant
    print(f"\nLESSON 1 STEP {step}/3: build and run the {variant} model", flush=True)
    subprocess.run([str(cli), "execute_python_script", "build_model.py", variant, str(epw), str(out)],
                   cwd=ROOT, check=True)
    subprocess.run([sys.executable, str(ROOT / "patch_heat_pump.py"), str(out / f"{variant}.idf")],
                   cwd=ROOT, check=True)
    subprocess.run([str(cli), "run", "-w", str(out / f"{variant}.osw")], cwd=ROOT, check=True)
    err = (out / "run" / "eplusout.err").read_text(errors="replace")
    if "Completed Successfully" not in err or "** Severe  **" in err:
        raise SystemExit(f"EnergyPlus reported a problem, see {out / 'run' / 'eplusout.err'}")

print("\nLESSON 1 STEP 3/3: compare with Lesson 00", flush=True)
env = dict(os.environ, MPLBACKEND=os.environ.get("MPLBACKEND", "Agg"))
subprocess.run([sys.executable, str(ROOT / "compare.py")], cwd=ROOT, check=True, env=env)

print("\nPASS: Lesson 1 complete. Summary: labs/tutorial01/results/summary.csv")
