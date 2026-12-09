"""Locate the EnergyPlus installation on Windows, macOS, or Linux.

Order:
1. The ENERGYPLUS_DIR environment variable, if set.
2. `energyplus` on PATH.
3. Common default install folders (for example C:\\EnergyPlusV26-1-0 on Windows).
"""

import glob
import os
import shutil
from pathlib import Path


def find_energyplus_dir() -> Path:
    env = os.environ.get("ENERGYPLUS_DIR")
    if env:
        return Path(env)

    exe = shutil.which("energyplus")
    if exe:
        return Path(exe).resolve().parent

    patterns = [
        r"C:\EnergyPlusV*",
        "/Applications/EnergyPlus-*",
        "/usr/local/EnergyPlus-*",
    ]
    for pattern in patterns:
        matches = sorted(glob.glob(pattern), reverse=True)
        if matches:
            return Path(matches[0])

    raise FileNotFoundError(
        "EnergyPlus not found. Install it from https://energyplus.net "
        "or set the ENERGYPLUS_DIR environment variable to its install folder."
    )


def energyplus_exe(eplus_dir: Path) -> Path:
    for name in ("energyplus.exe", "energyplus"):
        candidate = eplus_dir / name
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"No EnergyPlus executable in {eplus_dir}")
