"""Lesson 4: compile the CDL thermostat with OpenModelica and check it on the house.

Run from any directory: python labs/tutorial04/run_all.py
Requires omc (OMC_EXE or PATH), Buildings 13.0.1 (omc labs/tutorial04/install.mos)
and EnergyPlus for the weather file that sizes the heater (Lesson 02's house_rc.py).

Part 1 (open loop): nine checkpoints and four switching times around the house
heating setpoint. Part 2 (closed loop): the same thermostat switching the house
heater, with the house as Lesson 02's 1R1C model, on a mild day (0 C) and on
the constant cold sizing condition from the tutorial weather file.
"""
import csv
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
BUILD.mkdir(exist_ok=True)
sys.path.insert(0, str(ROOT.parent / "tutorial02"))
from house_rc import write_outputs  # noqa: E402  (Lesson 02: UA, C and heater from labs/house.json)

omc = os.environ.get("OMC_EXE") or shutil.which("omc")
if not omc:
    raise SystemExit("Set OMC_EXE or add omc to PATH")

print("LESSON 4 STEP 1/4: house numbers from Lesson 02", flush=True)
HOUSE = write_outputs(BUILD)
TSET, UA, C, Q = HOUSE["heating_setpoint_C"], HOUSE["UA_W_per_K"], HOUSE["C_J_per_K"], HOUSE["heater_W"]
TDESIGN = HOUSE["design_temperature_C"]
print(f"Setpoint {TSET:.1f} C, UA {UA:.2f} W/K, C {C:,.0f} J/K, heater {Q:,.0f} W, "
      f"weather-file sizing condition {TDESIGN:.1f} C")


def simulate(model, stop, intervals, name=None, simflags=""):
    """Compile and run one model in build/<name>/; return the CSV rows."""
    name = name or model
    work = BUILD / name
    work.mkdir(exist_ok=True)
    result = work / f"{model}_res.csv"
    result.unlink(missing_ok=True)
    loads = "".join(f'loadFile("{p.as_posix()}");\ngetErrorString();\n' for p in (
        BUILD / "HouseData.mo", ROOT / "models/HeatingThermostat.mo", ROOT / f"models/{model}.mo"))
    flags = f', simflags="{simflags}"' if simflags else ""
    script = f'''loadModel(Buildings, {{"13.0.1"}});
getErrorString();
getVersion(Buildings);
{loads}checkModel({model});
getErrorString();
simulate({model}, startTime=0, stopTime={stop},
  numberOfIntervals={intervals}, outputFormat="csv", tolerance=1e-8{flags});
getErrorString();
'''
    (work / "simulate.mos").write_text(script, encoding="utf-8")
    p = subprocess.run([omc, "simulate.mos"], cwd=work, capture_output=True, text=True, errors="replace")
    log = p.stdout + "\n" + p.stderr
    (work / "compiler.log").write_text(log, encoding="utf-8")
    if '"13.0.1"' not in log:
        print(log)
        raise SystemExit("Buildings 13.0.1 did not load; run: omc labs/tutorial04/install.mos")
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
    return raw == "true" if raw in ("true", "false") else bool(float(raw))


def transitions(rows):
    # Modelica writes two rows at an event time; the post-event row is a hair later.
    changes, previous = [], None
    for row in rows:
        state = is_on(row)
        if previous is not None and state != previous:
            changes.append((float(row["time"]), state))
        previous = state
    return changes


print("\nLESSON 4 STEP 2/4: open-loop thermostat test around the house setpoint", flush=True)
rows = simulate("ThermostatTest", 540, 540)
offsets = [0, -1, 0, 1, 0, -0.5, -1, 0.5, 1]
expected = [False, True, True, False, False, False, True, True, False]
for i, want in enumerate(expected):
    t = i * 60 + 30
    row = min(rows, key=lambda r: abs(float(r["time"]) - t))
    assert abs(float(row["time"]) - t) < 0.01
    assert abs(float(row["TRoom"]) - (TSET + offsets[i])) < 1e-9, row["TRoom"]
    got = is_on(row)
    assert got == want, (t, got, want)
    print(f"PASS t={t}s: TRoom={TSET + offsets[i]:.1f} C heating={got}")
print("PASS: all nine thermostat checkpoints")
changes = [t for t, _ in transitions(rows)]
expected_changes = [60, 180, 360, 480]
assert len(changes) == len(expected_changes), changes
for got, want in zip(changes, expected_changes):
    assert abs(got - want) < 1e-3, (got, want)
print("PASS: transitions at " + ", ".join(f"{t:g}" for t in changes) + " s")


def closed_loop(label, t_out, hours):
    stop = hours * 3600
    rows = simulate("HouseClosedLoop", stop, hours * 60, name=f"HouseClosedLoop_{label}",
                    simflags=f"-override=TOutC={t_out:g}")
    temps = [(float(r["time"]), float(r["TRoomC"])) for r in rows]
    reached = next((t for t, temp in temps if temp >= TSET - 0.5), None)
    assert reached is not None, f"{label}: the house never reached {TSET - 0.5} C"
    after = [temp for t, temp in temps if t >= reached]
    low, high = min(after), max(after)
    # Hysteresis band is setpoint +/- 0.5 K; allow 0.05 K for output sampling.
    assert low >= TSET - 0.55 and high <= TSET + 0.55, (label, low, high)
    print(f"PASS {label}: outdoor {t_out:.1f} C, 18 C -> {TSET - 0.5:.1f} C in {reached / 3600:.2f} h, "
          f"then held between {low:.2f} and {high:.2f} C")
    return rows, reached


print("\nLESSON 4 STEP 3/4: closed loop on a mild day (outdoor 0 C, 48 h)", flush=True)
rows, reached = closed_loop("mild", 0.0, 48)
ons = [t for t, state in transitions(rows) if state and t > reached]
assert len(ons) >= 3, f"Expected several heating cycles, got {len(ons)}"
start, end = ons[0], ons[-1]
energy = {float(r["time"]): float(r["EHeat"]) for r in rows}
duty = (energy[end] - energy[start]) / (Q * (end - start))
expected_duty = UA * (TSET - 0.0) / Q
cycle_h = (end - start) / (len(ons) - 1) / 3600
assert abs(duty - expected_duty) < 0.02, (duty, expected_duty)
print(f"PASS mild: {len(ons) - 1} full cycles of {cycle_h:.2f} h, duty cycle {duty:.3f} "
      f"vs UA x (TSet - TOut) / Q = {expected_duty:.3f}")

print(f"\nLESSON 4 STEP 4/4: closed loop at the weather-file sizing condition (outdoor {TDESIGN:.1f} C, 96 h)", flush=True)
rows, reached = closed_loop("design", TDESIGN, 96)
print(f"PASS design: the {Q:,.0f} W heater recovers and holds the house against a "
      f"{UA * (TSET - TDESIGN):,.0f} W design load")

print("\nPASS: Lesson 4 complete. Outputs: labs/tutorial04/build/")
