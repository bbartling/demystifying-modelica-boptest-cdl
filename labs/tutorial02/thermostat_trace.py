"""Record the reference trace of the Lesson 2 thermostat by running the compiled CDL FMU.

  python labs/tutorial02/export_fmu.py          # needs OpenModelica and Buildings 13.0.1
  python labs/tutorial02/thermostat_trace.py    # writes models/thermostat_trace.json

Every other copy of the thermostat (generated JavaScript, NF hook, Python ports) is tested against this file.
Only the FMU can write it: a Python substitute is not an FMU run. The file stores hashes of the model and the
graph source, so tests fail when either changes and the FMU has not been run again.
"""
from __future__ import annotations

import hashlib
import json
from contextlib import closing
from pathlib import Path

HERE = Path(__file__).resolve().parent
TRACE = HERE / "models" / "thermostat_trace.json"
MODEL = HERE / "models" / "HeatingThermostat.mo"
GRAPH_SOURCE = HERE.parent / "tutorial04" / "graph_pipeline" / "fixtures" / "HeatingThermostat.cdl.json"

# Each case starts from a reset controller: (heating setpoint, cooling setpoint, room temperature) in degC.
# Points sit 0.01 K beside a band edge. Exactly on the edge the kelvin round-off decides, so that is not a reference.
CASES = {
    "heating_edges": [(21, 24, t) for t in (22.0, 21.0, 20.51, 20.49, 20.51, 21.0, 21.49, 21.51, 21.49, 20.51, 20.49)],
    "cooling_edges": [(21, 24, t) for t in (23.0, 24.0, 24.49, 24.51, 24.49, 24.0, 23.51, 23.49, 23.51, 24.49, 24.51)],
    "reversals_inside_band": [(21, 24, t) for t in (20.4, 20.9, 21.3, 20.8, 21.4, 21.6, 21.2, 20.7, 21.1, 20.6)],
    "setpoint_changes": [(21, 24, 20.8), (21.4, 24, 20.8), (21, 24, 20.8), (20.2, 24, 20.8), (21, 24, 20.8),
                         (18, 20.2, 20.8), (18, 21.2, 20.8), (18, 21.4, 20.8)],
    "after_reset": [(21, 24, 21.0), (21, 24, 24.0)],
    "zone_a": [(21, 24, t) for t in (20.0, 21.0, 22.0, 21.0, 20.0)],
    "zone_b": [(20, 23, t) for t in (24.0, 23.0, 19.0, 20.0, 21.0)],
}
INTERLEAVED = [["zone_a", "zone_b"]]  # run these controllers step by step next to each other


def sha256(path: Path) -> str:
    """Hash with LF line ends, so Windows and Linux checkouts agree."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def record() -> dict:
    import sys
    sys.path.insert(0, str(HERE.parent / "tutorial03"))
    from run_cosim import FMU_PATH, make_controller

    partners = {name: group for group in INTERLEAVED for name in group}
    cases, description = {}, None
    for name in CASES:
        if name in cases:
            continue
        group = partners.get(name, [name])
        controllers = [make_controller(FMU_PATH, dt=600, mode="fmu")[0] for _ in group]
        rows = {n: [] for n in group}
        for step in range(max(len(CASES[n]) for n in group)):
            for n, controller in zip(group, controllers):
                heat, cool, room = CASES[n][step]
                heating, cooling = controller.advance(heat, cool, room)
                rows[n].append([heat, cool, room, bool(heating), bool(cooling)])
        description = controllers[0].description
        for controller in controllers:
            with closing(controller):
                pass
        cases.update(rows)
    return {
        "columns": ["heat_sp_c", "cool_sp_c", "room_c", "heating", "cooling"],
        "recorded_with": "compiled CDL FMU (FMI 2.0 co-simulation, FMPy, 600 s steps, inputs in kelvin)",
        "revisions": {
            "model": sha256(MODEL), "graph_source": sha256(GRAPH_SOURCE), "fmu_guid": description.guid,
            "fmu_generator": description.generationTool, "buildings": "13.0.1",
        },
        "interleaved": INTERLEAVED,
        "cases": cases,
    }


def main() -> int:
    trace = record()
    lines = json.dumps({**trace, "cases": 0}, indent=2).replace('"cases": 0', '"cases": {\n' + ",\n".join(
        f'    "{name}": [\n' + ",\n".join("      " + json.dumps(row) for row in rows) + "\n    ]"
        for name, rows in trace["cases"].items()) + "\n  }")
    TRACE.write_text(lines + "\n", encoding="utf-8", newline="\n")
    print(f"PASS: {sum(map(len, trace['cases'].values()))} FMU steps in {len(trace['cases'])} cases written to {TRACE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
