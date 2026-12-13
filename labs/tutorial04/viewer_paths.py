r"""Find the tools Lesson 4 uses.

- OpenStudio CLI and the Chicago weather file: the Lesson 01 helpers (same rules).
- EnergyPlus: the copy bundled with OpenStudio (OPENSTUDIO_DIR\EnergyPlus), because the
  Lesson 01 house IDF is written by OpenStudio 3.11.0 for EnergyPlus 25.2. Override with
  LESSON05_ENERGYPLUS_DIR if you want a different EnergyPlus install of the same version.
- Unity: UNITY_EXE, or the newest Unity Hub editor under C:\Program Files\Unity\Hub\Editor.
- Unity for WebGL: UNITY_EXE, else the project's pinned editor (ProjectVersion.txt), else any Hub
  editor, but only one that has the Web Build Support module (Data/PlaybackEngines/WebGLSupport).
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
WEBGL_DIR = ROOT / "webgl"
HUB_EDITORS = r"C:\Program Files\Unity\Hub\Editor\*\Editor\Unity.exe"


def bundled_energyplus_dir():
    env = os.environ.get("LESSON04_ENERGYPLUS_DIR") or os.environ.get("LESSON05_ENERGYPLUS_DIR")
    if env:
        return Path(env)
    eplus = find_openstudio().resolve().parent.parent / "EnergyPlus"
    if (eplus / "pyenergyplus").is_dir():
        return eplus
    raise FileNotFoundError(
        f"No EnergyPlus with pyenergyplus next to the OpenStudio CLI ({eplus}). "
        "Set LESSON04_ENERGYPLUS_DIR."
    )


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


def project_unity_version():
    """m_EditorVersion from UnityViewer/ProjectSettings/ProjectVersion.txt, e.g. 6000.4.6f1."""
    text = (UNITY_PROJECT / "ProjectSettings" / "ProjectVersion.txt").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("m_EditorVersion:"):
            return line.split(":", 1)[1].strip()
    return None


def unity_has_webgl(exe):
    """True when this editor has the Web Build Support module installed."""
    return (Path(exe).parent / "Data" / "PlaybackEngines" / "WebGLSupport").is_dir()


def find_unity_webgl():
    env = os.environ.get("UNITY_EXE")
    if env:
        if not unity_has_webgl(env):
            raise FileNotFoundError(f"UNITY_EXE={env} has no Web Build Support module (Data/PlaybackEngines/WebGLSupport)")
        return Path(env)
    pinned = project_unity_version()
    editors = sorted((Path(p) for p in glob.glob(HUB_EDITORS)), reverse=True)
    editors.sort(key=lambda exe: exe.parent.parent.name != pinned)  # pinned version first, then newest
    for exe in editors:
        if unity_has_webgl(exe):
            return exe
    found = ", ".join(e.parent.parent.name for e in editors) or "none"
    raise FileNotFoundError(f"No Unity editor with Web Build Support (editors found: {found}). In Unity Hub: "
                            f"Installs > {pinned} > Add modules > Web Build Support, or set UNITY_EXE.")


if __name__ == "__main__":
    print("OpenStudio CLI:", find_openstudio())
    print("EnergyPlus:", energyplus_exe())
    print("Weather file:", epw_path())
    try:
        print("Unity for WebGL:", find_unity_webgl())
    except FileNotFoundError as exc:
        print("Unity for WebGL: not found:", exc)
