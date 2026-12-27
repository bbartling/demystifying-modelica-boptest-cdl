"""Fail-loud checks on Lesson 15 result JSON and Guideline 14 / free-float limits."""
from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"

FREEFLOAT_RMSE_LIMIT_C = 5.0
CDL_RMSE_LIMIT_C = 6.0
NMBE_LIMIT = 10.0
CVRMSE_LIMIT = 30.0
HOLDOUT_ZONE_RMSE_LIMIT_C = 8.0
HOLDOUT_KWH_PCT_LIMIT = 25.0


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
    limit = float(data.get("rmse_limit_c", FREEFLOAT_RMSE_LIMIT_C))
    if not math.isfinite(rmse):
        raise RuntimeError(f"Invalid freefloat RMSE: {rmse!r}")
    if rmse > limit:
        raise RuntimeError(f"free-float RMSE {rmse:.2f} C exceeds limit {limit} C")
    if data.get("passes_rmse_limit") is False:
        raise RuntimeError("freefloat_compare.json reports passes_rmse_limit=false")
    aligned = int(data.get("hours_aligned", data.get("aligned_steps", 0)))
    if aligned < 24:
        raise RuntimeError(f"freefloat_compare too few aligned samples: {aligned}")


def check_calibration() -> None:
    data = _load_json("calibration_synthetic.json")
    thresholds = data.get("gl14_thresholds", {})
    nmbe_lim = float(thresholds.get("monthly_nmbe_pct", NMBE_LIMIT))
    cv_lim = float(thresholds.get("monthly_cvrmse_pct", CVRMSE_LIMIT))
    for engine in ("energyplus", "modelica_stage06"):
        block = data[engine]
        after = block.get("after")
        if not after:
            raise RuntimeError(f"calibration missing {engine}.after")
        nmbe = float(after.get("nmbe_pct", float("nan")))
        cv = float(after.get("cvrmse_pct", float("nan")))
        if not math.isfinite(nmbe) or not math.isfinite(cv):
            raise RuntimeError(f"calibration {engine}.after metrics not finite")
        if abs(nmbe) > nmbe_lim or cv > cv_lim:
            raise RuntimeError(
                f"calibration {engine} after fails GL14 monthly: NMBE={nmbe:.1f}% CV(RMSE)={cv:.1f}%"
            )
        if after.get("gl14_pass") is False:
            raise RuntimeError(f"calibration {engine} after gl14_pass=false")
        hold = block.get("holdout_zone_rmse_c")
        if hold is None or not math.isfinite(float(hold)):
            raise RuntimeError(f"calibration {engine} holdout_zone_rmse_c invalid")
        if float(hold) > HOLDOUT_ZONE_RMSE_LIMIT_C:
            raise RuntimeError(
                f"calibration {engine} holdout zone RMSE {float(hold):.2f} C "
                f"exceeds {HOLDOUT_ZONE_RMSE_LIMIT_C} C"
            )
        kwh_err = block.get("holdout_kwh_pct_error")
        if kwh_err is None or not math.isfinite(float(kwh_err)):
            raise RuntimeError(f"calibration {engine} holdout_kwh_pct_error invalid")
        if float(kwh_err) > HOLDOUT_KWH_PCT_LIMIT:
            raise RuntimeError(
                f"calibration {engine} December kWh error {float(kwh_err):.1f}% "
                f"exceeds {HOLDOUT_KWH_PCT_LIMIT}%"
            )
    ep_after = data["energyplus"]["after"]
    if ep_after.get("selected_from_grid") is not True:
        raise RuntimeError("EnergyPlus after case must come from grid search, not truth injection")


def _check_edge_commands() -> None:
    path = RESULTS / "cdl_edge_commands.json"
    if not path.is_file():
        raise RuntimeError(f"Missing {path} (edge command audit)")
    block = json.loads(path.read_text(encoding="utf-8"))
    issued = block.get("issued")
    applied = block.get("applied")
    if not isinstance(issued, list) or not isinstance(applied, list) or not issued:
        raise RuntimeError("cdl_edge_commands.json must list issued and applied rows")
    n = min(len(issued), len(applied))
    mismatches = 0
    for i in range(n):
        if bool(issued[i].get("uHeat_issued")) != bool(applied[i].get("uHeat_applied")):
            mismatches += 1
        if bool(issued[i].get("uCool_issued")) != bool(applied[i].get("uCool_applied")):
            mismatches += 1
    if mismatches > max(2, n // 20):
        raise RuntimeError(f"CDL issued vs applied commands mismatch on {mismatches} fields")
    heat_off = sum(1 for row in applied if not row.get("uHeat_applied"))
    heat_on = sum(1 for row in applied if row.get("uHeat_applied"))
    if heat_on > 0 and heat_off == 0 and n > 24:
        raise RuntimeError(
            "CDL applied heat never turned off — schedule may be stuck (regression guard)"
        )


def check_cdl() -> None:
    data = _load_json("cdl_cosim.json")
    rmse = float(data.get("temperature_rmse_ep_vs_modelica_closed_loop_c", float("nan")))
    if not math.isfinite(rmse):
        rmse = float(data.get("temperature_rmse_ep_vs_modelica_edge_c", float("nan")))
    limit = float(data.get("rmse_limit_c", CDL_RMSE_LIMIT_C))
    if not math.isfinite(rmse):
        raise RuntimeError(f"Invalid CDL edge closed-loop RMSE: {rmse!r}")
    if rmse > limit:
        raise RuntimeError(f"CDL EP vs Modelica edge closed-loop RMSE {rmse:.2f} C exceeds limit {limit} C")
    if data.get("passes_rmse_limit") is False:
        raise RuntimeError("cdl_cosim.json reports passes_rmse_limit=false")
    aligned = int(data.get("aligned_steps", 0))
    if aligned < 12:
        raise RuntimeError(f"cdl_cosim too few aligned steps: {aligned}")
    if data.get("edge_mode") != "cosim_step_causal":
        raise RuntimeError(f"unexpected edge_mode: {data.get('edge_mode')!r}")
    inplant = data.get("temperature_rmse_ep_vs_modelica_inplant_c")
    if inplant is not None and not math.isfinite(float(inplant)):
        raise RuntimeError("cdl_cosim in-plant RMSE field is not finite")
    _check_edge_commands()


def main() -> None:
    check_freefloat()
    check_calibration()
    check_cdl()


if __name__ == "__main__":
    main()