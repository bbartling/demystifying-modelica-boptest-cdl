"""Run all of Lesson 2 from any working directory.

Steps: cooling and heating simulations in OpenModelica, analytical validation,
and (when EnergyPlus is installed) the Chicago-week EnergyPlus comparison.
Set OMC_EXE or put omc on PATH; set ENERGYPLUS_DIR if EnergyPlus is not found.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from energyplus_paths import find_energyplus_dir  # noqa: E402

omc = os.environ.get("OMC_EXE") or shutil.which("omc")
if not omc:
    raise SystemExit("Set OMC_EXE or add omc to PATH")
env = dict(os.environ, MPLBACKEND=os.environ.get("MPLBACKEND", "Agg"))


def run(label, *command, results=()):
    print(f"\nLESSON 2 STEP: {label}", flush=True)
    for name in results:
        (ROOT / name).unlink(missing_ok=True)
    subprocess.run(command, cwd=ROOT, check=True, env=env)
    for name in results:
        if not (ROOT / name).exists():
            raise SystemExit(f"{label} did not produce {name}")


def simulate(script, result):
    run(f"omc {script}", omc, script, results=(result,))


simulate("simulate.mos", "RoomCooling_res.csv")
simulate("simulate_heating.mos", "RoomHeating_res.csv")
run("validate.py (analytical check)", sys.executable, "validate.py")

try:
    find_energyplus_dir()
except FileNotFoundError:
    print("\nEnergyPlus not found: skipping the weather comparison. "
          "Install EnergyPlus or set ENERGYPLUS_DIR to run it.")
else:
    run("validate_energyplus.py", sys.executable, "validate_energyplus.py")
    run("generate_energyplus.py", sys.executable, "generate_energyplus.py")
    simulate("simulate_weather.mos", "RoomWeather_res.csv")
    run("compare_models.py", sys.executable, "compare_models.py")

print("\nPASS: Lesson 2 complete. Plots: labs/tutorial02/temperature_comparison.png, "
      "model_error.png")
