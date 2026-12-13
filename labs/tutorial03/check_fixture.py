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


def compare(mo_text: str, doc: dict) -> list[str]:
    """Return a list of human-readable mismatch messages (empty = ok)."""
    problems: list[str] = []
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
