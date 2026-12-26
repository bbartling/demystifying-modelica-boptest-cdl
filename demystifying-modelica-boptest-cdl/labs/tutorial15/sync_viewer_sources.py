"""Copy Lesson 15 MixedAir sources into energyplus-twin/data/sources for the Models tab."""
from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[2]
TWIN_SOURCES = REPO / "energyplus-twin" / "data" / "sources"
PLANT = ROOT / "LittleHouse" / "Stage06_Plant.mo"
DATA = ROOT / "LittleHouse" / "Data.mo"


def main() -> None:
    if not PLANT.is_file():
        raise SystemExit(f"Missing {PLANT} (run derive_parameters.py first)")
    TWIN_SOURCES.mkdir(parents=True, exist_ok=True)
    shutil.copy2(PLANT, TWIN_SOURCES / "Stage06_Plant.mo")
    if DATA.is_file():
        shutil.copy2(DATA, TWIN_SOURCES / "Data.mo")
    print(f"Synced {PLANT.name} (+ Data.mo) -> {TWIN_SOURCES}")


if __name__ == "__main__":
    main()