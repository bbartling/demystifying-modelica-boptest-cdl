"""Lesson 2: ASHRAE CDL heating sequence — check, export, run on EnergyPlus.

1. Open-loop CDL thermostat on a scripted room-temperature staircase
2. Export the sequence as readable JSON and Python
3. Export an FMI 2.0 co-simulation FMU and run it on the Lesson 01 house

No Modelica heat-balance / room / tau models. EnergyPlus is the plant.
Needs omc, Buildings 13.0.1, FMPy, and the OpenStudio-bundled EnergyPlus.
"""
from __future__ import annotations

import csv
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

from house_setpoint import write_house_data

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
BUILD.mkdir(exist_ok=True)

omc = os.environ.get("OMC_EXE") or shutil.which("omc")
if not omc:
    raise SystemExit("Set OMC_EXE or add omc to PATH")

print("LESSON 2 STEP 1/4: house setpoint, then the open-loop CDL test", flush=True)
TSET = write_house_data(BUILD)
print(f"Setpoint {TSET:.1f} C from labs/house.json")


def simulate(model, stop, intervals, name=None, simflags=""):
    """Compile and run one model in build/<name>/; return the CSV rows."""
    name = name or model
    work = BUILD / name
    work.mkdir(exist_ok=True)
    result = work / f"{model}_res.csv"
    result.unlink(missing_ok=True)
    loads = "".join(
        f'loadFile("{p.as_posix()}");\ngetErrorString();\n'
        for p in (
            BUILD / "HouseData.mo",
            ROOT / "models/HeatingThermostat.mo",
            ROOT / f"models/{model}.mo",
        )
    )
    flags = f', simflags="{simflags}"' if simflags else ""
    script = f"""loadModel(Buildings, {{"13.0.1"}});
getErrorString();
getVersion(Buildings);
{loads}checkModel({model});
getErrorString();
simulate({model}, startTime=0, stopTime={stop},
  numberOfIntervals={intervals}, outputFormat="csv", tolerance=1e-8{flags});
getErrorString();
"""
    (work / "simulate.mos").write_text(script, encoding="utf-8", newline="\n")
    p = subprocess.run([omc, "simulate.mos"], cwd=work, capture_output=True, text=True, errors="replace")
    log = p.stdout + "\n" + p.stderr
    (work / "compiler.log").write_text(log, encoding="utf-8", newline="\n")
    if '"13.0.1"' not in log:
        print(log)
        raise SystemExit("Buildings 13.0.1 did not load; run: omc labs/tutorial02/install.mos")
    if p.returncode or not result.exists() or "LOG_SUCCESS" not in log:
        print(log)
        raise SystemExit(f"Simulation failed; inspect {work / 'compiler.log'}")
    with result.open(newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows or abs(float(rows[-1]["time"]) - stop) > 1e-6:
        raise AssertionError(f"Incomplete simulation: {name}")
    print(f"PASS: {name} simulated to {stop:g} s ({len(rows)} rows)")
    return rows


def is_on(row):
    raw = row["heating"].strip().lower()
    if raw in ("true", "false"):
        return raw == "true"
    value = float(raw)
    if value not in (0, 1):
        raise ValueError(f"Expected a Boolean heating command, got {raw}")
    return bool(value)


def transitions(rows):
    changes, previous = [], None
    for row in rows:
        state = is_on(row)
        if previous is not None and state != previous:
            changes.append((float(row["time"]), state))
        previous = state
    return changes


print("\nOpen-loop thermostat test around the house setpoint", flush=True)
rows = simulate("ThermostatTest", 540, 540)
offsets = [0, -1, 0, 1, 0, -0.5, -1, 0.5, 1]
expected = [False, True, True, False, False, False, True, True, False]
for i, want in enumerate(expected):
    t = i * 60 + 30
    row = min(rows, key=lambda r: abs(float(r["time"]) - t))
    if abs(float(row["time"]) - t) >= 0.01 or not math.isclose(
        float(row["TRoom"]), TSET + offsets[i], abs_tol=1e-9
    ):
        raise AssertionError(f"Missing temperature checkpoint at {t} s")
    if not (
        math.isclose(float(row["ctl.TSet"]), TSET + 273.15, abs_tol=1e-8)
        and math.isclose(float(row["ctl.TRoom"]), TSET + offsets[i] + 273.15, abs_tol=1e-8)
    ):
        raise AssertionError(f"Expected kelvins on both controller inputs at {t} s")
    got = is_on(row)
    if got != want:
        raise AssertionError((t, got, want))
    print(f"PASS t={t}s: TRoom={TSET + offsets[i]:.1f} C heating={got}")
print("PASS: all nine thermostat checkpoints")
changes = [t for t, _ in transitions(rows)]
expected_changes = [60, 180, 360, 480]
if len(changes) != len(expected_changes) or any(
    abs(got - want) >= 1e-3 for got, want in zip(changes, expected_changes)
):
    raise AssertionError(f"Unexpected switching times: {changes}")
print("PASS: transitions at " + ", ".join(f"{t:g}" for t in changes) + " s")

print("\nLESSON 2 STEP 2/4: export the sequence as JSON and Python", flush=True)
subprocess.run([sys.executable, str(ROOT / "export_sequence.py")], cwd=ROOT, check=True)

print("\nLESSON 2 STEP 3/4: export HeatingThermostat as an FMI 2.0 co-simulation FMU", flush=True)
subprocess.run([sys.executable, str(ROOT / "export_fmu.py")], cwd=ROOT, check=True)

print("\nLESSON 2 STEP 4/4: EnergyPlus + CDL FMU for January 1-7", flush=True)
subprocess.run([sys.executable, str(ROOT / "run_cosim.py")], cwd=ROOT, check=True)

print("\nPASS: Lesson 2 complete. Plots: labs/tutorial02/images/cosim_january.png, cosim_heating.png")
