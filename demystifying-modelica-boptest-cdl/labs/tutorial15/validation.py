"""Fail-loud checks on Lesson 15 result JSON and key CSV merges."""
from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"


def _load_json(name: str) -> dict:
    path = RESULTS / name
    if not path.is_file():
        raise RuntimeError(f"Missing {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError(f"{path} must be a JSON object")
    return data


def check_freefloat() -> None:
    data = _load_json("freefloat_compare.json")
    rmse = float(data.get("temperature_rmse_c", float("nan")))
    if not math.isfinite(rmse) or rmse <= 0:
        raise RuntimeError(f"Invalid freefloat RMSE: {rmse!r}")
    aligned = int(data.get("hours_aligned", data.get("aligned_steps", 0)))
    if aligned < 24:
        raise RuntimeError(f"freefloat_compare too few aligned samples: {aligned}")


def check_calibration() -> None:
    data = _load_json("calibration_synthetic.json")
    for engine in ("energyplus", "modelica_stage06"):
        block = data[engine]
        for phase in ("before", "after"):
            if phase not in block:
                continue
            cv = float(block[phase].get("cvrmse_pct", float("nan")))
            if not math.isfinite(cv):
                raise RuntimeError(f"calibration {engine}.{phase} CV is not finite")
        hold = block.get("holdout_zone_rmse_c")
        if hold is not None and not math.isfinite(float(hold)):
            raise RuntimeError(f"calibration {engine} holdout_zone_rmse_c invalid")
    ep_after = data["energyplus"]["after"]
    if ep_after.get("selected_from_grid") is not True:
        raise RuntimeError("EnergyPlus after case must come from grid search, not truth injection")


def check_cdl() -> None:
    data = _load_json("cdl_cosim.json")
    rmse = float(data.get("temperature_rmse_ep_vs_modelica_closed_loop_c", float("nan")))
    if not math.isfinite(rmse):
        raise RuntimeError(f"Invalid CDL closed-loop RMSE: {rmse!r}")
    aligned = int(data.get("aligned_steps", 0))
    if aligned < 12:
        raise RuntimeError(f"cdl_cosim too few aligned steps: {aligned}")


def main() -> None:
    check_freefloat()
    check_calibration()
    check_cdl()


if __name__ == "__main__":
    main()