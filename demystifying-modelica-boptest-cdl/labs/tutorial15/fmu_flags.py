"""FMU integration flags — Euler co-simulation for cross-platform stability (incl. Windows 1.26.3)."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

EULER_FLAGS = {"s": "euler"}


def ensure_euler_flags(fmu_path: Path, *, prefix: str = "Stage06_EdgeFMU") -> None:
    entry = f"resources/{prefix}_flags.json"
    payload = (json.dumps(EULER_FLAGS, indent=2) + "\n").encode("utf-8")
    with zipfile.ZipFile(fmu_path, "r") as archive:
        names = archive.namelist()
        if entry in names and archive.read(entry).strip() == payload.strip():
            return
        blobs = {name: archive.read(name) for name in names if name != entry}
    with zipfile.ZipFile(fmu_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in blobs.items():
            archive.writestr(name, data)
        archive.writestr(entry, payload)