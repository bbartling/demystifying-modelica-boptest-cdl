"""Prepare an offline model review folder without activating or modifying a twin."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

HOUSE = Path(__file__).resolve().parents[1] / "model" / "house.idf"

CHECKLIST = """# Agent review notes

This folder is an offline intake. No simulation, publication or field writes were performed.

## Model and provenance

- [ ] Confirm model ownership, version, location and weather file.
- [ ] Verify the IDF with the intended EnergyPlus version and run an isolated smoke test.
- [ ] Record the source and scope of calibration evidence. A supplied IDF is not proof of calibration.
- [ ] Compare time-aligned bills and independent validation data. Record fuel, interval and weather assumptions.

## Point mapping and controls

- [ ] Inventory zones, equipment, sensors and actuators with stable identifiers.
- [ ] Map simulator points to device identifiers, units, direction and quality. Leave unknown bindings unbound.
- [ ] Resolve required EnergyPlus handles and verify actuator availability for this model.
- [ ] Review geometry and schematic against the model revision.
- [ ] Test control release, conflicts and stale inputs in simulation.
- [ ] Establish independent field authorization and local interlocks before any device writes.

## Publication

- [ ] Review the model diff, test evidence and rollback plan with the owner.
- [ ] Use the supported model workflow only after verifying compatibility. The live worker currently has house-specific bindings.
"""


def prepare(out: Path, idf: Path | None = None, new: bool = False) -> Path:
    if (idf is None) == (not new):
        raise ValueError("choose exactly one of --idf or --new")
    source = HOUSE if new else idf
    content = source.read_bytes()
    if not content.strip():
        raise ValueError("IDF is empty")
    record = {
        "schema_version": 1,
        "model": {"file": "candidate.idf", "sha256": hashlib.sha256(content).hexdigest(),
                  "source": "bundled_house_seed" if new else "provided_idf"},
        "calibration": {"status": "uncalibrated" if new else "unverified",
                        "evidence": []},
        "readiness": {"status": "offline_review", "mapping": "pending",
                      "weather": "pending", "simulation": "not_run",
                      "validation": "pending", "field_writes": "disabled"},
    }
    # mkdir without exist_ok protects existing folders, including empty ones.
    out.mkdir(parents=True, exist_ok=False)
    (out / "candidate.idf").write_bytes(content)
    (out / "project.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    (out / "AGENT_NOTES.md").write_text(CHECKLIST, encoding="utf-8")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--idf", type=Path, help="existing IDF candidate, copied byte for byte")
    source.add_argument("--new", action="store_true", help="copy the bundled house as an uncalibrated editable seed")
    parser.add_argument("--out", required=True, type=Path, help="new output directory")
    args = parser.parse_args()
    try:
        print(prepare(args.out, args.idf, args.new))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"intake failed: {exc}\n")


if __name__ == "__main__":
    main()
