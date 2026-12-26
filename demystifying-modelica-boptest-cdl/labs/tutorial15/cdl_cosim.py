"""External CDL (10 min): closed-loop EnergyPlus and closed-loop detailed Modelica."""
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


def lesson15_energyplus_dir() -> Path:
    sys.path.insert(0, str(LABS / "tutorial00"))
    from run_energyplus import find_install  # noqa: WPS433

    eplus, _ = find_install()
    return Path(eplus)


def lesson15_house_idf() -> Path:
    from house_idf import write_controlled_idf  # noqa: WPS433

    return write_controlled_idf(ach=0.4, lights_w_m2=8.0)


def run_energyplus_cdl(hours: int = 72) -> pd.DataFrame:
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
    frame = pd.read_csv(csv_path)
    if frame.empty:
        raise RuntimeError("EnergyPlus CDL co-sim returned no rows")
    return frame


def _zone_column(columns: list[str]) -> str:
    return next(c for c in columns if c.endswith("TRoomSensor") or "heaPorAir" in c)


def run_modelica_cdl_closed(hours: int = 72) -> pd.DataFrame:
    from cdl_edge import EdgeMemory, step  # noqa: WPS433
    from omc_util import simulate  # noqa: WPS433

    house = json.loads((LABS / "house.json").read_text(encoding="utf-8"))
    heat_sp = float(house["heating_setpoint_c"]) + 273.15
    cool_sp = float(house["cooling_setpoint_c"]) + 273.15
    mem = EdgeMemory()
    T = 293.15
    n_steps = max(1, int(hours * 3600 / DT))
    records: list[dict[str, float]] = []
    for i in range(n_steps):
        uh, uc = step(mem, heat_sp_k=heat_sp, cool_sp_k=cool_sp, zone_k=T)
        rows = simulate(
            "LittleHouse.Stage06_CosimStep",
            start=0.0,
            stop=DT,
            intervals=6,
            work_name=f"cdl_mo_{i}",
            parameters={
                "uHeatCmd": 1.0 if uh else 0.0,
                "uCoolCmd": 1.0 if uc else 0.0,
                "TAir_start": T,
            },
        )
        t_key = _zone_column(list(rows[0].keys()))
        last = rows[-1]
        T = float(last[t_key])
        t_end = (i + 1) * DT
        records.append(
            {
                "time_s": t_end,
                "TRoom_C": T - 273.15,
                "heating": float(uh),
                "cooling": float(uc),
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
    ep_frame = run_energyplus_cdl(hours=72)
    mo_frame = run_modelica_cdl_closed(hours=72)

    RESULTS.mkdir(parents=True, exist_ok=True)
    ep_frame.to_csv(RESULTS / "cdl_ep_trace.csv", index=False, encoding="utf-8")
    mo_frame.to_csv(RESULTS / "cdl_modelica_closed_trace.csv", index=False)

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
        "label": "External CDL @ 600 s: closed-loop EnergyPlus (python) and closed-loop MixedAir (cdl_edge + CosimStep)",
        "dt_s": DT,
        "temperature_rmse_ep_vs_modelica_closed_loop_c": rmse,
        "aligned_steps": int(len(merged)),
        "ep_rows": len(ep_frame),
        "modelica_rows": len(mo_frame),
        "modelica_model": "LittleHouse.Stage06_CosimStep",
    }
    (RESULTS / "cdl_cosim.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"CDL co-sim: EP vs Modelica closed-loop RMSE={rmse:.2f} C ({len(merged)} aligned steps)")
    return report


if __name__ == "__main__":
    main()