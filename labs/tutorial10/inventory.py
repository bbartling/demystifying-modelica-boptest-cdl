"""Read stock EnergyPlus 26.1 examples. Each runtime scan gets its own process."""
import argparse
import csv
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODELS = {
    "HeatPump": "Single-speed heat pump with supplemental heat",
    "MultiSpeedHeatPump": "Multispeed heat pump",
    "RefBldgSmallOfficeNew2004_Chicago": "Packaged single-zone air loops (RTU study)",
    "5ZoneAirCooled": "VAV AHU, reheat, air-cooled plant",
    "RefBldgLargeOfficeNew2004_Chicago": "VAV AHUs and water-cooled plant",
    "CoolingTower_VariableSpeed": "Variable-speed tower and pumping",
}
FAMILIES = ("airloophvac", "airterminal:", "fan:", "coil:", "controller:",
            "pump:", "headeredpumps:", "chiller:", "boiler:", "coolingtower:",
            "zonecontrol:thermostat", "zonehvac:", "plantloop", "setpointmanager:")


def equipment(path):
    # Only for the six stock examples, not a general IDF parser.
    objects = re.sub(r"!.*", "", path.read_text(errors="replace")).split(";")
    for obj in objects:
        fields = [s.strip() for s in obj.split(",")]
        if len(fields) > 1 and fields[0].lower().startswith(FAMILIES):
            yield fields[0], fields[1]


def table(path, title, header, rows):
    def line(cells):
        return "| " + " | ".join(str(c).replace("|", "&#124;") for c in cells) + " |\n"
    with path.open("w", encoding="utf-8") as f:
        f.write(title + "\n\n" + line(header) + line(["---"] * len(header)))
        for row in rows:
            f.write(line(row))


def catalog(folder, target):
    rows = []
    for name in MODELS:
        objects = list(equipment(folder / (name + ".idf")))
        if not objects:
            raise ValueError(f"No equipment in {name}")
        for kind, count in sorted(Counter(k for k, _ in objects).items()):
            example = next(key for k, key in objects if k == kind)
            rows.append((name, kind, count, example))
    table(target, "# Equipment in EnergyPlus 26.1 examples\n\n"
          "Selected IDF object families only. Names are search keys, not proof of API access. "
          "See [the lab](README.md) for the runtime test.",
          ["Example", "Object", "Count", "First name"], rows)


def handles(ex, state):
    rows = []
    for p in ex.get_api_data(state):
        args = (p.name, p.type, p.key)
        if p.what == "Actuator":
            h = ex.get_actuator_handle(state, *args)
            access = "Write candidate"
        elif p.what == "OutputVariable":
            h = ex.get_variable_handle(state, p.name, p.key)
            access = "Read"
        elif p.what == "InternalVariable":
            h = ex.get_internal_variable_handle(state, p.name, p.key)
            access = "Read"
        elif p.what == "OutputMeter":
            h = ex.get_meter_handle(state, p.key)
            access = "Read"
        else:
            continue  # Plugin globals and trends are outside this exercise.
        rows.append((access if h >= 0 else "Unresolved", p.what, *args, p.unit, h))
    return sorted(set(rows))


def probe(ex, state, rows):
    # Disposable simulation only. No timestep elapses between write and release.
    for access, kind, name, control, key, unit, h in rows:
        if access != "Write candidate":
            continue
        pair = (name.lower(), control.lower())
        value = {("fan", "fan pressure rise"): 321.0,
                 ("pump", "pump mass flow rate"): 0.125}.get(pair)
        if value is None:
            continue
        try:
            ex.set_actuator_value(state, h, value)
            echo = ex.get_actuator_value(state, h)
        finally:
            ex.reset_actuator(state, h)
        if ex.api_error_flag(state) or not abs(echo - value) < 1e-6:
            raise RuntimeError(f"Probe failed for {key}: {value} -> {echo}")
        return f"{key} / {control} wrote and read back {echo} {unit}, then called reset."
    return "Skipped. No eligible fan or pump actuator."


def scan(root, model, out, test, weather=None):
    name = model.stem
    sys.path.insert(0, str(root))
    from pyenergyplus.api import EnergyPlusAPI
    api = EnergyPlusAPI()
    state = api.state_manager.new_state()
    ex, rt = api.exchange, api.runtime
    errors, rows = [], []
    note = "No writes requested."

    def collect(s):
        nonlocal note
        if rows or errors or not ex.api_data_fully_ready(s) or ex.warmup_flag(s):
            return
        try:
            rows.extend(handles(ex, s))
            if ex.api_error_flag(s) or not any(r[0] == "Write candidate" for r in rows):
                raise RuntimeError("Could not verify actuator handles")
            if test:
                note = probe(ex, s, rows)
        except Exception as error:
            errors.append(error)
            rt.stop_simulation(s)

    try:
        for variable in ("Zone Mean Air Temperature", "System Node Temperature",
                         "System Node Mass Flow Rate", "Fan Electricity Rate",
                         "Pump Electricity Rate"):
            ex.request_variable(state, variable, "*")
        rt.callback_end_zone_timestep_after_zone_reporting(state, collect)
        period = ["-w", str(weather.resolve())] if weather else ["-D"]
        rc = rt.run_energyplus(state, [*period, "-d", str(out), str(model)])
        if errors:
            raise errors[0]
        if rc or not rows:
            raise RuntimeError(f"Scan failed. Inspect {out / 'eplusout.err'}")
    finally:
        api.state_manager.delete_state(state)
    header = ["Access", "Kind", "Name", "Control", "Key", "Unit", "Run handle"]
    with (out / "points.csv").open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([header, *rows])
    table(out / "points.md", f"# {name}\n\n{note} No physical response tested.",
          header, rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(r"C:\EnergyPlusV26-1-0"))
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--static", action="store_true")
    parser.add_argument("--one", choices=MODELS)
    parser.add_argument("--idf", type=Path)
    parser.add_argument("--weather", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    if args.weather and not args.idf:
        parser.error("--weather requires --idf")
    if args.idf and (args.one or args.static or args.probe):
        parser.error("Custom IDFs are read-only. Use --idf and optionally --weather alone.")
    if args.one or args.idf:
        model = args.idf.resolve() if args.idf else root / "ExampleFiles" / (args.one + ".idf")
        if not model.is_file() or model.suffix.lower() != ".idf":
            parser.error(f"Missing IDF: {model}")
        folder = out / ("custom-" + model.stem if args.idf else args.one)
        folder.mkdir(exist_ok=True)
        for ext in ("md", "csv"):
            (folder / ("points." + ext)).unlink(missing_ok=True)
        scan(root, model, folder, args.probe, args.weather)
        return
    index = out / "README.md"
    index.unlink(missing_ok=True)
    catalog(root / "ExampleFiles", out / "equipment.md")
    if args.static:
        return
    summary = []
    failed = []
    for name, system in MODELS.items():
        cmd = [sys.executable, str(Path(__file__).resolve()), "--root", str(root), "--one", name]
        if args.probe:
            cmd.append("--probe")
        if subprocess.run(cmd).returncode:
            failed.append(name)
            summary.append((system, name, "FAILED", "-", "-"))
            continue
        with (out / name / "points.csv").open(encoding="utf-8") as f:
            counts = Counter(r["Access"] for r in csv.DictReader(f))
        summary.append((system, f"[{name}]({name}/points.md)", counts["Read"],
                        counts["Write candidate"], counts["Unresolved"]))
    table(index, "# EnergyPlus point inventory", ["System", "Example", "Read", "Write candidates", "Unresolved"], summary)
    print(index)
    if failed:
        raise SystemExit(f"Failed scans: {failed}")


if __name__ == "__main__":
    main()
