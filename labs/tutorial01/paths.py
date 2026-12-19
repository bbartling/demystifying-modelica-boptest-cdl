r"""Find the OpenStudio CLI and the weather file.

OpenStudio CLI, in this order:
1. The OPENSTUDIO_DIR environment variable (the install folder, with bin/ inside).
2. openstudio on PATH.
3. The newest C:\openstudio-* folder (the Windows installer default).

Weather file: the same rule as Lesson 00, so both lessons use the same EPW.
"""
import glob
import os
import shutil
import sys
from pathlib import Path

LESSON00 = Path(__file__).resolve().parent.parent / "tutorial00"
sys.path.insert(0, str(LESSON00))
from run_energyplus import find_weather  # noqa: E402  (Lesson 00 helper)
from energyplus_paths import find_energyplus_dir  # noqa: E402


def find_openstudio():
    env = os.environ.get("OPENSTUDIO_DIR")
    if env:
        for name in ("openstudio.exe", "openstudio"):
            exe = Path(env) / "bin" / name
            if exe.exists():
                return exe
    exe = shutil.which("openstudio")
    if exe:
        return Path(exe)
    for folder in sorted(glob.glob(r"C:\openstudio-*"), reverse=True):
        exe = Path(folder) / "bin" / "openstudio.exe"
        if exe.exists():
            return exe
    raise FileNotFoundError(
        "OpenStudio CLI not found. Install the OpenStudio SDK or set OPENSTUDIO_DIR."
    )


def epw_path():
    return find_weather(find_energyplus_dir())


def bundled_energyplus_exe():
    """EnergyPlus bundled with OpenStudio (matches translated IDF version)."""
    cli = find_openstudio()
    root = cli.parent.parent
    for name in ("energyplus.exe", "energyplus"):
        exe = root / "EnergyPlus" / name
        if exe.is_file():
            return exe
    raise FileNotFoundError(f"No EnergyPlus executable under {root / 'EnergyPlus'}")


def run_energyplus_on_idf(idf: Path, epw: Path, run_dir: Path) -> None:
    """Run EnergyPlus on a patched IDF (not the IdealLoads OSM workflow)."""
    import shutil
    import subprocess

    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    exe = bundled_energyplus_exe()
    subprocess.run([str(exe), "-d", str(run_dir), "-w", str(epw), str(idf)], check=True)


if __name__ == "__main__":
    print("OpenStudio CLI:", find_openstudio())
    print("Weather file:", epw_path())
