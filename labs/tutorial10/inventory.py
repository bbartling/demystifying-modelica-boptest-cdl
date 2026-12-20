"""Lesson 10: build POINTS_LIST.md, a BAS-style read/write points list, from stock EnergyPlus HVAC examples.
EnergyPlus runs all building and equipment physics. Python only lists API points and exercises
one actuator per system: get handle, set value, read back, reset."""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
POINTS_LIST = HERE / "POINTS_LIST.md"

# Stock example -> (system description, probe actuator, probe value, observed sensor, design day)
MODELS = {
    "HeatPump": ("Single-speed air-to-air heat pump", ("Outdoor Air Controller", "Air Mass Flow Rate", "OA CONTROLLER 1"),
                 0.05, ("Air System Outdoor Air Mass Flow Rate", "TYPICAL TERMINAL REHEAT 1"), (1, 21)),
    "MultiSpeedHeatPump": ("Multispeed heat pump", ("Coil Speed Control", "Unitary System DX Coil Speed Value", "DXAC HEAT PUMP 1"),
                           1.0, ("Zone Air System Sensible Heating Rate", "EAST ZONE"), (1, 21)),
    "RefBldgSmallOfficeNew2004_Chicago": ("Small office, packaged single-zone RTUs", ("Fan", "Fan Pressure Rise", "PSZ-AC:1_FAN"),
                                          100.0, ("Fan Electricity Rate", "PSZ-AC:1_FAN"), (1, 21)),
    "5ZoneAirCooled": ("VAV AHU with reheat, air-cooled chiller, boiler", ("Fan", "Fan Pressure Rise", "SUPPLY FAN 1"),
                       100.0, ("Fan Electricity Rate", "SUPPLY FAN 1"), (1, 21)),
    "RefBldgLargeOfficeNew2004_Chicago": ("Large office, VAV AHUs, chillers, boiler, cooling tower",
                                          ("Pump", "Pump Mass Flow Rate", "HEATSYS1 PUMP"), 5.0,
                                          ("Pump Mass Flow Rate", "HEATSYS1 PUMP"), (1, 21)),
    "CoolingTower_VariableSpeed": ("Variable-speed cooling tower and condenser pump", ("Pump", "Pump Mass Flow Rate", "CW CIRC PUMP"),
                                   5.0, ("Pump Mass Flow Rate", "CW CIRC PUMP"), (7, 21)),
}

HVAC = "HVAC Equipment & Supervisory Control"
SCHEDULES = "Schedules"
NODES = "System Node Setpoints"
OTHER = "Building / Weather / Surface / Other"
CATEGORIES = (HVAC, SCHEDULES, NODES, OTHER)
HVAC_COMPONENTS = ("fan", "pump", "coil", "airloophvac", "airterminal:", "unitary hvac",
                   "outdoor air controller", "zone temperature control", "zone humidity control",
                   "plant loop overall", "supply side", "demand side", "plant component")
SIZING_WORDS = ("autosized", "sizing:")

# Representative BAS read points, in display order.
READ_POINTS = ("Site Outdoor Air Drybulb Temperature", "Zone Mean Air Temperature",
               "Zone Thermostat Heating Setpoint Temperature", "Zone Thermostat Cooling Setpoint Temperature",
               "System Node Temperature", "System Node Mass Flow Rate", "System Node Setpoint Temperature",
               "Fan Electricity Rate", "Fan Air Mass Flow Rate", "Air System Outdoor Air Mass Flow Rate",
               "Zone Air System Sensible Heating Rate", "Zone Air System Sensible Cooling Rate",
               "Heating Coil Heating Rate", "Cooling Coil Total Cooling Rate",
               "Boiler Heating Rate", "Chiller Electricity Rate", "Chiller Evaporator Outlet Temperature",
               "Pump Mass Flow Rate", "Pump Electricity Rate", "Cooling Tower Fan Electricity Rate")
READ_METERS = ("Electricity:Facility", "Electricity:HVAC", "NaturalGas:Facility")


def category(component, control):
    name, kind = component.lower(), control.lower()
    if name.startswith("schedule"):
        return SCHEDULES
    if name == "system node setpoint":
        return NODES
    if any(word in kind or word in name for word in SIZING_WORDS):
        return OTHER
    if name.startswith(HVAC_COMPONENTS):
        return HVAC
    return OTHER
def find_root(cli_root=None):
    """--root, then ENERGYPLUS_DIR, then common install folders."""
    if cli_root:
        return Path(cli_root).expanduser().resolve()
    if os.environ.get("ENERGYPLUS_DIR"):
        return Path(os.environ["ENERGYPLUS_DIR"]).expanduser().resolve()
    homes = [Path.home() / "EnergyPlus", Path("/usr/local"), Path("/opt"), Path("C:/"), Path("/")]
    found = [p for home in homes if home.is_dir() for p in home.glob("[Ee]nergy[Pp]lus*")
             if (p / "pyenergyplus").is_dir()]
    if not found:
        raise SystemExit("EnergyPlus not found. Pass --root or set ENERGYPLUS_DIR to the install folder.")
    return sorted(found, key=lambda p: p.name)[-1].resolve()
def version(root):
    exe = root / ("energyplus.exe" if (root / "energyplus.exe").is_file() else "energyplus")
    try:
        out = subprocess.run([str(exe), "--version"], capture_output=True, text=True).stdout
    except OSError:
        out = ""
    return out.strip().replace("EnergyPlus, Version ", "") or root.name
def discover(ex, state):
    """Every API point with its handle. Returns rows: (access, kind, component, control, key, unit)."""
    rows = []
    for p in ex.get_api_data(state):
        if p.what == "Actuator":
            h = ex.get_actuator_handle(state, p.name, p.type, p.key)
            access = "W"
        elif p.what == "OutputVariable":
            h, access = ex.get_variable_handle(state, p.name, p.key), "R"
        elif p.what == "InternalVariable":
            h, access = ex.get_internal_variable_handle(state, p.name, p.key), "R"
        elif p.what == "OutputMeter":
            h, access = ex.get_meter_handle(state, p.key), "R"
            # EnergyPlus returns -1 for meter index 0 (Electricity:Facility), but handle 0 reads it.
            if h < 0 and p.key == "Electricity:Facility":
                h = 0
        else:
            continue
        rows.append((access if h >= 0 else "?", p.what, p.name, p.type, p.key, p.unit))
    return sorted(set(rows))
def scan(root, name, work):
    sys.path.insert(0, str(root))
    from pyenergyplus.api import EnergyPlusAPI
    api = EnergyPlusAPI()
    state = api.state_manager.new_state()
    ex, rt = api.exchange, api.runtime
    rows = []
    def collect(s):
        if rows or not ex.api_data_fully_ready(s) or ex.warmup_flag(s):
            return
        rows.extend(discover(ex, s))
    for sensor in READ_POINTS:
        ex.request_variable(state, sensor, "*")
    rt.callback_end_zone_timestep_after_zone_reporting(state, collect)
    rc = rt.run_energyplus(state, ["-D", "-d", str(work), str(root / "ExampleFiles" / (name + ".idf"))])
    api.state_manager.delete_state(state)
    if rc or not rows:
        raise RuntimeError(f"Scan failed for {name}; see {work}")
    return rows
def probe(root, name, work):
    """Baseline run, then a run that writes one actuator for 6 zone timesteps and releases it."""
    sys.path.insert(0, str(root))
    from pyenergyplus.api import EnergyPlusAPI
    _, act, value, sensor, day = MODELS[name]
    def run(write, tag):
        api = EnergyPlusAPI()
        state = api.state_manager.new_state()
        ex, rt = api.exchange, api.runtime
        log, st = [], {"k": -1, "h": None, "sh": None, "before": None, "readback": None, "after": None}
        ex.request_variable(state, *sensor)
        def ready(s):
            return (ex.api_data_fully_ready(s) and not ex.warmup_flag(s) and ex.kind_of_sim(s) == 1
                    and (ex.month(s), ex.day_of_month(s)) == day)
        def begin(s):  # actuator writes take effect for the upcoming zone timestep
            if not write or not ready(s):
                return
            if st["h"] is None:
                st["h"] = ex.get_actuator_handle(s, *act)
                if st["h"] < 0:
                    raise RuntimeError(f"Probe actuator not found: {act}")
            k = st["k"] + 1
            if k == 4:
                st["before"] = ex.get_actuator_value(s, st["h"])
                ex.set_actuator_value(s, st["h"], value)
                st["readback"] = ex.get_actuator_value(s, st["h"])
            elif k == 10:
                ex.reset_actuator(s, st["h"])
            elif k == 11:
                st["after"] = ex.get_actuator_value(s, st["h"])
        def end(s):
            if not ready(s):
                return
            if st["sh"] is None:
                st["sh"] = ex.get_variable_handle(s, *sensor)
            st["k"] += 1
            log.append(ex.get_variable_value(s, st["sh"]) if st["sh"] >= 0 else None)
        rt.callback_begin_zone_timestep_before_init_heat_balance(state, begin)
        rt.callback_end_zone_timestep_after_zone_reporting(state, end)
        rt.run_energyplus(state, ["-D", "-d", str(work / tag), str(root / "ExampleFiles" / (name + ".idf"))])
        api.state_manager.delete_state(state)
        return st, log
    _, base = run(False, "baseline")
    st, test = run(True, "override")
    avg = lambda xs: sum(xs) / len(xs) if xs and None not in xs else None
    return {"actuator": list(act), "sensor": list(sensor), "day": list(day), "value": value,
            "before": st["before"], "readback": st["readback"], "after": st["after"],
            "sensor_hold": avg(test[4:10]),
            "sensor_hold_base": avg(base[4:10]), "sensor_after": avg(test[10:13]),
            "sensor_after_base": avg(base[10:13])}
def run_child(root, name, mode, work):
    folder = work / f"{name}-{mode}"
    folder.mkdir()
    out = folder / "result.json"
    cmd = [sys.executable, __file__, "--root", str(root), "--child", name, "--mode", mode, "--work", str(folder)]
    if subprocess.run(cmd, stdout=subprocess.DEVNULL).returncode:
        raise SystemExit(f"{mode} failed for {name}")
    return json.loads(out.read_text(encoding="utf-8"))
def fmt(x, digits=3):
    if x is None:
        return "n/a"
    return f"{x:.{digits}f}".rstrip("0").rstrip(".") if abs(x) < 1e5 else f"{x:.0f}"
def unit(u):
    return u.strip("[] ") or "-"
def md_table(header, rows):
    esc = lambda c: str(c).replace("|", "&#124;")
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return "\n".join(lines + ["| " + " | ".join(esc(c) for c in row) + " |" for row in rows])
def group(rows, access):
    """Group points by component and control/variable: (component, control, unit, count, example key)."""
    counts, example = Counter(), {}
    for acc, kind, comp, ctrl, key, u in rows:
        if acc != access:
            continue
        k = ((key if kind == "OutputMeter" else comp or kind), ctrl or kind, unit(u))
        counts[k] += 1
        example.setdefault(k, key)
    return [(c, t, u, n, example[(c, t, u)]) for (c, t, u), n in sorted(counts.items())]
def response(p):
    hold, base = p["sensor_hold"], p["sensor_hold_base"]
    if hold is None or base is None:
        return "Sensor not available"
    moved = abs(hold - base) > max(1e-3, 0.02 * abs(base))
    back = (p["sensor_after"] is not None and p["sensor_after_base"] is not None
            and abs(p["sensor_after"] - p["sensor_after_base"]) <= max(1e-3, 0.05 * abs(p["sensor_after_base"])))
    if not moved:
        return "Readback OK; sensor unchanged vs baseline"
    return "Sensor moved vs baseline; " + ("returned to baseline after reset" if back else "still off baseline after reset")
def points_list(results, probes, ver):
    out = ["# Lesson 10 · EnergyPlus BAS points list", "",
           f"Generated by [`inventory.py`](inventory.py) on **EnergyPlus {ver}** from the stock example IDFs "
           "(design days). EnergyPlus computes every heat balance and equipment model; Python only lists points "
           "and exercises actuators through `get_actuator_handle`, `set_actuator_value`, `get_actuator_value` "
           "and `reset_actuator`.", "",
           "Regenerate (output goes to `labs/tutorial10/POINTS_LIST.md`):", "",
           "~~~bash",
           "python labs/tutorial10/inventory.py --root /path/to/EnergyPlus-26-1-0      # Linux",
           "~~~", "", "~~~powershell",
           ".\\.venv\\Scripts\\python.exe labs\\tutorial10\\inventory.py --root C:\\EnergyPlusV26-1-0   # Windows",
           "~~~", "",
           "## Summary", "",
           "Writable points are split into four buckets. Only the first bucket is a BAS-style HVAC control list. "
           "**System Node Setpoints** exist on nearly every node, but a node setpoint only drives equipment when a "
           "setpoint manager or controller uses that node. **Building / Weather / Surface / Other** covers EMS-style "
           "actuators such as surfaces, materials, curves, weather, internal gains, infiltration and autosizing.", ""]
    summary = []
    for name, rows in results.items():
        cats = Counter(category(r[2], r[3]) for r in rows if r[0] == "W")
        reads = Counter(r[1] for r in rows if r[0] == "R")
        summary.append((MODELS[name][0], f"`{name}`", reads["OutputVariable"], reads["InternalVariable"],
                        reads["OutputMeter"], *(cats[c] for c in CATEGORIES), sum(1 for r in rows if r[0] == "?")))
    out += [md_table(["System", "Example", "Output vars", "Internal vars", "Meters", "HVAC writable",
                      "Schedules", "Node setpoints", "Bldg/weather/other", "Unresolved"], summary), ""]
    out += ["`Electricity:Facility` is meter index 0, and this EnergyPlus API returns -1 from "
            "`get_meter_handle` for it. The script maps that one meter to handle 0, which reads it correctly, "
            "so it is counted as a read point.", ""]
    out += ["## Live actuator probe: get, set, read back, reset", "",
            "Each row runs the design day twice. The baseline run writes nothing. The override run records the "
            "actuator value, writes the test value at zone timestep 4, holds it for 6 zone timesteps, then calls "
            "`reset_actuator`. Sensor columns are averages over the same timesteps in each run.", "",
            "Readback proves the API accepted the override. The sensor columns show whether EnergyPlus physics "
            "responded. `get_actuator_value` keeps returning the last written value after `reset_actuator`, so "
            "the release is judged from the sensor returning to its baseline, not from the actuator readback. A readback of 0 before the write means no override was active, not that the equipment was off or at zero.", ""]
    rows = []
    for name, p in probes.items():
        comp, ctrl, key = p["actuator"]
        d = f"{p['day'][0]:02d}/{p['day'][1]:02d}"
        rows.append((f"`{name}`", f"{comp} / {ctrl}", key, d,
                     f"{fmt(p['before'])} -> {fmt(p['value'])} -> {fmt(p['readback'])} -> {fmt(p['after'])}",
                     f"{p['sensor'][0]} ({p['sensor'][1]})",
                     fmt(p['sensor_hold_base']), fmt(p['sensor_hold']),
                     f"{fmt(p['sensor_after_base'])} / {fmt(p['sensor_after'])}", response(p)))
    out += [md_table(["Example", "Actuator", "Key", "Design day", "Actuator readback: before -> written -> held -> after reset",
                      "Observed sensor", "Sensor during hold: baseline", "Sensor during hold: override", "After reset: baseline / override",
                      "Result"], rows), ""]
    for name, rows_ in results.items():
        out += [f"## {MODELS[name][0]} (`{name}`)", "", "### Writable HVAC points", ""]
        hvac = [g for g in group(rows_, "W") if category(g[0], g[1]) == HVAC]
        out += [md_table(["Component", "Control type", "Units", "Count", "Example key", "R/W"],
                         [(c, t, u, n, k, "W") for c, t, u, n, k in hvac]), ""]
        others = Counter(category(r[2], r[3]) for r in rows_ if r[0] == "W")
        out += [f"Other writable points: {others[SCHEDULES]} schedule, {others[NODES]} system node setpoint, "
                f"{others[OTHER]} building/weather/surface/other.", "", "### Representative read points", ""]
        reads = []
        for comp, ctrl, u, n, k in group(rows_, "R"):
            if comp in READ_POINTS:
                reads.append((comp, k if n == 1 else f"{k} (+{n - 1} more)", u, n))
        order = {v: i for i, v in enumerate(READ_POINTS)}
        reads.sort(key=lambda r: order.get(r[0], 99))
        meters = [(r[4], unit(r[5])) for r in rows_ if r[1] == "OutputMeter" and r[4] in READ_METERS]
        table = [(a, b, c, "Variable", "R") for a, b, c, n in reads if a not in READ_METERS]
        table += [(m, "Whole building", u, "Meter", "R") for m, u in meters]
        out += [md_table(["Point", "Key", "Units", "Kind", "R/W"], table), ""]
    return "\n".join(out) + "\n"
def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", help="EnergyPlus install folder (default: ENERGYPLUS_DIR or auto-detect)")
    parser.add_argument("--child", choices=MODELS, help=argparse.SUPPRESS)
    parser.add_argument("--mode", choices=("scan", "probe"), help=argparse.SUPPRESS)
    parser.add_argument("--work", help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = find_root(args.root)
    if not (root / "pyenergyplus").is_dir():
        raise SystemExit(f"No pyenergyplus folder in {root}")
    if args.mode:  # child process: one EnergyPlus state per process
        work = Path(args.work)
        data = {"rows": scan(root, args.child, work)} if args.mode == "scan" else probe(root, args.child, work)
        (work / "result.json").write_text(json.dumps(data), encoding="utf-8")
        return
    results, probes = {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        for name in MODELS:
            if not (root / "ExampleFiles" / (name + ".idf")).is_file():
                raise SystemExit(f"Missing example {name}.idf in {root / 'ExampleFiles'}")
            results[name] = [tuple(r) for r in run_child(root, name, "scan", Path(tmp))["rows"]]
            probes[name] = run_child(root, name, "probe", Path(tmp))
            print(f"scanned {name}: {len(results[name])} points")
    POINTS_LIST.write_text(points_list(results, probes, version(root)), encoding="utf-8")
    print(f"wrote {POINTS_LIST}")


if __name__ == "__main__":
    main()
