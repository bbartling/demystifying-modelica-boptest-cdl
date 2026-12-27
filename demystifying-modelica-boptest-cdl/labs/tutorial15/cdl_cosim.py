"""External CDL (10 min): closed-loop EnergyPlus and Modelica edge (same Python cdl_edge)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
RESULTS = ROOT / "results"
from cdl_edge import CONTROL_DT_S

DT = CONTROL_DT_S
CDL_HOURS = int(os.environ.get("LESSON15_CDL_HOURS", "72"))
CDL_RMSE_LIMIT_C = 2.0
RUN_COMMAND_REGRESSION = os.environ.get("LESSON15_SKIP_COMMAND_REGRESSION", "0") != "1"


def lesson15_energyplus_dir() -> Path:
    sys.path.insert(0, str(LABS / "tutorial00"))
    from run_energyplus import find_install  # noqa: WPS433

    eplus, _ = find_install()
    return Path(eplus)


def lesson15_house_idf() -> Path:
    from house_idf import write_controlled_idf  # noqa: WPS433

    return write_controlled_idf(ach=0.4, lights_w_m2=8.0)


def run_energyplus_cdl(hours: int = CDL_HOURS) -> pd.DataFrame:
    sys.path.insert(0, str(LABS / "tutorial03"))
    import cosim_lib  # noqa: WPS433
    import cosim_runtime  # noqa: WPS433

    cosim_runtime.ensure_house_idf = lesson15_house_idf  # type: ignore[method-assign]
    cosim_runtime.energyplus_dir = lesson15_energyplus_dir  # type: ignore[method-assign]
    cosim_lib.ensure_house_idf = lesson15_house_idf  # type: ignore[method-assign]
    cosim_lib.energyplus_dir = lesson15_energyplus_dir  # type: ignore[method-assign]
    import cosim_engine  # noqa: WPS433

    cosim_engine.ensure_house_idf = lesson15_house_idf  # type: ignore[attr-defined]
    cosim_engine.energyplus_dir = lesson15_energyplus_dir  # type: ignore[attr-defined]
    from cosim_engine import run_cosim  # noqa: WPS433

    fmu = LABS / "tutorial02" / "models" / "HeatingThermostat.fmu"
    if not fmu.is_file():
        placeholder = ROOT / "build" / "cdl_edge_unused.fmu"
        placeholder.parent.mkdir(parents=True, exist_ok=True)
        if not placeholder.is_file():
            placeholder.write_text("unused when controller_mode=cdl_edge\n", encoding="utf-8")
        fmu = placeholder
    end_day = max(1, int(hours / 24))
    csv_path = run_cosim(
        fmu,
        controller_mode="cdl_edge",
        end_day=end_day,
        steps_per_hour=int(3600 // DT),
    )
    frame = pd.read_csv(csv_path, encoding="utf-8")
    if frame.empty:
        raise RuntimeError("EnergyPlus CDL co-sim returned no rows")
    return frame


def _zone_column(columns: list[str]) -> str:
    return next(c for c in columns if c.endswith("TRoomSensor") or "heaPorAir" in c)


def _time_column(columns: list[str]) -> str:
    return next(c for c in columns if c == "time" or c.endswith(".time"))


def run_modelica_cdl_causal(hours: int = CDL_HOURS) -> pd.DataFrame:
    """In-plant CDL (HeatingThermostat): single continuous causal closed loop."""
    from omc_util import DEFAULT_VARIABLE_FILTER, simulate  # noqa: WPS433

    stop_s = hours * 3600.0
    intervals = max(6, int(hours * 3600 / DT))
    rows = simulate(
        "LittleHouse.Stage06_ModelicaOnly",
        stop=stop_s,
        intervals=intervals,
        work_name="cdl_modelica_causal",
        variable_filter=DEFAULT_VARIABLE_FILTER,
        tolerance=1e-5,
    )
    t_key = _time_column(list(rows[0].keys()))
    z_key = _zone_column(list(rows[0].keys()))
    return pd.DataFrame(
        {
            "time_s": [float(r[t_key]) for r in rows],
            "TRoom_C": [float(r[z_key]) - 273.15 for r in rows],
        }
    )


def run_modelica_edge_closed_loop(hours: int = CDL_HOURS) -> tuple[pd.DataFrame, dict]:
    """IoT edge: Stage06_EdgeFMU FMI co-simulation (same Python CDL as EnergyPlus)."""
    from edge_schedule_loop import assert_commands_reachable, causal_edge_closed_loop  # noqa: WPS433

    house = json.loads((LABS / "house.json").read_text(encoding="utf-8"))
    heat_sp = float(house["heating_setpoint_c"]) + 273.15
    cool_sp = float(house["cooling_setpoint_c"]) + 273.15
    zone_start_k = float(house.get("freefloat_initial_zone_c", 20.0)) + 273.15

    if RUN_COMMAND_REGRESSION:
        assert_commands_reachable(
            zone_start_k=zone_start_k,
            heat_sp_k=heat_sp,
            cool_sp_k=cool_sp,
        )

    return causal_edge_closed_loop(
        hours=hours,
        zone_start_k=zone_start_k,
        heat_sp_k=heat_sp,
        cool_sp_k=cool_sp,
        results_dir=RESULTS,
    )


def _ep_zone_frame(ep_frame: pd.DataFrame) -> pd.DataFrame:
    ep_temp_col = "zone_C" if "zone_C" in ep_frame.columns else None
    ep_time = pd.to_numeric(ep_frame.get("time_s", ep_frame.iloc[:, 0]), errors="coerce")
    if ep_temp_col is None:
        ep_temp_col = next((c for c in ep_frame.columns if "Zone" in c and "Temperature" in c), None)
    if ep_temp_col is None:
        raise RuntimeError(f"Could not find zone temperature in EP trace: {list(ep_frame.columns)}")
    return pd.DataFrame(
        {
            "time_s": ep_time.to_numpy(dtype=float),
            "TRoom_C": pd.to_numeric(ep_frame[ep_temp_col], errors="coerce"),
        }
    )


def _aligned_rmse(a: pd.DataFrame, b: pd.DataFrame, *, tolerance: float) -> tuple[float, int]:
    merged = pd.merge_asof(
        a.sort_values("time_s"),
        b.sort_values("time_s"),
        on="time_s",
        direction="nearest",
        tolerance=tolerance,
        suffixes=("_a", "_b"),
    ).dropna()
    if merged.empty:
        raise RuntimeError("No overlapping CDL timesteps for RMSE")
    rmse = float(np.sqrt(np.mean((merged["TRoom_C_a"] - merged["TRoom_C_b"]) ** 2)))
    return rmse, int(len(merged))


def main() -> dict:
    ep_frame = run_energyplus_cdl(hours=CDL_HOURS)
    causal_frame = run_modelica_cdl_causal(hours=CDL_HOURS)
    edge_frame, edge_meta = run_modelica_edge_closed_loop(hours=CDL_HOURS)

    RESULTS.mkdir(parents=True, exist_ok=True)
    ep_frame.to_csv(RESULTS / "cdl_ep_trace.csv", index=False, encoding="utf-8")
    causal_frame.to_csv(RESULTS / "cdl_modelica_causal_trace.csv", index=False, encoding="utf-8")
    edge_frame.to_csv(RESULTS / "cdl_modelica_edge_trace.csv", index=False, encoding="utf-8")

    ep_t = _ep_zone_frame(ep_frame)
    rmse_ep_causal, _ = _aligned_rmse(ep_t, causal_frame, tolerance=DT / 2)
    rmse_ep_edge, aligned = _aligned_rmse(ep_t, edge_frame, tolerance=DT / 2)
    rmse_causal_edge, _ = _aligned_rmse(causal_frame, edge_frame, tolerance=DT / 2)

    from cdl_comfort import (  # noqa: WPS433
        cooling_steps_from_trace,
        step_oscillation_stats,
        trace_comfort_stats,
    )

    ep_comfort = trace_comfort_stats(ep_t.rename(columns={"TRoom_C": "TRoom_C"}), dt_s=DT)
    edge_comfort = trace_comfort_stats(edge_frame, dt_s=DT)
    inplant_comfort = trace_comfort_stats(causal_frame, dt_s=DT)
    ep_osc = step_oscillation_stats(ep_t)
    edge_osc = step_oscillation_stats(edge_frame)
    edge_comfort["cooling_steps_on"] = int(edge_meta.get("edge_cool_steps_on", 0))
    ep_comfort["cooling_steps_on"] = cooling_steps_from_trace(ep_frame)

    report = {
        "label": f"CDL @ {int(DT)} s: EnergyPlus cdl_edge vs Modelica edge (FMU Euler)",
        "oscillation_energyplus": ep_osc,
        "oscillation_modelica_edge": edge_osc,
        "dt_s": DT,
        "hours": CDL_HOURS,
        "temperature_rmse_ep_vs_modelica_inplant_c": rmse_ep_causal,
        "temperature_rmse_ep_vs_modelica_edge_c": rmse_ep_edge,
        "temperature_rmse_ep_vs_modelica_closed_loop_c": rmse_ep_edge,
        "temperature_rmse_causal_vs_edge_c": rmse_causal_edge,
        "rmse_limit_c": CDL_RMSE_LIMIT_C,
        "passes_rmse_limit": rmse_ep_edge <= CDL_RMSE_LIMIT_C,
        "aligned_steps": aligned,
        "ep_rows": len(ep_frame),
        "modelica_causal_rows": len(causal_frame),
        "modelica_edge_rows": len(edge_frame),
        "modelica_causal_model": "LittleHouse.Stage06_ModelicaOnly",
        "comfort_energyplus": ep_comfort,
        "comfort_modelica_edge": edge_comfort,
        "comfort_modelica_inplant": inplant_comfort,
        **edge_meta,
    }
    (RESULTS / "cdl_cosim.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        f"CDL: EP vs in-plant RMSE={rmse_ep_causal:.2f} C | EP vs edge {rmse_ep_edge:.2f} C "
        f"| causal vs edge {rmse_causal_edge:.2f} C "
        f"(mode={edge_meta.get('edge_mode')}, "
        f"heat on {edge_meta.get('edge_heat_steps_on', '?')}/{edge_meta.get('cdl_steps', '?')})"
    )
    if not report["passes_rmse_limit"]:
        raise SystemExit(
            f"FAIL: CDL EP vs Modelica edge closed-loop RMSE exceeds {CDL_RMSE_LIMIT_C} C"
        )
    return report


if __name__ == "__main__":
    main()