"""Run Lesson 05 from any working directory.

Steps: make sure the Lesson 01 house exists, add the viewer outputs to a copy of its
IDF, run a full year with the EnergyPlus that ships with OpenStudio, export the
geometry and the hourly results for Unity, and self-test the live stream.
Add --unity to also build the Unity scene and render screenshots (needs Unity 6).
Add --webgl to also make the browser build in labs/tutorial05/webgl (needs Unity 6 with Web Build Support),
then serve it with:  python flask_app.py
"""
import json
import subprocess
import sys
import time
from pathlib import Path

from lesson05_paths import HOUSE_IDF, STREAMING, energyplus_exe, epw_path

ROOT = Path(__file__).resolve().parent
LESSON01 = ROOT.parent / "tutorial01"
PY = sys.executable


def step(n, total, text):
    print(f"\nLESSON 5 STEP {n}/{total}: {text}", flush=True)


total = 5 + ("--unity" in sys.argv) + ("--webgl" in sys.argv)
if not HOUSE_IDF.exists():
    print("Lesson 01 house is missing, running tutorial01/run_all.py first", flush=True)
    subprocess.run([PY, str(LESSON01 / "run_all.py")], cwd=LESSON01, check=True)

step(1, total, "copy the Lesson 01 house IDF and add hourly viewer outputs")
subprocess.run([PY, "make_viewer_idf.py"], cwd=ROOT, check=True)

step(2, total, "run the full year with EnergyPlus")
exe, epw = energyplus_exe(), epw_path()
print("EnergyPlus:", exe, "\nWeather file:", epw, flush=True)
t0 = time.time()
subprocess.run([str(exe), "-d", str(ROOT / "energyplus" / "output"), "-w", str(epw), str(ROOT / "energyplus" / "house_viewer.idf")],
               cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
err = (ROOT / "energyplus" / "output" / "eplusout.err").read_text(errors="replace")
if "Completed Successfully" not in err or "** Severe  **" in err:
    raise SystemExit("EnergyPlus reported a problem, see energyplus/output/eplusout.err")
print(f"EnergyPlus finished in {time.time() - t0:.1f} s; " + err.strip().splitlines()[-1].strip())

step(3, total, "export geometry and hourly results to UnityViewer/Assets/StreamingAssets")
subprocess.run([PY, "export_geometry.py"], cwd=ROOT, check=True)
subprocess.run([PY, "export_results.py"], cwd=ROOT, check=True)

step(4, total, "check that every surface Unity will draw has results")
geometry = json.loads((STREAMING / "geometry.json").read_text())
meta = json.loads((STREAMING / "results_meta.json").read_text())
zones = {z["name"].upper() for z in geometry["zones"]}
surfaces = {s["name"].upper() for z in geometry["zones"] for s in z["surfaces"]}
missing = (zones - set(meta["zones"])) | (surfaces - set(meta["surfaces"]))
if missing or meta["hours"] != 8760:
    raise SystemExit(f"FAIL: hours {meta['hours']}, no results for {sorted(missing)}")
for name in ("results_zone_temps.bin", "results_surf_temps.bin"):
    count = len(meta["surfaces"] if "surf" in name else meta["zones"])
    size = (STREAMING / name).stat().st_size
    if size != 4 * count * meta["hours"]:
        raise SystemExit(f"FAIL: {name} is {size} bytes, expected {4 * count * meta['hours']}")
heat = (STREAMING / "results_heat.bin").read_bytes()
if not any(heat):
    raise SystemExit("FAIL: results_heat.bin is all zeros; the HVAC rates did not match the zone names")
print(f"PASS: {len(zones)} zones and {len(surfaces)} surfaces each have {meta['hours']} hourly values, with HVAC loads")

step(5, total, "live stream self-test (EnergyPlus Python API, Jan 1-7, UDP to localhost)")
subprocess.run([PY, "live_stream.py", "--selftest", "--delay", "0"], cwd=ROOT, check=True)

n = 5
if "--unity" in sys.argv:
    n += 1
    step(n, total, "build the Unity scene and render screenshots")
    subprocess.run([PY, "build_viewer.py"], cwd=ROOT, check=True)

if "--webgl" in sys.argv:
    n += 1
    step(n, total, "headless Unity WebGL build into labs/tutorial05/webgl")
    subprocess.run([PY, "build_webgl.py"], cwd=ROOT, check=True)

print("\nPASS: Lesson 5 complete. Open labs/tutorial05/UnityViewer in Unity Hub, open Assets/Scenes/Viewer.unity, press Play.")
