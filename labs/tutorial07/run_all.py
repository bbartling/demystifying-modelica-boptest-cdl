"""Lesson 7: test whether two FMU instances retain independent thermostat state."""
import subprocess
import sys
from pathlib import Path


def main():
    bench = Path(__file__).resolve().parents[1] / "tutorial02" / "try_fmu.py"
    subprocess.run([sys.executable, str(bench), "--two-rooms"], check=True)
    print("PASS: Lesson 7 complete. Two independent FMU instances with scripted sensors.")
    print("No multi-zone EnergyPlus model or runtime benchmark was run.")


if __name__ == "__main__":
    main()
