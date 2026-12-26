"""Can the four boundary conditions of one VAV reheat box be set in a simulator, and does the leaving air answer?

  python vav_reheat.py --root /path/to/EnergyPlus-26-1-0 --boptest http://127.0.0.1:5000

Writes VAV_REHEAT.md. Three simulated boxes: EnergyPlus 5ZoneAirCooled (SPACE1-1) and the BOPTEST 0.9.0 cases
multizone_office_simple_air and multizone_office_complex_air (south zone, floor 1). Every case starts from the same
state, holds its commands for one hour and changes one command against the base case. Nothing here is a field result.
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "VAV_REHEAT.md"
COLUMNS = ("supply_c", "airflow", "valve", "water_c", "leaving_c", "zone_c")
STEPS = {"supply air +4 K": "supply", "more airflow": "air", "reheat valve open": "valve", "hot water hotter": "water"}
# Allowed difference between a commanded temperature or water flow and the value the simulator reached.
TOLERANCE = {"supply": ("supply_c", 1.0), "water": ("water_c", 1.0)}

IDF, ZONE = "5ZoneAirCooled", "SPACE1-1"
NODE = "System Node Setpoint"
EP_BASE, EP_STEP = {"supply": 18.0, "air": 0.15, "valve": 0.02, "water": 60.0}, {"supply": 22.0, "air": 0.25, "valve": 0.04, "water": 80.0}
EP_READ = {"supply_c": ("System Node Temperature", f"{ZONE} ZONE COIL AIR IN NODE"),
           "airflow": ("System Node Mass Flow Rate", f"{ZONE} IN NODE"),
           "valve": ("System Node Mass Flow Rate", f"{ZONE} ZONE COIL WATER IN NODE"),
           "water_c": ("System Node Temperature", f"{ZONE} ZONE COIL WATER IN NODE"),
           "leaving_c": ("System Node Temperature", f"{ZONE} IN NODE"),
           "zone_c": ("Zone Mean Air Temperature", ZONE)}


def ep_commands(c: dict) -> dict:
    """EnergyPlus has no VAV damper or reheat valve actuator, so the flows at the two inlet nodes are pinned instead."""
    out = {("Schedule:Compact", "Schedule Value", "SEASONAL RESET SUPPLY AIR TEMP SCH"): c["supply"],
           ("Schedule:Compact", "Schedule Value", "HW LOOP TEMP SCHEDULE"): c["water"],
           # A heating call the coil cannot meet. Without a call the pinned water flow drifted a little low (0.036 for 0.040 kg/s).
           ("Zone Temperature Control", "Heating Setpoint", ZONE): 40.0,
           ("Zone Temperature Control", "Cooling Setpoint", ZONE): 45.0}
    for key, value in ((f"{ZONE} ATU IN NODE", c["air"]), (f"{ZONE} ZONE COIL WATER IN NODE", c["valve"])):
        for limit in ("Minimum", "Maximum"):
            out[NODE, f"Mass Flow Rate {limit} Available Setpoint", key] = value
    return out


def ep_child(root: Path, commands: dict, work: Path) -> dict:
    """January design day; commands from 08:00, mean of 08:50 to 09:00."""
    sys.path.insert(0, str(root))
    from pyenergyplus.api import EnergyPlusAPI
    api = EnergyPlusAPI()
    ex, state, targets = api.exchange, api.state_manager.new_state(), ep_commands(commands)
    handles, rows, errors = {}, [], []
    for name, key in EP_READ.values():
        ex.request_variable(state, name, key)

    def write(s):
        if not ex.api_data_fully_ready(s) or ex.warmup_flag(s) or ex.month(s) != 1 or not 8 <= ex.current_sim_time(s) % 24 < 9.001:
            return
        for actuator, value in targets.items():
            handles.setdefault(actuator, ex.get_actuator_handle(s, *actuator))
            if handles[actuator] < 0:
                errors.append(f"no handle for {actuator}")
            else:
                ex.set_actuator_value(s, handles[actuator], value)

    def read(s):
        if not ex.warmup_flag(s) and ex.month(s) == 1 and 8.8 < ex.current_sim_time(s) % 24 <= 9.001:
            got = {k: ex.get_variable_handle(s, *v) for k, v in EP_READ.items()}
            rows.append({k: ex.get_variable_value(s, h) if h >= 0 else math.nan for k, h in got.items()})

    # Only this calling point is late enough to pin the flows; earlier ones are overwritten by the terminal unit.
    # Schedules and thermostat setpoints are needed before the load is predicted.
    api.runtime.callback_begin_system_timestep_before_predictor(state, write)
    api.runtime.callback_inside_system_iteration_loop(state, write)
    api.runtime.callback_end_zone_timestep_after_zone_reporting(state, read)
    api.runtime.set_console_output_status(state, False)
    code = api.runtime.run_energyplus(state, ["-D", "-w", str(root / "WeatherData" / "USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw"),
                                              "-d", str(work), str(root / "ExampleFiles" / f"{IDF}.idf")])
    if code or errors or not rows:
        raise SystemExit(f"EnergyPlus failed: code {code}, {sorted(set(errors))}, {len(rows)} rows")
    return rows[-1]  # sizing runs come first and do not simulate the coil; the last row is the design day


def run_ep(root: Path, commands: dict) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [sys.executable, __file__, "--root", str(root), "--child", json.dumps(commands), "--work", tmp]
        done = subprocess.run(cmd, capture_output=True, text=True)
        if done.returncode:
            raise SystemExit(done.stderr[-2000:] or f"EnergyPlus child failed ({done.returncode})")
        return json.loads(done.stdout.strip().splitlines()[-1])


SIMPLE = {"case": "multizone_office_simple_air", "day": 26,
          "write": {"supply": "hvac_oveAhu_TSupSet", "air": "hvac_oveZonActSou_yDam", "valve": "hvac_oveZonActSou_yReaHea"},
          "read": {"supply_c": "hvac_reaAhu_TSup_y", "airflow": "hvac_reaZonSou_V_flow_y", "valve": "hvac_oveZonActSou_yReaHea_u",
                   "water_c": "heaPum_reaTSup_y", "leaving_c": "hvac_reaZonSou_TSup_y", "zone_c": "hvac_reaZonSou_TZon_y"}}
BOX = "floor1_fivZonVAV_vAV2_oveZonLoc_"
COMPLEX = {"case": "multizone_office_complex_air", "day": 31,
           "write": {"supply": "floor1_TSupAirSet", "air": BOX + "yDam", "valve": BOX + "yReaHea", "water": "oveHotWatSys_TWSet"},
           "read": {"supply_c": "floor1_reaAHU_TSup_y", "airflow": "floor1_reaZonSou_V_flow_y", "valve": "floor1_reaZonSou_yReheaVal_y",
                    "water_c": "reaHotWatSys_THWSup_y", "leaving_c": "floor1_reaZonSou_TSup_y", "zone_c": "floor1_reaZonSou_TZon_y"}}
BT_BASE, BT_STEP = {"supply": 14.0, "air": 0.5, "valve": 0.5, "water": 60.0}, {"supply": 18.0, "air": 0.8, "valve": 1.0, "water": 80.0}


def run_boptest(url: str, box: dict, commands: dict) -> dict:
    """Start at 08:00 of the case's peak heating day after one day of warm-up; twelve 5 min steps."""
    sys.path.insert(0, str(HERE.parent / "tutorial09"))
    from boptest_client import EXPECTED_VERSION, BoptestClient
    client = BoptestClient(url)
    if client.version() != EXPECTED_VERSION:
        raise SystemExit(f"expected BOPTEST {EXPECTED_VERSION}")
    signals = {}
    for name, point in box["write"].items():
        value = commands[name] + (273.15 if name in ("supply", "water") else 0)
        signals.update({point + "_u": value, point + "_activate": 1})
    client.start(box["case"], step_s=300, start_time=(box["day"] * 24 + 8) * 3600, warmup_s=86400)
    try:
        for _ in range(12):
            sample = client.advance(signals)
    finally:
        client.stop(quiet=True)
    return {k: float(sample[p]) - (273.15 if k.endswith("_c") else 0) for k, p in box["read"].items()}


def experiment(run, base: dict, step: dict, writable) -> list[dict]:
    cases = [("base", None, dict(base))] + [(label, key, {**base, key: step[key]}) for label, key in STEPS.items() if key in writable]
    rows = []
    for label, key, commands in cases:
        got = run(commands)
        if not all(math.isfinite(got[c]) for c in COLUMNS):
            raise SystemExit(f"{label}: a reading is missing")
        rows.append({"label": label, "key": key, "commands": commands, **got})
    return rows


def problems(rows: list[dict], writable) -> list[str]:
    """A step counts only if the simulator reached it, changed only the intended boundary and moved the leaving air."""
    base, out = rows[0], []
    column = {"supply": "supply_c", "air": "airflow", "valve": "valve", "water": "water_c"}
    for r in rows:
        for key, (name, tol) in TOLERANCE.items():
            if key in writable and abs(r[name] - r["commands"][key]) > tol:
                out.append(f"{r['label']}: {name} is {r[name]:.1f}, commanded {r['commands'][key]:.1f}")
        if r["key"] and r[column[r["key"]]] <= base[column[r["key"]]]:
            out.append(f"{r['label']}: {column[r['key']]} did not rise")
        # More air through the same coil leaves cooler; every other step adds heat.
        if r["key"] and (r["leaving_c"] - base["leaving_c"]) * (-1 if r["key"] == "air" else 1) < 0.5:
            out.append(f"{r['label']}: leaving air did not respond as expected")
    return out


def table(rows: list[dict], air: str, valve: str, digits: int) -> list[str]:
    lines = [f"| Case | Air entering box °C | Airflow {air} | {valve} | Hot water °C | **Leaving air °C** | **Zone °C** |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    return lines + [f"| {r['label']} | {r['supply_c']:.1f} | {r['airflow']:.3f} | {r['valve']:.{digits}f} | {r['water_c']:.1f} | "
                    f"{r['leaving_c']:.1f} | {r['zone_c']:.1f} |" for r in rows]


def report(ep: list[dict], simple: list[dict], complex_: list[dict]) -> str:
    code = lambda box: ", ".join("`" + p + "_u`" for p in box["write"].values())  # noqa: E731
    return "\n".join([
        "# One VAV reheat box, driven from its boundaries", "",
        "Generated by [`vav_reheat.py`](vav_reheat.py). All three boxes are simulated. Each case holds its commands for one hour from the same "
        "start and changes one command against the base case. Values are read at the end of the hour.", "",
        f"## EnergyPlus 26.1, `{IDF}`, {ZONE}", "", *table(ep, "kg/s", "Coil water kg/s", 3), "",
        "Commands: two schedules (supply air and hot water temperature) and the minimum and maximum available flow at the two inlet nodes "
        "(air and coil water), written at `callback_inside_system_iteration_loop`. There is no damper or valve actuator. The thermostat is raised so "
        "that the pinned water flow, and not the room, limits the heat. The base supply air is 18 °C because this air handler has no economizer: "
        "asked for 14 °C in this January hour, it reached only 16.6 °C. The \"+4 K\" is the command: the supply air here reached +3.5 K in the hour.", "",
        f"## BOPTEST 0.9.0, `{SIMPLE['case']}`, south zone", "", *table(simple, "m³/s", "Valve", 2), "",
        f"Commands: {code(SIMPLE)}. The hot-water temperature is fixed at 45 °C in the model and is not an input.", "",
        f"## BOPTEST 0.9.0, `{COMPLEX['case']}`, floor 1 south zone", "", *table(complex_, "m³/s", "Valve", 2), "",
        f"Commands: {code(COMPLEX)}. The hot-water setpoint belongs to the boiler plant and changes every coil in the building. "
        "It is measured at the plant and not at the box. With the valve held open the zone reaches 34.3 °C because the override bypasses the zone "
        "temperature loop, which would have closed the valve.", "",
        "In both BOPTEST cases the damper position is the command and the airflow is the result. "
        "The entering air is read at the air handler, because there is no sensor at the box inlet.", ""])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, required=True, help="EnergyPlus 26.1 folder")
    ap.add_argument("--boptest", default="http://127.0.0.1:5000")
    ap.add_argument("--child", help=argparse.SUPPRESS)
    ap.add_argument("--work", type=Path, help=argparse.SUPPRESS)
    args = ap.parse_args()
    root = args.root.resolve()
    if args.child:
        print(json.dumps(ep_child(root, json.loads(args.child), args.work)))
        return 0
    ep = experiment(lambda c: run_ep(root, c), EP_BASE, EP_STEP, EP_BASE)
    boxes = [experiment(lambda c, b=b: run_boptest(args.boptest, b, c), BT_BASE, BT_STEP, b["write"]) for b in (SIMPLE, COMPLEX)]
    bad = problems(ep, EP_BASE) + [p for rows, b in zip(boxes, (SIMPLE, COMPLEX)) for p in problems(rows, b["write"])]
    text = report(ep, *boxes)
    print(text)
    if bad:
        print("FAIL:\n  " + "\n  ".join(bad))
        return 1
    OUT.write_text(text, encoding="utf-8")
    print(f"PASS: wrote {OUT.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
