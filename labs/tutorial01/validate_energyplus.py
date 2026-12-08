import sys
import subprocess
from pathlib import Path

from energyplus_paths import energyplus_exe, find_energyplus_dir


EPLUS = find_energyplus_dir()

print("=" * 60)
print("ENERGYPLUS ENVIRONMENT VALIDATION")
print("=" * 60)

print(f"Python version: {sys.version}")
print(f"Installation: {EPLUS}")

resources = [
    "energyplus.exe",
    "Energy+.idd",
    "Energy+.schema.epJSON",
    "pyenergyplus",
    "ExampleFiles",
    "WeatherData",
]

for resource in resources:

    path = EPLUS / resource

    status = "FOUND" if path.exists() else "NOT FOUND"

    print(f"{resource:30} {status}")


result = subprocess.run(
    [str(energyplus_exe(EPLUS)), "--version"],
    capture_output=True,
    text=True,
    check=True,
)

print(result.stdout)

sys.path.insert(0, str(EPLUS))

from pyenergyplus.api import EnergyPlusAPI

api = EnergyPlusAPI()

state = api.state_manager.new_state()

print("PASS: EnergyPlus Python API loaded")
print("PASS: EnergyPlus simulation state created")

api.state_manager.delete_state(state)

print("PASS: EnergyPlus environment validated")