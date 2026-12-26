"""External CDL (10 min): closed-loop EnergyPlus + schedule replay on detailed Modelica."""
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


def schedule_from_ep(frame: pd.DataFrame) -> list[tuple[float, bool, bool]]:
    time_col = "time_s" if "time_s" in frame.columns else frame.columns[0]
    heat_col = "heating" if "heating" in frame.columns else None
    cool_col = "cooling" if "cooling" in frame.columns else None
    if heat_col is None or cool_col is None:
        raise RuntimeError(f"Could not find heat/cool columns in EP trace: {list(frame.columns)}")
    rows: list[tuple[float, bool, bool]] = []
    for _, rec in frame.iterrows():
        t = float(rec[time_col])
        rows.append((t, bool(rec[heat_col]), bool(rec[cool_col])))
    return rows


def main() -> dict:
    from write_edge_schedule import write  # noqa: WPS433
    from omc_util import simulate  # noqa: WPS433

    ep_frame = run_energyplus_cdl(hours=72)
    schedule = schedule_from_ep(ep_frame)
    write(schedule)

    detailed = simulate("LittleHouse.Stage06_ExternalSchedule", stop=71 * 3600, intervals=int(71 * 6))
    t_key = next(c for c in detailed[0] if c.endswith("TRoomSensor") or "heaPorAir" in c)
    q_h = next(c for c in detailed[0] if c.endswith("QHvac"))
    q_i = next(c for c in detailed[0] if c.endswith("QInf"))
    det = pd.DataFrame(
        {
            "time_s": [float(r["time"]) for r in detailed],
            "TRoom_C": [float(r[t_key]) - 273.15 for r in detailed],
            "QHvac_W": [float(r[q_h]) for r in detailed],
            "QInf_W": [float(r[q_i]) for r in detailed],
        }
    )

    ep_temp_col = "zone_C" if "zone_C" in ep_frame.columns else None
    ep_time = pd.to_numeric(ep_frame.get("time_s", ep_frame.iloc[:, 0]), errors="coerce")
    if ep_temp_col is None:
        ep_temp_col = next((c for c in ep_frame.columns if "Zone" in c and "Temperature" in c), None)
    ep_t = pd.DataFrame(
        {
            "time_s": ep_time.to_numpy(dtype=float),
            "TRoom_C": pd.to_numeric(ep_frame[ep_temp_col], errors="coerce"),
        }
    )

    RESULTS.mkdir(parents=True, exist_ok=True)
    det.to_csv(RESULTS / "cdl_detailed_trace.csv", index=False)
    ep_frame.to_csv(RESULTS / "cdl_ep_trace.csv", index=False, encoding="utf-8")

    merged = pd.merge_asof(
        ep_t.sort_values("time_s"),
        det.sort_values("time_s"),
        on="time_s",
        direction="nearest",
        tolerance=DT / 2,
        suffixes=("_ep", "_det"),
    ).dropna()
    if merged.empty:
        raise RuntimeError("No overlapping CDL timesteps between EnergyPlus and detailed Modelica replay")
    rmse = float(np.sqrt(np.mean((merged["TRoom_C_ep"] - merged["TRoom_C_det"]) ** 2)))

    report = {
        "label": "External CDL @ 600 s: closed-loop EnergyPlus (python controller), same schedule replayed on MixedAir",
        "dt_s": DT,
        "temperature_rmse_ep_vs_detailed_c": rmse,
        "ep_rows": len(ep_frame),
        "modelica_model": "LittleHouse.Stage06_ExternalSchedule",
    }
    (RESULTS / "cdl_cosim.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"CDL co-sim: EP vs detailed replay RMSE={rmse:.2f} C ({len(merged)} aligned steps)")
    return report


if __name__ == "__main__":
    main()