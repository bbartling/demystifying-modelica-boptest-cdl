"""Fail-loud checks on Lesson 15 result JSON and Guideline 14 / free-float limits."""
from __future__ import annotations

import json
import math
from pathlib import Path

from cdl_comfort import (
    ABS_HIGH_LIMIT_C,
    ABS_LOW_LIMIT_C,
    MIN_IN_COMFORT_FRAC,
)

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"

FREEFLOAT_RMSE_LIMIT_C = 5.0
CDL_RMSE_LIMIT_C = 2.0
OSC_STEPS_OVER_2C_MAX_EXTRA = 12
OSC_MEAN_DELTA_RATIO_MAX = 1.35
OSC_MEAN_DELTA_FLOOR_C = 1.25
OSC_MAX_DELTA_LIMIT_C = 2.5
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


def _check_comfort_block(label: str, block: dict) -> None:
    if not block:
        raise RuntimeError(f"cdl_cosim missing comfort block {label}")
    lo = float(block.get("zone_min_c", float("nan")))
    hi = float(block.get("zone_max_c", float("nan")))
    frac = float(block.get("fraction_in_comfort_20_24_c", float("nan")))
    if not all(math.isfinite(v) for v in (lo, hi, frac)):
        raise RuntimeError(f"{label} comfort metrics not finite")
    if lo < ABS_LOW_LIMIT_C or hi > ABS_HIGH_LIMIT_C:
        raise RuntimeError(f"{label} zone range {lo:.2f}..{hi:.2f} C outside {ABS_LOW_LIMIT_C}..{ABS_HIGH_LIMIT_C} C")
    if frac < MIN_IN_COMFORT_FRAC:
        raise RuntimeError(f"{label} in-comfort fraction {frac:.2%} below {MIN_IN_COMFORT_FRAC:.0%}")


def _check_oscillation(ep_osc: dict, edge_osc: dict) -> None:
    ep_mean = float(ep_osc.get("mean_abs_step_delta_c", float("nan")))
    edge_mean = float(edge_osc.get("mean_abs_step_delta_c", float("nan")))
    edge_max = float(edge_osc.get("max_abs_step_delta_c", float("nan")))
    ep_big = int(ep_osc.get("steps_delta_over_2c", 0))
    edge_big = int(edge_osc.get("steps_delta_over_2c", 0))
    if not all(math.isfinite(v) for v in (ep_mean, edge_mean, edge_max)):
        raise RuntimeError("oscillation metrics not finite")
    if edge_max > OSC_MAX_DELTA_LIMIT_C:
        raise RuntimeError(
            f"edge max |ΔT| {edge_max:.2f} C exceeds {OSC_MAX_DELTA_LIMIT_C} C between CDL steps"
        )
    allowed_mean = max(OSC_MEAN_DELTA_FLOOR_C, OSC_MEAN_DELTA_RATIO_MAX * ep_mean)
    if edge_mean > allowed_mean:
        raise RuntimeError(
            f"edge mean |ΔT| {edge_mean:.2f} C exceeds EP-scaled limit {allowed_mean:.2f} C "
            f"(EP mean {ep_mean:.2f} C)"
        )
    if edge_big > ep_big + OSC_STEPS_OVER_2C_MAX_EXTRA:
        raise RuntimeError(
            f"edge reported {edge_big} steps with |ΔT|>2 C vs EP {ep_big} "
            f"(allowed +{OSC_STEPS_OVER_2C_MAX_EXTRA})"
        )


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
    if mismatches:
        raise RuntimeError(f"CDL issued vs QHvac-derived applied commands mismatch on {mismatches} fields")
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
    if data.get("edge_mode") != "fmu_cosimulation":
        raise RuntimeError(f"unexpected edge_mode: {data.get('edge_mode')!r}")
    if data.get("fmu_integrator") != "euler":
        raise RuntimeError(f"unexpected fmu_integrator: {data.get('fmu_integrator')!r}")
    inplant = data.get("temperature_rmse_ep_vs_modelica_inplant_c")
    if inplant is not None and not math.isfinite(float(inplant)):
        raise RuntimeError("cdl_cosim in-plant RMSE field is not finite")
    ep_c = data.get("comfort_energyplus") or {}
    edge_c = data.get("comfort_modelica_edge") or {}
    _check_comfort_block("EnergyPlus", ep_c)
    _check_comfort_block("Modelica edge", edge_c)
    ep_cool = int(ep_c.get("cooling_steps_on", 0))
    if ep_cool == 0 and int(edge_c.get("cooling_steps_on", 0)) > 0:
        raise RuntimeError(
            "Modelica edge cooled while EnergyPlus never called for cooling in this window"
        )
    _check_oscillation(data.get("oscillation_energyplus") or {}, data.get("oscillation_modelica_edge") or {})
    _check_edge_commands()


def main() -> None:
    check_freefloat()
    check_calibration()
    check_cdl()


if __name__ == "__main__":
    main()