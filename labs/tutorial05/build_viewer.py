"""Build the Unity viewer scene in batch mode and render screenshots.

Usage:  python build_viewer.py [screenshot folder]   (default results/screenshots)
Runs Tools > EnergyPlus > Build Viewer Scene (EPViewer.EditorTools.ViewerSceneBuilder)
headless, then checks the Unity log for compile errors and the screenshot lines.
Close the project in the Unity Editor first: Unity allows one editor per project.
"""
import subprocess
import sys
import time
from pathlib import Path

from lesson05_paths import ROOT, UNITY_PROJECT, find_unity

shots = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "results" / "screenshots"
shots.mkdir(parents=True, exist_ok=True)
log = ROOT / "results" / "unity_build.log"
log.parent.mkdir(exist_ok=True)
unity = find_unity()
print("Unity:", unity, flush=True)
t0 = time.time()
result = subprocess.run([str(unity), "-batchmode", "-projectPath", str(UNITY_PROJECT),
                         "-executeMethod", "EPViewer.EditorTools.ViewerSceneBuilder.BuildAndScreenshot",
                         "-shotsDir", str(shots), "-quit", "-logFile", str(log)], check=False)
text = log.read_text(errors="replace")
errors = [line for line in text.splitlines() if "error CS" in line]
for line in text.splitlines():
    if "[EPViewer]" in line and "Debug" not in line:
        print(" ", line.strip())
if errors:
    print("\n".join(errors[:20]))
    raise SystemExit(f"FAIL: {len(errors)} C# compile errors, see {log}")
if result.returncode != 0:
    raise SystemExit(f"FAIL: Unity exited with code {result.returncode}, see {log}")
pngs = sorted(shots.glob("*.png"))
fresh = [p for p in pngs if p.stat().st_mtime >= t0 - 1]
if "screenshots written" not in text or len(fresh) < 5:
    raise SystemExit(f"FAIL: Unity did not write the screenshots, see {log}")
print(f"PASS: Unity scene built with 0 compile errors and {len(fresh)} fresh screenshots in {shots} ({time.time() - t0:.0f} s)")
