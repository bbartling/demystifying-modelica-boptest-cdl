import csv
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
BUILD.mkdir(exist_ok=True)
omc = os.environ.get("OMC_EXE") or shutil.which("omc")
if not omc:
    raise SystemExit("Set OMC_EXE or add omc to PATH")
result = BUILD / "ThermostatTest_res.csv"
result.unlink(missing_ok=True)
script = f'''loadModel(Buildings, {{"13.0.1"}});
getErrorString();
getVersion(Buildings);
loadFile("{(ROOT / "models/HeatingThermostat.mo").as_posix()}");
getErrorString();
loadFile("{(ROOT / "models/ThermostatTest.mo").as_posix()}");
getErrorString();
checkModel(ThermostatTest);
getErrorString();
simulate(ThermostatTest, startTime=0, stopTime=540,
  numberOfIntervals=540, outputFormat="csv", tolerance=1e-8);
getErrorString();
'''
(BUILD / "simulate.mos").write_text(script, encoding="utf-8")
p = subprocess.run([omc, "simulate.mos"], cwd=BUILD,
                   capture_output=True, text=True, errors="replace")
log = p.stdout + "\n" + p.stderr
(BUILD / "compiler.log").write_text(log, encoding="utf-8")
print(log)
if p.returncode or not result.exists() or "LOG_SUCCESS" not in log:
    raise SystemExit("Simulation failed; inspect build/compiler.log")
with result.open(newline="") as f:
    rows = list(csv.DictReader(f))
if not rows or abs(float(rows[-1]["time"]) - 540) > 1e-6:
    raise AssertionError("Incomplete simulation")
expected = [False, True, True, False, False, False, True, True, False]
for i, want in enumerate(expected):
    t = i * 60 + 30
    row = min(rows, key=lambda r: abs(float(r["time"]) - t))
    assert abs(float(row["time"]) - t) < 0.01
    raw = row["heating"].strip().lower()
    got = raw == "true" if raw in ("true", "false") else bool(float(raw))
    assert got == want, (t, got, want)
    print(f"PASS t={t}s: heating={got}")
print("PASS: all nine thermostat checkpoints")
