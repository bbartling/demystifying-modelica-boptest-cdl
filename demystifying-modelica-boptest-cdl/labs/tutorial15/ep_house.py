"""Lesson 15 EnergyPlus house helpers (delegates to house_idf.py, no OpenStudio)."""
from __future__ import annotations

import json
from pathlib import Path

from house_idf import write_controlled_idf, write_freefloat_idf

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent


def house_idf() -> Path:
    return write_controlled_idf(ach=0.4, lights_w_m2=8.0)


def freefloat_idf(*, days: int = 3) -> Path:
    return write_freefloat_idf(days=days)


def read_geometry_meta() -> dict:
    """Geometry summary from labs/house.json."""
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