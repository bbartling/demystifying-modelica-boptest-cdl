"""Check that fixtures/HeatingThermostat.cdl.json matches HeatingThermostat.mo.

Parses instance declarations and connect() statements from the Modelica CDL
block and compares them to the hand-written fixture. This is a stand-in for
real modelica-json output; set MODELICA_JSON_CMD for the real translator.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIXTURE = ROOT / "fixtures" / "HeatingThermostat.cdl.json"
MO = ROOT.parent / "tutorial02" / "models" / "HeatingThermostat.mo"

# Short type leaf used in the fixture / graph mapping.
_TYPE_ALIASES = {
    "RealInput": "Buildings.Controls.OBC.CDL.Interfaces.RealInput",
    "BooleanOutput": "Buildings.Controls.OBC.CDL.Interfaces.BooleanOutput",
    "Subtract": "Buildings.Controls.OBC.CDL.Reals.Subtract",
    "Hysteresis": "Buildings.Controls.OBC.CDL.Reals.Hysteresis",
}


def parse_mo(mo_text: str) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """Return {instance_name: full_type} and list of (from, to) connections."""
    instances: dict[str, str] = {}
    # Declarations like: Buildings.Controls.OBC.CDL.Reals.Subtract errHea
    # (may be followed by '(', a string comment, or ';').
    decl = re.compile(
        r"(Buildings\.Controls\.OBC\.CDL\.(?:Interfaces|Reals)\.[A-Za-z0-9_]+)\s+"
        r"([A-Za-z_][A-Za-z0-9_]*)\b",
    )
    for match in decl.finditer(mo_text):
        instances[match.group(2)] = match.group(1)

    connections: list[tuple[str, str]] = []
    conn = re.compile(r"connect\(\s*([^,\s]+)\s*,\s*([^)\s]+)\s*\)\s*;")
    for match in conn.finditer(mo_text):
        connections.append((match.group(1), match.group(2)))
    return instances, connections


def fixture_instances(doc: dict) -> dict[str, str]:
    return {inst["name"]: inst["type"] for inst in doc.get("instances", [])}


def fixture_connections(doc: dict) -> list[tuple[str, str]]:
    return [(c["from"], c["to"]) for c in doc.get("connections", [])]


def parse_hysteresis_params(mo_text: str) -> dict[str, dict[str, float | bool]]:
    """Instance name → {uHigh, uLow, pre_y_start} from Hysteresis(...) declarations."""
    out: dict[str, dict[str, float | bool]] = {}
    pattern = re.compile(
        r"Buildings\.Controls\.OBC\.CDL\.Reals\.Hysteresis\s+"
        r"([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)",
        re.DOTALL,
    )
    for match in pattern.finditer(mo_text):
        name, body = match.group(1), match.group(2)
        params: dict[str, float | bool] = {}
        for key in ("uHigh", "uLow"):
            km = re.search(rf"{key}\s*=\s*([-+0-9.eE]+)", body)
            if km:
                params[key] = float(km.group(1))
        pm = re.search(r"pre_y_start\s*=\s*(true|false)", body, re.IGNORECASE)
        if pm:
            params["pre_y_start"] = pm.group(1).lower() == "true"
        out[name] = params
    return out


def compare(mo_text: str, doc: dict) -> list[str]:
    """Return a list of human-readable mismatch messages (empty = ok)."""
    problems: list[str] = []
    mo_text = re.sub(r"/\*.*?\*/|//[^\n]*", "", mo_text, flags=re.DOTALL)
    mo_inst, mo_conn = parse_mo(mo_text)
    fx_inst = fixture_instances(doc)
    fx_conn = fixture_connections(doc)

    if set(mo_inst) != set(fx_inst):
        problems.append(
            f"instance names differ: .mo={sorted(mo_inst)} fixture={sorted(fx_inst)}"
        )
    for name in sorted(set(mo_inst) & set(fx_inst)):
        if mo_inst[name] != fx_inst[name]:
            problems.append(
                f"{name}: .mo type {mo_inst[name]!r} != fixture {fx_inst[name]!r}"
            )

    if sorted(mo_conn) != sorted(fx_conn):
        problems.append(
            f"connections differ:\n  .mo={sorted(mo_conn)}\n  fixture={sorted(fx_conn)}"
        )

    if len(fx_inst) != len(doc.get("instances", [])):
        problems.append("fixture contains duplicate instance names")
    if len(set(fx_conn)) != len(fx_conn):
        problems.append("fixture contains duplicate connections")

    mo_hys = parse_hysteresis_params(mo_text)
    summary_params = None
    for inst in doc.get("instances", []):
        if inst.get("type", "").endswith("RealInput"):
            decl = re.search(rf"RealInput\s+{re.escape(inst['name'])}\s*\(([^)]*)\)", mo_text)
            if inst.get("unit") != "K" or not decl or not re.search(r'\bunit\s*=\s*"K"', decl[1]):
                problems.append(f"{inst['name']}: thermostat temperature inputs must be in K")
        if "Hysteresis" not in inst.get("type", ""):
            continue
        name = inst["name"]
        fx_params = inst.get("parameters") or {}
        mo_params = mo_hys.get(name)
        if mo_params is None:
            problems.append(f"{name}: fixture has Hysteresis params but .mo has no matching declaration")
            continue
        required = {"uHigh", "uLow", "pre_y_start"}
        if set(fx_params) != required:
            problems.append(
                f"{name}: fixture Hysteresis parameters must include exactly {sorted(required)}, got {sorted(fx_params)}"
            )
        for key in required:
            if key not in mo_params:
                problems.append(f"{name}: .mo missing {key}")
            elif fx_params.get(key) != mo_params[key] or (key == "pre_y_start" and type(fx_params.get(key)) is not bool):
                problems.append(
                    f"{name}.{key}: .mo={mo_params[key]!r} fixture={fx_params.get(key)!r}"
                )
        if summary_params is None and required.issubset(mo_params):
            summary_params = mo_params
    # The top-level summary is metadata only; ensure it does not contradict the
    # instance parameters that actually drive the graph.
    expected_summary = (
        {
            "uHigh_K": summary_params["uHigh"],
            "uLow_K": summary_params["uLow"],
            "pre_y_start": summary_params["pre_y_start"],
        }
        if summary_params is not None
        else None
    )
    if doc.get("parameters") != expected_summary:
        problems.append(
            f"top-level fixture parameters must summarize {expected_summary}, got {doc.get('parameters')}"
        )
    return problems


def main() -> int:
    if not MO.is_file():
        raise SystemExit(f"FAIL: missing {MO}")
    if not FIXTURE.is_file():
        raise SystemExit(f"FAIL: missing {FIXTURE}")
    mo_text = MO.read_text(encoding="utf-8")
    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    problems = compare(mo_text, doc)
    if problems:
        print("FAIL: fixture does not match HeatingThermostat.mo")
        for problem in problems:
            print(f"  - {problem}")
        print(
            "Update fixtures/HeatingThermostat.cdl.json or the .mo so they agree. "
            "This fixture is a stand-in; set MODELICA_JSON_CMD for real modelica-json."
        )
        return 1
    print(
        f"PASS: fixture matches {MO.as_posix().split('labs/')[-1]} "
        f"({len(fixture_instances(doc))} instances, {len(fixture_connections(doc))} connections)"
    )
    print(
        "NOTE: fixture is a stand-in for modelica-json; set MODELICA_JSON_CMD for the real translator"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
