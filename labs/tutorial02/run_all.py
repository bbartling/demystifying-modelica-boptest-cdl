"""Lesson 2: ASHRAE CDL heat+cool sequence — check, export, run on EnergyPlus.

1. Open-loop CDL thermostat on scripted room-temperature staircases
2. Export the sequence as readable JSON and Python
3. Export an FMI 2.0 co-simulation FMU
4. Read its ports and test setpoint changes without EnergyPlus
EnergyPlus co-simulation is Lesson 3.

EnergyPlus is the plant in Lesson 3. The CDL block is the only thing that decides when
heating and cooling run (IdealLoads supply-air actuators). No Modelica
heat-balance / room / tau models.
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

from cdl_mo import hysteresis_params
from house_setpoint import write_house_data

ROOT = Path(__file__).resolve().parent
MO = ROOT / "models" / "HeatingThermostat.mo"
U_LOW, U_HIGH = hysteresis_params(MO)
BUILD = ROOT / "build"
BUILD.mkdir(exist_ok=True)

omc = os.environ.get("OMC_EXE") or shutil.which("omc")
if not omc:
    raise SystemExit("Set OMC_EXE or add omc to PATH")

print("LESSON 2 STEP 1/4: house setpoints, then the open-loop CDL test", flush=True)
SETPOINTS = write_house_data(BUILD)
TSET_HEAT = float(SETPOINTS["heating_setpoint_c"])
TSET_COOL = float(SETPOINTS["cooling_setpoint_c"])
print(
    f"Heat {TSET_HEAT:g} C / cool {TSET_COOL:g} C from {SETPOINTS['source']}"
)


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


def is_flag(row, key):
    raw = row[key].strip().lower()
    if raw in ("true", "false"):
        return raw == "true"
    value = float(raw)
    if value not in (0, 1):
        raise ValueError(f"Expected a Boolean {key} command, got {raw}")
    return bool(value)


def transitions(rows, key="heating"):
    changes, previous = [], None
    for row in rows:
        state = is_flag(row, key)
        if previous is not None and state != previous:
            changes.append((float(row["time"]), state))
        previous = state
    return changes


print("\nOpen-loop thermostat test around the house setpoints", flush=True)
rows = simulate("ThermostatTest", 1080, 1080)
heat_offsets = [0, -1, 0, 1, 0, -0.5, -1, 0.5, 1]


def hysteresis_states(errors, u_low, u_high, initial=False):
    state = initial
    out = []
    for error in errors:
        if not state and error > u_high:
            state = True
        elif state and error < u_low:
            state = False
        out.append(state)
    return out


heat_errors = [-offset for offset in heat_offsets]
heat_expected = hysteresis_states(heat_errors, U_LOW, U_HIGH)
for i, want in enumerate(heat_expected):
    t = i * 60 + 30
    row = min(rows, key=lambda r: abs(float(r["time"]) - t))
    if abs(float(row["time"]) - t) >= 0.01 or not math.isclose(
        float(row["TRoom"]), TSET_HEAT + heat_offsets[i], abs_tol=1e-9
    ):
        raise AssertionError(f"Missing heating temperature checkpoint at {t} s")
    if not (
        math.isclose(float(row["ctl.TSetHeat"]), TSET_HEAT + 273.15, abs_tol=1e-8)
        and math.isclose(float(row["ctl.TRoom"]), TSET_HEAT + heat_offsets[i] + 273.15, abs_tol=1e-8)
    ):
        raise AssertionError(f"Expected kelvins on controller inputs at {t} s")
    got = is_flag(row, "heating")
    cool = is_flag(row, "cooling")
    if got != want or cool:
        raise AssertionError((t, got, want, cool))
    print(f"PASS t={t}s: TRoom={TSET_HEAT + heat_offsets[i]:g} C heating={got} cooling={cool}")
print("PASS: all nine heating checkpoints")

cool_offsets = [0, 1, 0, -1, 0, 0.5, 1, -0.5, -1]
cool_expected = hysteresis_states(cool_offsets, U_LOW, U_HIGH)
for i, want in enumerate(cool_expected):
    t = 540 + i * 60 + 30
    row = min(rows, key=lambda r: abs(float(r["time"]) - t))
    if abs(float(row["time"]) - t) >= 0.01 or not math.isclose(
        float(row["TRoom"]), TSET_COOL + cool_offsets[i], abs_tol=1e-9
    ):
        raise AssertionError(f"Missing cooling temperature checkpoint at {t} s")
    if not (
        math.isclose(float(row["ctl.TSetCool"]), TSET_COOL + 273.15, abs_tol=1e-8)
        and math.isclose(float(row["ctl.TRoom"]), TSET_COOL + cool_offsets[i] + 273.15, abs_tol=1e-8)
    ):
        raise AssertionError(f"Expected kelvins on cooling controller inputs at {t} s")
    got = is_flag(row, "cooling")
    heat = is_flag(row, "heating")
    if got != want or heat:
        raise AssertionError((t, got, want, heat))
    print(f"PASS t={t}s: TRoom={TSET_COOL + cool_offsets[i]:g} C heating={heat} cooling={got}")
print("PASS: all nine cooling checkpoints")

heat_changes = [t for t, _ in transitions(rows, "heating")]
cool_changes = [t for t, _ in transitions(rows, "cooling")]
if U_LOW == -0.5 and U_HIGH == 0.5:
    expected_heat_changes = [60, 180, 360, 480]
    expected_cool_changes = [600, 720, 900, 1020]
    if len(heat_changes) != len(expected_heat_changes) or any(
        abs(got - want) >= 1e-3 for got, want in zip(heat_changes, expected_heat_changes)
    ):
        raise AssertionError(f"Unexpected heating switching times: {heat_changes}")
    if len(cool_changes) != len(expected_cool_changes) or any(
        abs(got - want) >= 1e-3 for got, want in zip(cool_changes, expected_cool_changes)
    ):
        raise AssertionError(f"Unexpected cooling switching times: {cool_changes}")
else:
    print(
        f"NOTE: non-default hysteresis uLow={U_LOW}, uHigh={U_HIGH}; "
        f"switching times were {heat_changes} / {cool_changes} (not compared to defaults)."
    )
print(
    "PASS: heating transitions at "
    + ", ".join(f"{t:g}" for t in heat_changes)
    + " s; cooling at "
    + ", ".join(f"{t:g}" for t in cool_changes)
    + " s"
)

print("\nLESSON 2 STEP 2/4: export the sequence as JSON and Python", flush=True)
subprocess.run([sys.executable, str(ROOT / "export_sequence.py")], cwd=ROOT, check=True)

print("\nLESSON 2 STEP 3/4: export HeatingThermostat as an FMI 2.0 co-simulation FMU", flush=True)
subprocess.run([sys.executable, str(ROOT / "export_fmu.py")], cwd=ROOT, check=True)

print("\nLESSON 2 STEP 4/4: inspect the FMU and change setpoints at a fixed room temperature", flush=True)
subprocess.run([sys.executable, str(ROOT / "try_fmu.py")], cwd=ROOT, check=True)

print("\nPASS: Lesson 2 complete. Next: Lesson 3 (labs/tutorial03) connects this FMU to EnergyPlus.")
