r"""Find the tools Lesson 05 uses.

- OpenStudio CLI and the Chicago weather file: the Lesson 01 helpers (same rules).
- EnergyPlus: the copy bundled with OpenStudio (OPENSTUDIO_DIR\EnergyPlus), because the
  Lesson 01 house IDF is written by OpenStudio 3.11.0 for EnergyPlus 25.2. Override with
  LESSON05_ENERGYPLUS_DIR if you want a different EnergyPlus install of the same version.
- Unity: UNITY_EXE, or the newest Unity Hub editor under C:\Program Files\Unity\Hub\Editor.
"""
import glob
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LESSON01 = ROOT.parent / "tutorial01"
sys.path.insert(0, str(LESSON01))
from paths import epw_path, find_openstudio  # noqa: E402  (Lesson 01 helper)

HOUSE_IDF = LESSON01 / "openstudio" / "house" / "house.idf"
UNITY_PROJECT = ROOT / "UnityViewer"
STREAMING = UNITY_PROJECT / "Assets" / "StreamingAssets"


def bundled_energyplus_dir():
    env = os.environ.get("LESSON05_ENERGYPLUS_DIR")
    if env:
        return Path(env)
    eplus = find_openstudio().resolve().parent.parent / "EnergyPlus"
    if (eplus / "pyenergyplus").is_dir():
        return eplus
    raise FileNotFoundError(f"No EnergyPlus with pyenergyplus next to the OpenStudio CLI ({eplus}). "
                            "Set LESSON05_ENERGYPLUS_DIR.")


def energyplus_exe():
    d = bundled_energyplus_dir()
    for name in ("energyplus.exe", "energyplus"):
        if (d / name).exists():
            return d / name
    raise FileNotFoundError(f"No energyplus executable in {d}")


def find_unity():
    env = os.environ.get("UNITY_EXE")
    if env:
        return Path(env)
    for exe in sorted(glob.glob(r"C:\Program Files\Unity\Hub\Editor\*\Editor\Unity.exe"), reverse=True):
        return Path(exe)
    raise FileNotFoundError("Unity editor not found. Install Unity 6 with Unity Hub or set UNITY_EXE.")


if __name__ == "__main__":
    print("OpenStudio CLI:", find_openstudio())
    print("EnergyPlus:", energyplus_exe())
    print("Weather file:", epw_path())
