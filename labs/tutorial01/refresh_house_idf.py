"""Rebuild and patch the Lesson 01 house IDF when heat-pump sources are newer."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
HOUSE_IDF = ROOT / "openstudio" / "house" / "house.idf"
STALE_SOURCES = (
    LABS / "heat_pump_idf.py",
    ROOT / "patch_heat_pump.py",
    ROOT / "build_model.py",
)


def house_idf_is_stale() -> bool:
    if not HOUSE_IDF.is_file():
        return True
    house_mtime = HOUSE_IDF.stat().st_mtime_ns
    return any(path.is_file() and path.stat().st_mtime_ns > house_mtime for path in STALE_SOURCES)


def refresh_house_idf() -> Path:
    from paths import epw_path, find_openstudio  # noqa: E402
    from patch_heat_pump import patch_idf_path  # noqa: E402

    out = ROOT / "openstudio" / "house"
    cli, epw = find_openstudio(), epw_path()
    subprocess.run(
        [str(cli), "execute_python_script", "build_model.py", "house", str(epw), str(out)],
        cwd=ROOT,
        check=True,
    )
    patch_idf_path(HOUSE_IDF)
    return HOUSE_IDF


def ensure_house_idf_fresh() -> Path:
    if house_idf_is_stale():
        return refresh_house_idf()
    return HOUSE_IDF


if __name__ == "__main__":
    path = ensure_house_idf_fresh()
    print(f"House IDF ready: {path}")