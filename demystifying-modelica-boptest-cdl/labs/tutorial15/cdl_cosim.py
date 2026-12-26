"""External CDL (10 min): closed-loop EnergyPlus and continuous MixedAir replay."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
RESULTS = ROOT / "results"
DT = 600.0
CDL_HOURS = 72
CDL_RMSE_LIMIT_C = 6.0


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
        stub = ROOT / "build" / "python_controller_stub.fmu"
        stub.parent.mkdir(parents=True, exist_ok=True)
        stub.write_text("unused with --controller python\n", encoding="utf-8")
        fmu = stub
    end_day = max(1, int(hours / 24))
    csv_path = run_cosim(
        fmu,
        controller_mode="python",
        end_day=end_day,
        steps_per_hour=6,
    )
    frame = pd.read_csv(csv_path, encoding="utf-8")
    if frame.empty:
        raise RuntimeError("EnergyPlus CDL co-sim returned no rows")
    return frame


def _zone_column(columns: list[str]) -> str:
    return next(c for c in columns if c.endswith("TRoomSensor") or "heaPorAir" in c)


def _temperature_at(rows: list[dict[str, str]], time_s: float, t_key: str) -> float:
    best = rows[0]
    best_t = -1.0
    for row in rows:
        t = float(row[next(c for c in row if c == "time" or c.endswith(".time")])])
        if t <= time_s + 1.0 and t >= best_t:
            best_t = t
            best = row
    return float(best[t_key])


def run_modelica_external_continuous(hours: int = CDL_HOURS) -> pd.DataFrame:
    """Fixed-point edge schedule on one continuous ExternalSchedule run (states preserved)."""
    from cdl_edge import EdgeMemory, step  # noqa: WPS433
    from omc_util import simulate  # noqa: WPS433
    from write_edge_schedule import write  # noqa: WPS433

    house = json.loads((LABS / "house.json").read_text(encoding="utf-8"))
    heat_sp = float(house["heating_setpoint_c"]) + 273.15
    cool_sp = float(house["cooling_setpoint_c"]) + 273.15
    stop_s = hours * 3600.0
    n_steps = max(1, int(stop_s / DT))
    boundaries = [i * DT for i in range(n_steps + 1)]

    schedule: list[tuple[float, bool, bool]] = [(start, False, False) for start in boundaries]

    prev_sig: list[tuple[bool, bool]] | None = None
    rows: list[dict[str, str]] = []
    for _iteration in range(6):
        write(schedule)
        rows = simulate(
            "LittleHouse.Stage06_ExternalSchedule",
            stop=stop_s,
            intervals=n_steps * 6,
            work_name="cdl_external_continuous",
        )
        t_key = _zone_column(list(rows[0].keys()))
        mem = EdgeMemory()
        new_sched: list[tuple[float, bool, bool]] = [(0.0, False, False)]
        sig: list[tuple[bool, bool]] = []
        for start in boundaries[:-1]:
            t_k = _temperature_at(rows, start, t_key)
            uh, uc = step(mem, heat_sp_k=heat_sp, cool_sp_k=cool_sp, zone_k=t_k)
            new_sched.append((start, uh, uc))
            sig.append((uh, uc))
        if sig == prev_sig:
            break
        prev_sig = sig
        schedule = new_sched

    t_key = _zone_column(list(rows[0].keys()))
    time_key = next(c for c in rows[0] if c == "time" or c.endswith(".time"))
    records: list[dict[str, float]] = []
    for row in rows:
        t = float(row[time_key])
        if t < DT / 2 or t > stop_s + 1:
            continue
        if abs(t % DT) > 30 and abs(t - stop_s) > 30:
            continue
        records.append(
            {
                "time_s": t,
                "TRoom_C": float(row[t_key]) - 273.15,
            }
        )
    return pd.DataFrame(records)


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


def main() -> dict:
    ep_frame = run_energyplus_cdl(hours=CDL_HOURS)
    mo_frame = run_modelica_external_continuous(hours=CDL_HOURS)

    RESULTS.mkdir(parents=True, exist_ok=True)
    ep_frame.to_csv(RESULTS / "cdl_ep_trace.csv", index=False, encoding="utf-8")
    mo_frame.to_csv(RESULTS / "cdl_modelica_closed_trace.csv", index=False, encoding="utf-8")

    ep_t = _ep_zone_frame(ep_frame).sort_values("time_s")
    mo_t = mo_frame[["time_s", "TRoom_C"]].sort_values("time_s")
    merged = pd.merge_asof(
        ep_t,
        mo_t,
        on="time_s",
        direction="nearest",
        tolerance=DT / 2,
        suffixes=("_ep", "_mo"),
    ).dropna()
    if merged.empty:
        raise RuntimeError("No overlapping CDL timesteps between EnergyPlus and Modelica closed loop")
    rmse = float(np.sqrt(np.mean((merged["TRoom_C_ep"] - merged["TRoom_C_mo"]) ** 2)))

    report = {
        "label": "External CDL @ 600 s: EnergyPlus python controller vs continuous MixedAir schedule replay",
        "dt_s": DT,
        "temperature_rmse_ep_vs_modelica_closed_loop_c": rmse,
        "rmse_limit_c": CDL_RMSE_LIMIT_C,
        "passes_rmse_limit": rmse <= CDL_RMSE_LIMIT_C,
        "aligned_steps": int(len(merged)),
        "ep_rows": len(ep_frame),
        "modelica_rows": len(mo_frame),
        "modelica_model": "LittleHouse.Stage06_ExternalSchedule",
    }
    (RESULTS / "cdl_cosim.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"CDL co-sim: EP vs Modelica RMSE={rmse:.2f} C ({len(merged)} aligned steps)")
    if not report["passes_rmse_limit"]:
        raise SystemExit(f"FAIL: CDL closed-loop RMSE exceeds {CDL_RMSE_LIMIT_C} C")
    return report


if __name__ == "__main__":
    main()