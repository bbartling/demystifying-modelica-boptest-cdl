"""Lesson 3: compile the CDL thermostat with OpenModelica and check it.

Run from any directory: python labs/tutorial03/run_all.py
Requires omc (OMC_EXE or PATH) and Buildings 13.0.1 (omc labs/tutorial03/install.mos).
"""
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
if '"13.0.1"' not in log:
    raise SystemExit("Buildings 13.0.1 did not load; run: omc labs/tutorial03/install.mos")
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

# Transition times: heating must change state exactly at the plateau edges.
# Modelica writes two rows at an event time; the post-event row is a hair later.
changes = []
previous = None
for row in rows:
    raw = row["heating"].strip().lower()
    state = raw == "true" if raw in ("true", "false") else bool(float(raw))
    if previous is not None and state != previous:
        changes.append(float(row["time"]))
    previous = state
expected_changes = [60, 180, 360, 480]
assert len(changes) == len(expected_changes), changes
for got, want in zip(changes, expected_changes):
    assert abs(got - want) < 1e-3, (got, want)
print("PASS: transitions at " + ", ".join(f"{t:g}" for t in changes) + " s")
