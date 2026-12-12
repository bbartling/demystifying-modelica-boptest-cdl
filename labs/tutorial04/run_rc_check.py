"""Optional appendix: the CDL thermostat on the Lesson 02 1R1C house.

This is the training-wheels plant from Lessons 2 and 3, not the Lesson 4
co-simulation. run_all.py does not start it.

    python labs/tutorial04/run_rc_check.py

Needs omc, Buildings 13.0.1, and the Chicago weather file (house_rc.py).
"""
import csv
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
BUILD.mkdir(exist_ok=True)
sys.path.insert(0, str(ROOT.parent / "tutorial02"))
from house_rc import write_outputs  # noqa: E402

omc = os.environ.get("OMC_EXE") or shutil.which("omc")
if not omc:
    raise SystemExit("Set OMC_EXE or add omc to PATH")

print("APPENDIX: 1R1C closed loop (not the EnergyPlus co-simulation)", flush=True)
HOUSE = write_outputs(BUILD)
TSET, UA, C, Q = HOUSE["heating_setpoint_C"], HOUSE["UA_W_per_K"], HOUSE["C_J_per_K"], HOUSE["heater_W"]
TDESIGN = HOUSE["design_temperature_C"]
print(f"Setpoint {TSET:.1f} C, UA {UA:.2f} W/K, C {C:,.0f} J/K, heater {Q:,.0f} W, "
      f"weather-file sizing condition {TDESIGN:.1f} C")


def simulate(model, stop, intervals, name=None, simflags=""):
    name = name or model
    work = BUILD / name
    work.mkdir(exist_ok=True)
    result = work / f"{model}_res.csv"
    result.unlink(missing_ok=True)
    loads = "".join(
        f'loadFile("{p.as_posix()}");\ngetErrorString();\n'
        for p in (BUILD / "HouseData.mo", ROOT / "models/HeatingThermostat.mo", ROOT / f"models/{model}.mo")
    )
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
    (work / "simulate.mos").write_text(script, encoding="utf-8", newline="\n")
    process = subprocess.run([omc, "simulate.mos"], cwd=work, capture_output=True, text=True, errors="replace")
    log = process.stdout + "\n" + process.stderr
    (work / "compiler.log").write_text(log, encoding="utf-8", newline="\n")
    if '"13.0.1"' not in log:
        print(log)
        raise SystemExit("Buildings 13.0.1 did not load; run: omc labs/tutorial04/install.mos")
    if process.returncode or not result.exists() or "LOG_SUCCESS" not in log:
        print(log)
        raise SystemExit(f"Simulation failed; inspect {work / 'compiler.log'}")
    with result.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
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


def closed_loop(label, t_out, hours):
    stop = hours * 3600
    rows = simulate("HouseClosedLoop", stop, hours * 60, name=f"HouseClosedLoop_{label}",
                    simflags=f"-override=TOutC={t_out:g}")
    temps = [(float(row["time"]), float(row["TRoomC"])) for row in rows]
    lower, upper = TSET - 0.5, TSET + 0.5
    reached = next((t for t, temp in temps if temp >= lower), None)
    if reached is None:
        raise AssertionError(f"{label}: the house never reached {lower} C")
    after = [temp for _t, temp in temps if _t >= reached]
    low, high = min(after), max(after)
    if low < lower - 0.05 or high > upper + 0.05:
        raise AssertionError((label, low, high))
    print(f"PASS {label}: outdoor {t_out:.1f} C, 18 C -> {TSET - 0.5:.1f} C in {reached / 3600:.2f} h, "
          f"then held between {low:.2f} and {high:.2f} C")
    equilibrium = t_out + Q / UA
    if equilibrium <= upper or t_out >= lower:
        raise AssertionError(f"{label}: the house cannot cycle across both thresholds")
    tau = C / UA
    recovery = tau * math.log((equilibrium - 18) / (equilibrium - lower))
    if abs(reached - recovery) > 61:
        raise AssertionError(f"{label}: recovery {reached:.1f} s, predicted {recovery:.1f} s")
    heat_s = tau * math.log((equilibrium - lower) / (equilibrium - upper))
    coast_s = tau * math.log((upper - t_out) / (lower - t_out))
    changes = transitions(rows)
    starts = [t for t, heating in changes if heating and t > reached]
    if len(starts) < 2:
        raise AssertionError(f"{label}: no complete cycle after recovery")
    for (begin, heating), (end, _) in zip(changes, changes[1:]):
        predicted = heat_s if heating else coast_s
        if abs(end - begin - predicted) > 2:
            raise AssertionError(f"{label}: stroke lasted {end - begin:.1f} s, predicted {predicted:.1f} s")
    begin, end = starts[0], starts[-1]
    energy = {float(row["time"]): float(row["EHeat"]) for row in rows}
    duty = (energy[end] - energy[begin]) / (Q * (end - begin))
    expected_duty = heat_s / (heat_s + coast_s)
    if not math.isclose(duty, expected_duty, abs_tol=0.001):
        raise AssertionError((label, duty, expected_duty))
    cycles = len(starts) - 1
    print(f"PASS {label}: {cycles} full cycles of {(end - begin) / cycles / 3600:.2f} h, "
          f"duty {duty:.3f} vs analytical {expected_duty:.3f}")


closed_loop("mild", 0.0, 48)
closed_loop("cold", TDESIGN, 96)
print(f"PASS cold: modeled heat loss at setpoint {UA * (TSET - TDESIGN):,.0f} W, "
      f"delivered heater capacity {Q:,.0f} W")
print("PASS: 1R1C appendix complete. The Lesson 4 runner itself co-simulates EnergyPlus.")
