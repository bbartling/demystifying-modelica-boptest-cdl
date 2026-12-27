"""Ensure OpenModelica co-simulation FMUs ship CVODE integration flags."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path

CVODE_FLAGS = {"s": "cvode", "nls": "homotopy"}


def ensure_cvode_flags(fmu_path: Path, *, prefix: str = "Stage06_EdgeFMU") -> None:
    entry = f"resources/{prefix}_flags.json"
    payload = (json.dumps(CVODE_FLAGS, indent=2) + "\n").encode("utf-8")
    with zipfile.ZipFile(fmu_path, "a") as archive:
        if entry in archive.namelist():
            current = archive.read(entry)
            if current.strip() == payload.strip():
                return
            # Replace: copy to temp archive pattern — rewrite whole zip is heavy; overwrite via ZipFile doesn't support.
        # Always write; duplicate entries are avoided by checking first.
    # Zip append may duplicate if we need replace — delete and add via read all
    with zipfile.ZipFile(fmu_path, "r") as archive:
        names = archive.namelist()
        if entry in names and archive.read(entry).strip() == payload.strip():
            return
        blobs = {name: archive.read(name) for name in names if name != entry}
    with zipfile.ZipFile(fmu_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in blobs.items():
            archive.writestr(name, data)
        archive.writestr(entry, payload)