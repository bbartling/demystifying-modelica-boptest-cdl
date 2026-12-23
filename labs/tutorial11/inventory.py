"""Lesson 11: build POINTS_LIST.md, a BAS-style read/write points list, from stock EnergyPlus HVAC examples.
EnergyPlus runs all building and equipment physics. Python only lists API points and exercises
one actuator per system. Each probe reports separate facts (handle, echo, response, tracking, recovery);
a probe whose preconditions fail is "invalid", never "unchanged"."""
import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
POINTS_LIST = HERE / "POINTS_LIST.md"

HOLD_MIN = 60      # how long the command is held
BEFORE = 3         # intervals before the write, where both runs must be identical
SAME_BEFORE = 1e-6


@dataclass(frozen=True)
class Signal:
    """One measured quantity. tol is in its own units: how far apart two values may be and still count as equal."""
    name: str
    key: str
    units: str
    tol: float


@dataclass(frozen=True)
class Condition:
    """An operating condition the baseline run must meet during the hold, or the probe says nothing."""
    name: str
    key: str
    low: float
    high: float
    why: str


@dataclass(frozen=True)
class Probe:
    system: str
    actuator: tuple            # component type, control type, key
    value: float
    units: str
    echo_tol: float
    day: tuple                 # month, day of the design day
    start_hour: int
    response: Signal           # an independent measurement that should move
    target: Signal | None      # the commanded quantity itself, if EnergyPlus reports it
    settle_min: int            # ignored after the write, before response and tracking are judged
    recover_min: int = 120     # how long the run is watched after the release
    conditions: tuple = ()
    note: str = ""


MODELS = {
    "HeatPump": Probe(
        "Single-speed air-to-air heat pump", ("Outdoor Air Controller", "Air Mass Flow Rate", "OA CONTROLLER 1"),
        0.05, "kg/s", 1e-6, (1, 21), 2,
        Signal("Heating Coil Heating Rate", "HEAT PUMP DX SUPP HEATING COIL 1", "W", 100.0),
        Signal("Air System Outdoor Air Mass Flow Rate", "TYPICAL TERMINAL REHEAT 1", "kg/s", 0.001), 10),
    "MultiSpeedHeatPump": Probe(
        "Multispeed heat pump", ("Coil Speed Control", "Unitary System DX Coil Speed Value", "DXAC HEAT PUMP 1"),
        2.0, "speed level", 1e-6, (7, 21), 14,
        Signal("Cooling Coil NaturalGas Rate", "HEAT PUMP ACDXCOIL 1", "W", 100.0),  # gas-engine compressor
        Signal("Unitary System DX Coil Speed Level", "DXAC HEAT PUMP 1", "speed level", 0.01), 10, 240,
        (Condition("Unitary System Total Cooling Rate", "DXAC HEAT PUMP 1", 1000.0, math.inf, "the compressor must be cooling"),),
        "Stage 2 replaces stage 4, so the room warms while it is held"),
    "RefBldgSmallOfficeNew2004_Chicago": Probe(
        "Small office, packaged single-zone RTUs", ("Fan", "Fan Pressure Rise", "PSZ-AC:1_FAN"),
        100.0, "Pa", 1e-6, (1, 21), 10,
        Signal("Fan Electricity Rate", "PSZ-AC:1_FAN", "W", 10.0), None, 15),
    "5ZoneAirCooled": Probe(
        "VAV AHU with reheat, air-cooled chiller, boiler", ("Fan", "Fan Pressure Rise", "SUPPLY FAN 1"),
        100.0, "Pa", 1e-6, (1, 21), 10,
        Signal("Fan Electricity Rate", "SUPPLY FAN 1", "W", 10.0), None, 15),
    "RefBldgLargeOfficeNew2004_Chicago": Probe(
        "Large office, VAV AHUs, chillers, boiler, cooling tower", ("Pump", "Pump Mass Flow Rate", "HEATSYS1 PUMP"),
        5.0, "kg/s", 1e-6, (1, 21), 10,
        Signal("Pump Electricity Rate", "HEATSYS1 PUMP", "W", 100.0),
        Signal("Pump Mass Flow Rate", "HEATSYS1 PUMP", "kg/s", 0.05), 10, 240,
        note="The building cools during the hold and needs extra heat afterwards"),
    "CoolingTower_VariableSpeed": Probe(
        "Variable-speed cooling tower and condenser pump", ("Pump", "Pump Mass Flow Rate", "COND CIRC PUMP"),
        1.0, "kg/s", 1e-6, (7, 21), 14,
        Signal("Pump Electricity Rate", "COND CIRC PUMP", "W", 5.0),
        Signal("Pump Mass Flow Rate", "COND CIRC PUMP", "kg/s", 0.01), 10),
}

HVAC = "HVAC Equipment & Supervisory Control"
SCHEDULES = "Schedules"
NODES = "System Node Setpoints"
OTHER = "Building / Weather / Surface / Other"
CATEGORIES = (HVAC, SCHEDULES, NODES, OTHER)
HVAC_COMPONENTS = ("fan", "pump", "coil", "airloophvac", "airterminal:", "unitary hvac",
                   "outdoor air controller", "zone temperature control", "zone humidity control",
                   "plant loop overall", "supply side", "demand side", "plant component")
FLAGS = ("discovered", "handle_resolved", "command_echoed", "response_observed", "target_tracked", "recovery_observed")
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
FACILITY = "Electricity:Facility"
# In these versions meter index 0 gets handle -1. confirm_meter_zero() still checks the readings on every scan.
METER_ZERO_VERSIONS = ("26.1",)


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
        else:
            continue
        rows.append((access if h >= 0 else "?", p.what, p.name, p.type, p.key, p.unit))
    return sorted(set(rows))


def reported_meter(mtr_text, name=FACILITY):
    """Timestep values of one meter from eplusout.mtr, which EnergyPlus writes without using the Python API."""
    code, values = None, []
    header, _, data = mtr_text.partition("End of Data Dictionary")
    for line in header.splitlines():
        part = line.split(",")
        if len(part) >= 3 and part[2].startswith(name + " ") and "!TimeStep" in line:
            code = part[0]
    for line in data.splitlines():
        part = line.split(",")
        if code is not None and part[0] == code:
            values.append(float(part[1]))
    return values


def confirm_meter_zero(rows, ver, first_meter, api_values, reported):
    """Count Electricity:Facility as readable only if handle 0 gave exactly what EnergyPlus reported itself."""
    same = (len(api_values) == len(reported) > 0
            and all(math.isfinite(a) and math.isclose(a, b, rel_tol=1e-6, abs_tol=1.0)
                    for a, b in zip(api_values, reported)))
    ok = ver.startswith(METER_ZERO_VERSIONS) and first_meter == FACILITY and same
    return [("R", *r[1:]) if ok and r[:2] == ("?", "OutputMeter") and r[4] == FACILITY else r for r in rows]


def run_model(root, idf, out, begin=None, end=None, request=()):
    """Run EnergyPlus once. Returns (exit code, errors). No exception crosses the C callback boundary."""
    sys.path.insert(0, str(root))
    from pyenergyplus.api import EnergyPlusAPI
    api = EnergyPlusAPI()
    state = api.state_manager.new_state()
    ex, rt = api.exchange, api.runtime
    errors = []

    def guard(step):
        def callback(s):
            if errors:
                return
            try:
                step(ex, s)
            except Exception as exc:
                errors.append(f"{type(exc).__name__}: {exc}")
                rt.stop_simulation(s)
        return callback

    try:
        for name, key in request:
            ex.request_variable(state, name, key)
        if begin:
            rt.callback_begin_zone_timestep_before_init_heat_balance(state, guard(begin))
        if end:
            rt.callback_end_zone_timestep_after_zone_reporting(state, guard(end))
        code = rt.run_energyplus(state, ["-D", "-d", str(out), str(idf)])
    finally:
        api.state_manager.delete_state(state)
    return code, errors


def scan(root, name, work):
    rows, first, readings = [], [], []

    def collect(ex, s):
        if not ex.api_data_fully_ready(s) or ex.warmup_flag(s):
            return
        if not rows:
            rows.extend(discover(ex, s))
            first.extend([p.key for p in ex.get_api_data(s) if p.what == "OutputMeter"][:1])
        if first == [FACILITY]:
            readings.append(ex.get_meter_value(s, 0))

    idf = work / "scan.idf"
    source = (root / "ExampleFiles" / (name + ".idf")).read_text(encoding="utf-8", errors="replace")
    idf.write_text(source + f"\n  Output:Meter,{FACILITY},Timestep;\n", encoding="utf-8")
    code, errors = run_model(root, idf, work, end=collect, request=[(p, "*") for p in READ_POINTS])
    if code or errors or not rows:
        raise RuntimeError(f"Scan failed for {name}: exit {code}, {errors}; see {work}")
    reported = reported_meter((work / "eplusout.mtr").read_text(encoding="utf-8", errors="replace"))
    return confirm_meter_zero(rows, version(root), first[0] if first else "", readings, reported)


def signals(spec):
    """Label -> (variable, key) for everything one probe reads."""
    out = {"response": (spec.response.name, spec.response.key)}
    if spec.target:
        out["target"] = (spec.target.name, spec.target.key)
    out.update({f"condition{i}": (c.name, c.key) for i, c in enumerate(spec.conditions)})
    return out


def record(root, name, work, write):
    """One design-day run. Returns raw evidence; evaluate() judges it."""
    spec, wanted = MODELS[name], signals(MODELS[name])
    log = {"code": None, "errors": [], "discovered": False, "handles": {}, "before": None, "echoes": [],
           "after": None, "steps_per_hour": None, "intervals": []}

    def active(ex, s):
        return (ex.api_data_fully_ready(s) and not ex.warmup_flag(s) and ex.kind_of_sim(s) == 1
                and (ex.month(s), ex.day_of_month(s)) == spec.day)

    def setup(ex, s):
        if log["handles"]:
            return
        log["discovered"] = any(p.what == "Actuator" and (p.name, p.type, p.key) == spec.actuator
                                for p in ex.get_api_data(s))
        log["steps_per_hour"] = ex.num_time_steps_in_hour(s)
        log["handles"] = {label: ex.get_variable_handle(s, *pair) for label, pair in wanted.items()}
        log["handles"]["actuator"] = ex.get_actuator_handle(s, *spec.actuator)
        missing = [label for label, h in log["handles"].items() if h < 0]
        if missing:
            raise LookupError("no handle for " + ", ".join(missing))

    def no_api_error(ex, s, what):
        if ex.api_error_flag(s):
            raise RuntimeError(f"EnergyPlus API error flag set by {what}")

    def begin(ex, s):  # actuator writes take effect for the coming zone timestep
        if not active(ex, s):
            return
        setup(ex, s)
        if not write:
            return
        n = ex.num_time_steps_in_hour(s)
        k = len(log["intervals"]) - spec.start_hour * n  # intervals since the write
        hold, h = HOLD_MIN * n // 60, log["handles"]["actuator"]
        if k == 0:
            log["before"] = ex.get_actuator_value(s, h)
        if 0 <= k < hold:
            ex.set_actuator_value(s, h, spec.value)
        elif k == hold:
            ex.reset_actuator(s, h)
            log["after"] = ex.get_actuator_value(s, h)
        no_api_error(ex, s, "a write")

    def end(ex, s):
        if not active(ex, s):
            return
        setup(ex, s)
        n = ex.num_time_steps_in_hour(s)
        k = len(log["intervals"]) - spec.start_hour * n
        if write and 0 <= k < HOLD_MIN * n // 60:
            log["echoes"].append(ex.get_actuator_value(s, log["handles"]["actuator"]))
        values = {label: ex.get_variable_value(s, log["handles"][label]) for label in wanted}
        no_api_error(ex, s, "a read")
        log["intervals"].append({"id": [ex.month(s), ex.day_of_month(s), ex.hour(s), ex.zone_time_step_number(s)],
                                 "values": values})

    log["code"], log["errors"] = run_model(root, root / "ExampleFiles" / (name + ".idf"), work, begin, end,
                                           wanted.values())
    return log


def evaluate(spec, base, test):
    """Judge two runs. Six independent flags: True, False, or None when that question was not answered."""
    flags = dict.fromkeys(FLAGS)
    flags["discovered"] = bool(test["discovered"])
    flags["handle_resolved"] = bool(test["handles"]) and all(h >= 0 for h in test["handles"].values())
    result = {"status": "invalid", "reasons": [], "flags": flags, "before": test["before"], "after": test["after"]}
    why = result["reasons"]
    for tag, run in (("baseline", base), ("override", test)):
        if run["code"] != 0:
            why.append(f"{tag} run: EnergyPlus exit code {run['code']}")
        why.extend(f"{tag} run: {e}" for e in run["errors"])
    if not flags["discovered"]:
        why.append("actuator is not in the API list")
    if not flags["handle_resolved"]:
        why.append("a handle was not resolved")
    n = test["steps_per_hour"]
    if why or not n:
        return result
    start, hold = spec.start_hour * n, HOLD_MIN * n // 60
    settle, stop = math.ceil(spec.settle_min * n / 60), start + hold + spec.recover_min * n // 60
    echoes = test["echoes"]
    result["echo"] = echoes[-1] if echoes else None
    flags["command_echoed"] = (len(echoes) == hold
                               and all(math.isfinite(e) and abs(e - spec.value) <= spec.echo_tol for e in echoes))
    if not flags["command_echoed"]:
        why.append(f"command was not echoed within {spec.echo_tol:g} {spec.units} on all {hold} held intervals")
    for tag, run in (("baseline", base), ("override", test)):
        if len(run["intervals"]) != 24 * n:
            why.append(f"{tag} run: {len(run['intervals'])} of {24 * n} design-day intervals")
    if why:
        return result
    if [r["id"] for r in base["intervals"]] != [r["id"] for r in test["intervals"]]:
        why.append("the two runs do not cover the same intervals")
    window = range(start - BEFORE, stop)
    get = lambda run, label: {i: run["intervals"][i]["values"][label] for i in window}
    for tag, run in (("baseline", base), ("override", test)):
        bad = [label for label in signals(spec) if not all(map(math.isfinite, get(run, label).values()))]
        if bad:
            why.append(f"{tag} run: not a finite number: {', '.join(bad)}")
    if why:
        return result
    for label in signals(spec):
        b, t = get(base, label), get(test, label)
        if any(abs(b[i] - t[i]) > SAME_BEFORE * max(1.0, abs(b[i])) for i in range(start - BEFORE, start)):
            why.append(f"the runs already differ before the write: {label}")
    for i, c in enumerate(spec.conditions):
        got = [get(base, f"condition{i}")[k] for k in range(start, start + hold)]
        if not all(c.low <= x <= c.high for x in got):
            why.append(f"{c.why}: {c.name} was {fmt(min(got))} to {fmt(max(got))}, needs {c.low:g} to {c.high:g}")
    if why:
        return result

    held = range(start + settle, start + hold)
    b, t = get(base, "response"), get(test, "response")
    mean = lambda xs, idx: sum(xs[i] for i in idx) / len(idx)
    result["response"] = {"base": mean(b, held), "test": mean(t, held)}
    flags["response_observed"] = abs(result["response"]["test"] - result["response"]["base"]) > spec.response.tol
    if spec.target:
        got = [get(test, "target")[i] for i in held]
        result["target"] = {"min": min(got), "max": max(got)}
        flags["target_tracked"] = all(abs(x - spec.value) <= spec.target.tol for x in got)
    if flags["response_observed"] or flags["target_tracked"]:
        tols = {"response": spec.response.tol, **({"target": spec.target.tol} if spec.target else {})}
        close = [all(abs(get(test, s)[i] - get(base, s)[i]) <= tol for s, tol in tols.items())
                 for i in range(start + hold, stop)]
        back = next((i for i in range(len(close)) if all(close[i:])), None)
        # At least 30 minutes at baseline: one matching interval could be two curves crossing.
        flags["recovery_observed"] = back is not None and len(close) - back >= n // 2
        result["recovery_min"] = (back + 1) * 60 // n if flags["recovery_observed"] else None
    result["status"] = "valid"
    return result


def probe(root, name, work):
    base, test = record(root, name, work / "baseline", False), record(root, name, work / "override", True)
    return evaluate(MODELS[name], base, test)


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


def mark(flag):
    return {True: "yes", False: "no", None: "not judged"}[flag]


def probe_rows(probes):
    """Two tables: what was commanded and judged, and the numbers behind it."""
    verdicts, numbers = [], []
    for name, p in probes.items():
        spec = MODELS[name]
        verdicts.append((f"`{name}`", " / ".join(spec.actuator[:2]), spec.actuator[2], f"{fmt(spec.value)} {spec.units}",
                         *(mark(p["flags"][f]) if f != "target_tracked" or spec.target or p["status"] == "invalid"
                           else "not reported" for f in FLAGS), p["status"]))
        r, t = p.get("response"), p.get("target")
        minutes = p.get("recovery_min")
        numbers.append((
            f"`{name}`", f"{spec.day[0]:02d}/{spec.day[1]:02d} {spec.start_hour:02d}:00",
            f"{fmt(p['before'])} / {fmt(p.get('echo'))} / {fmt(p['after'])}",
            f"{fmt(t['min'])} to {fmt(t['max'])} (±{spec.target.tol:g} {spec.target.units})" if t else "-",
            f"{spec.response.name} ({spec.response.key})",
            f"{fmt(r['base'])} / {fmt(r['test'])} (±{spec.response.tol:g} {spec.response.units})" if r else "-",
            f"{minutes} min" if minutes else f"not within {spec.recover_min} min" if p["flags"]["recovery_observed"] is False
            else "-", "; ".join(p["reasons"]) or spec.note or "-"))
    return verdicts, numbers


def points_list(results, probes, ver):
    out = ["# Lesson 11 · EnergyPlus BAS points list", "",
           f"Generated by [`inventory.py`](inventory.py) on **EnergyPlus {ver}** from the stock example IDFs "
           "(design days). EnergyPlus computes every heat balance and equipment model; Python only lists points "
           "and exercises actuators through `get_actuator_handle`, `set_actuator_value`, `get_actuator_value` "
           "and `reset_actuator`.", "",
           "Regenerate (output goes to `labs/tutorial11/POINTS_LIST.md`):", "",
           "~~~bash",
           "python labs/tutorial11/inventory.py --root /path/to/EnergyPlus-26-1-0      # Linux",
           "~~~", "", "~~~powershell",
           ".\\.venv\\Scripts\\python.exe labs\\tutorial11\\inventory.py --root C:\\EnergyPlusV26-1-0   # Windows",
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
        summary.append((MODELS[name].system, f"`{name}`", reads["OutputVariable"], reads["InternalVariable"],
                        reads["OutputMeter"], *(cats[c] for c in CATEGORIES), sum(1 for r in rows if r[0] == "?")))
    out += [md_table(["System", "Example", "Output vars", "Internal vars", "Meters", "HVAC writable",
                      "Schedules", "Node setpoints", "Bldg/weather/other", "Unresolved"], summary), ""]
    out += ["`Electricity:Facility` is meter index 0, and `get_meter_handle` returns -1 for it in EnergyPlus "
            f"{' and '.join(METER_ZERO_VERSIONS)}. The script reads handle 0 instead, but counts the meter as a read "
            "point only if every reading in the scan equals the value EnergyPlus wrote itself to `eplusout.mtr`. In any "
            "other version the meter stays unresolved until someone checks it.", ""]
    out += ["## Live actuator probe", "",
            f"Each example runs its design day twice. The baseline run writes nothing. The override run writes the value "
            f"at the start hour, holds it for {HOLD_MIN} minutes, calls `reset_actuator` and watches at least two more "
            "hours. The columns are separate questions; one yes does not imply the next.", "",
            "| Column | Question |", "|---|---|",
            "| Discovered | Is the actuator in the API list? |",
            "| Handle | Did EnergyPlus give a handle for it and for every sensor? |",
            "| Echoed | Did the written value read back on every held interval? This is not equipment feedback. |",
            "| Response | Did an independent measurement move by more than its tolerance? |",
            "| Tracked | Did the commanded quantity itself reach the value? |",
            "| Recovered | After the release, did the sensors return to the baseline run and stay there? |", "",
            "A probe is **invalid** when a run fails, intervals are missing or differ, a value is not finite, the command is "
            "not echoed or the operating conditions are wrong. An invalid probe says nothing about the equipment.", ""]
    verdicts, numbers = probe_rows(probes)
    out += [md_table(["Example", "Actuator", "Key", "Command", "Discovered", "Handle", "Echoed", "Response", "Tracked",
                      "Recovered", "Probe"], verdicts), "",
            "Numbers behind the table. Response values are means over the hold after the settling time; tracking uses "
            "the lowest and highest single interval, because a mean can hide a miss. `get_actuator_value` returned the "
            "last column of the readback triple straight after the reset, so it is not proof of a release.", "",
            md_table(["Example", "Start", "Readback: before / held / after reset", "Commanded quantity", "Response sensor",
                      "Response: baseline / override", "Recovered after", "Notes"], numbers), ""]
    for name, rows_ in results.items():
        out += [f"## {MODELS[name].system} (`{name}`)", "", "### Writable HVAC points", ""]
        hvac = [g for g in group(rows_, "W") if category(g[0], g[1]) == HVAC]
        out += [md_table(["Component", "Control type", "Units", "Count", "Example key", "R/W"],
                         [(c, t, u, n, k, "W") for c, t, u, n, k in hvac]), ""]
        others = Counter(category(r[2], r[3]) for r in rows_ if r[0] == "W")
        out += [f"Other writable points: {others[SCHEDULES]} schedule, {others[NODES]} system node setpoint, "
                f"{others[OTHER]} building/weather/surface/other.", "", "### Representative read points", ""]
        if name == "5ZoneAirCooled":
            out += ["Leaving air temperature of a VAV box is `System Node Temperature` at the zone inlet node, for example "
                    "`SPACE1-1 IN NODE`. [`vav_reheat.py`](vav_reheat.py) drives this box; see [VAV_REHEAT.md](VAV_REHEAT.md).", ""]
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
    invalid = [name for name, p in probes.items() if p["status"] != "valid"]
    if invalid:
        raise SystemExit("FAIL: invalid probes: " + ", ".join(invalid))


if __name__ == "__main__":
    main()
