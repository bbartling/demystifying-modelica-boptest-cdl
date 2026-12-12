"""Run all of Lesson 2 from any working directory.

Steps: derive the house UA and C, simulate cooling and heating in OpenModelica,
check them against the closed-form answer, then run the free-floating house in
EnergyPlus for a Chicago week and compare it with the Modelica 1R1C house.
Set OMC_EXE or put omc on PATH; set ENERGYPLUS_DIR or OPENSTUDIO_DIR if those
are not found.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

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


run("house_rc.py (UA and C from the house envelope)", sys.executable, "house_rc.py",
    results=("house_rc.json", "HouseData.mo"))
simulate("simulate.mos", "RoomCooling_res.csv")
simulate("simulate_heating.mos", "RoomHeating_res.csv")
run("validate.py (analytical check)", sys.executable, "validate.py")
run("validate_energyplus.py", sys.executable, "validate_energyplus.py")
run("generate_energyplus.py (free-floating house, Jan 1-7)", sys.executable, "generate_energyplus.py",
    results=("WeatherData.mo",))
simulate("simulate_weather.mos", "RoomWeather_res.csv")
run("compare_models.py", sys.executable, "compare_models.py")

print("\nPASS: Lesson 2 complete. Plots: labs/tutorial02/images/temperature_comparison.png, "
      "model_error.png")
