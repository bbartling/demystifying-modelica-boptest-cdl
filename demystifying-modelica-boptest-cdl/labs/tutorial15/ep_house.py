"""Lesson 1 house IDF for EnergyPlus (attic, south window, north door, PTHP)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
LESSON01 = LABS / "tutorial01"
RESULTS = ROOT / "results" / "ep_house"


def _openstudio_exe() -> Path:
    sys.path.insert(0, str(LESSON01))
    from paths import find_openstudio  # noqa: WPS433

    return find_openstudio()


def _epw() -> Path:
    sys.path.insert(0, str(LABS / "tutorial00"))
    from run_energyplus import find_install, find_weather  # noqa: WPS433

    eplus, _ = find_install()
    return find_weather(eplus)


def build_variant(variant: str, *, days: int = 3) -> Path:
    """variant: 'house' | 'freefloat' (Lesson 01 build_model.py)."""
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / variant
    out.mkdir(parents=True, exist_ok=True)
    idf = out / f"{variant}.idf"
    if idf.is_file() and idf.stat().st_size > 1000:
        return idf
    osm_script = LESSON01 / "build_model.py"
    if not osm_script.is_file():
        raise FileNotFoundError(f"Missing {osm_script}")
    omc = _openstudio_exe()
    epw = _epw()
    args = [str(omc), "execute_python_script", str(osm_script), variant, str(epw), str(out)]
    if variant == "freefloat":
        args.append(str(days))
    subprocess.run(args, check=True, cwd=LESSON01)
    if not idf.is_file():
        raise RuntimeError(f"OpenStudio did not create {idf}")
    sys.path.insert(0, str(LESSON01))
    from patch_heat_pump import patch_idf_path  # noqa: WPS433

    patch_idf_path(idf)
    return idf


def house_idf() -> Path:
    return build_variant("house")


def freefloat_idf(*, days: int = 3) -> Path:
    return build_variant("freefloat", days=days)


def read_geometry_meta() -> dict:
    """Geometry summary aligned with Lesson 01 (metres, RSI from house.json)."""
    house = json.loads((LABS / "house.json").read_text(encoding="utf-8"))
    length = float(house["length_m"])
    width = float(house["width_m"])
    height = float(house["height_m"])
    win = house["window"]
    door = house["door"]
    wall_south = length * height
    wall_north = length * height
    wall_east = width * height
    wall_west = width * height
    window_area = float(win["width_m"]) * float(win["height_m"])
    door_area = float(door["width_m"]) * float(door["height_m"])
    return {
        "length_m": length,
        "width_m": width,
        "height_m": height,
        "ridge_m": float(house["ridge_height_m"]),
        "areas_m2": {
            "south": wall_south,
            "north": wall_north,
            "east": wall_east,
            "west": wall_west,
            "floor": length * width,
            "gross_walls": wall_south + wall_north + wall_east + wall_west,
        },
        "window_area_m2": window_area,
        "door_area_m2": door_area,
        "rsi": {
            "wall": float(house["wall_rsi"]),
            "ceiling": float(house["ceiling_rsi"]),
            "roof_deck": float(house["roof_deck_rsi"]),
            "door": float(house["door_rsi"]),
        },
        "floor_concrete": house["floor_concrete"],
        "window": win,
    }