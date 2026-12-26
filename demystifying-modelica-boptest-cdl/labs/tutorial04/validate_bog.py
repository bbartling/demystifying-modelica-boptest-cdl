"""Validate HeatingThermostat.bog (pybog or fallback) without confusing link types."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

from bog_tools import count_bog_links

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
BOG = RESULTS / "HeatingThermostat.bog"
WIRE = RESULTS / "wire_sheet.json"
SOURCE = RESULTS / "bog_source.txt"


def main() -> int:
    if not BOG.is_file() or not WIRE.is_file():
        raise SystemExit("FAIL: missing .bog or wire_sheet.json")
    wire = json.loads(WIRE.read_text(encoding="utf-8"))
    cdl_types = {n.get("cdl") for n in wire.get("nodes", [])}
    if "CDL.Reals.Subtract" not in cdl_types or "CDL.Reals.Hysteresis" not in cdl_types:
        raise SystemExit("FAIL: wire sheet missing CDL Subtract/Hysteresis")

    source = SOURCE.read_text(encoding="utf-8").strip() if SOURCE.is_file() else "unknown"
    with zipfile.ZipFile(BOG) as archive:
        xml = archive.read("file.xml")

    n_links, link_kind = count_bog_links(xml)
    if source not in ("fallback", "pybog") or not n_links or f"({source})" not in link_kind:
        raise SystemExit(f"FAIL: .bog source={source!r}, found {n_links} links ({link_kind})")
    print(f".bog source={source!r}, {n_links} XML links ({link_kind})")

    if source == "pybog":
        try:
            from bog_builder.bog_inspect import assert_valid_bog
        except ImportError as exc:
            raise SystemExit(
                "FAIL: bog_source is pybog but pybog is not installed in this interpreter"
            ) from exc
        assert_valid_bog(BOG)
        print("PASS: assert_valid_bog accepted the pybog archive")
        # Graph semantic check already ran in verify_cxf; pybog uses b:Link not course edge names.
        return 0

    # Fallback: kitControl control:Link endpoints should match wire_sheet edges.
    import xml.etree.ElementTree as ET

    root = ET.fromstring(xml)
    wires = sorted((link.get("from"), link.get("to")) for link in root.findall(".//p[@t='control:Link']"))
    graph_edges = sorted((edge["from"], edge["to"]) for edge in wire["edges"])
    if not wires or wires != graph_edges:
        raise SystemExit("FAIL: fallback starter XML links differ from the wire sheet")
    print(f"PASS: fallback {len(wires)} control:Link entries match wire_sheet.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())