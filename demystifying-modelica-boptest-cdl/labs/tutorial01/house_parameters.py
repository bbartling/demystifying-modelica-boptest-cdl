"""Load shared house inputs, applying Lesson 00's calibration when available.

The returned mapping starts with labs/house.json and overrides only the
calibrated infiltration and lighting fields from best_model.json.
"""
import json
from pathlib import Path

LESSON01 = Path(__file__).resolve().parent
LABS = LESSON01.parent
HOUSE_JSON = LABS / "house.json"
BEST_MODEL_JSON = LABS / "tutorial00" / "results" / "best_model.json"


def load_house_parameters():
    """Return (house_parameters, metadata) using the Lesson 00 winner if present."""
    house = json.loads(HOUSE_JSON.read_text(encoding="utf-8"))
    if not BEST_MODEL_JSON.exists():
        return house, {"source": "house.json defaults", "gl14_pass": None, "n_runs": None}

    best = json.loads(BEST_MODEL_JSON.read_text(encoding="utf-8"))
    if best.get("gl14_pass") is not True:
        raise ValueError(
            "Lesson 00 best_model.json does not record a passing Guideline 14 result; "
            "rerun Lesson 00 successfully before using calibrated inputs."
        )
    house["infiltration_ach"] = float(best["infiltration_ach"])
    house["lights_w_m2"] = float(best["lighting_w_per_m2"])
    source = f"Tutorial 00 best_model.json: {best.get('method', 'unknown')}"
    runs = best.get("n_runs")
    if runs:
        source += f" ({runs} runs)"
    return house, {"source": source, "gl14_pass": best.get("gl14_pass"), "n_runs": runs}
