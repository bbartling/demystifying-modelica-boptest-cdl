"""External CDL (10 min) co-simulation: EnergyPlus + Python lumped plant; shared schedule for Modelica detailed replay."""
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


def tout_table() -> list[tuple[float, float]]:
    from derive_parameters import read_epw_snippet, resolve_epw  # noqa: WPS433

    epw = resolve_epw()
    rows, _ = read_epw_snippet(epw, 72)
    return [(r[0], r[1]) for r in rows]


def run_edge_on_lumped(hours: int = 72) -> list[tuple[float, bool, bool]]:
    from cdl_edge import EdgeMemory, step as cdl_step  # noqa: WPS433
    from derive_parameters import main as write_data  # noqa: WPS433
    from lumped_plant import PlantState, derive_plant_constants, outdoor_k, step as plant_step  # noqa: WPS433

    write_data()
    params = derive_plant_constants()
    tout = tout_table()
    # parse setpoints from Data.mo
    data_mo = (ROOT / "LittleHouse" / "Data.mo").read_text(encoding="utf-8")
    heat_sp_k = float(data_mo.split("THeatSet = ")[1].split("\n")[0].strip().rstrip(";"))
    cool_sp_k = float(data_mo.split("TCoolSet = ")[1].split("\n")[0].strip().rstrip(";"))
    mem = EdgeMemory()
    st = PlantState()
    schedule: list[tuple[float, bool, bool]] = []
    steps = int(hours * 3600 / DT)
    for i in range(steps):
        t_out = outdoor_k(tout, st.time_s)
        u_heat, u_cool = cdl_step(mem, heat_sp_k=heat_sp_k, cool_sp_k=cool_sp_k, zone_k=st.t_room_k)
        schedule.append((st.time_s, u_heat, u_cool))
        plant_step(st, dt_s=DT, u_heat=u_heat, u_cool=u_cool, t_out_k=t_out, params=params)
    return schedule


def lesson15_energyplus_dir() -> Path:
    sys.path.insert(0, str(LABS / "tutorial00"))
    from run_energyplus import find_install  # noqa: WPS433

    eplus, _ = find_install()
    return Path(eplus)


def lesson15_house_idf() -> Path:
    sys.path.insert(0, str(LABS / "tutorial00"))
    from make_idf import write_idf  # noqa: WPS433
    from run_energyplus import find_install, weather_location  # noqa: WPS433

    work = RESULTS / "ep_cdl"
    work.mkdir(parents=True, exist_ok=True)
    target = work / "house.idf"
    eplus, _ = find_install()
    lat, lon, tz, elev = weather_location(eplus)
    write_idf(target, ach=0.4, lights_w_m2=8.0, version="26.1", latitude=lat, longitude=lon, timezone=tz, elevation=elev)
    return target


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
        fmu = LABS / "tutorial02" / "build" / "HeatingThermostat.fmu"
    end_day = max(1, int(hours / 24))
    csv_path = run_cosim(
        fmu,
        controller_mode="python",
        end_day=end_day,
        steps_per_hour=6,
    )
    return pd.read_csv(csv_path)


def main() -> dict:
    from write_edge_schedule import write  # noqa: WPS433
    from omc_util import simulate  # noqa: WPS433

    schedule = run_edge_on_lumped(hours=72)
    write(schedule)
    lumped_t = [s[0] for s in schedule]
    mo_rows = []
    params = __import__("lumped_plant").derive_plant_constants()
    st = __import__("lumped_plant").PlantState()
    tout = tout_table()
    mem = __import__("cdl_edge").EdgeMemory()
    data_mo = (ROOT / "LittleHouse" / "Data.mo").read_text(encoding="utf-8")
    heat_sp_k = float(data_mo.split("THeatSet = ")[1].split("\n")[0].strip().rstrip(";"))
    cool_sp_k = float(data_mo.split("TCoolSet = ")[1].split("\n")[0].strip().rstrip(";"))
    for t, u_h, u_c in schedule:
        t_out = __import__("lumped_plant").outdoor_k(tout, st.time_s)
        __import__("lumped_plant").step(st, dt_s=DT, u_heat=u_h, u_cool=u_c, t_out_k=t_out, params=params)
        mo_rows.append({"time_s": t, "TRoom_C": st.t_room_k - 273.15, "uHeat": u_h, "uCool": u_c})
    mo_frame = pd.DataFrame(mo_rows)

    try:
        ep_frame = run_energyplus_cdl(hours=72)
    except Exception as err:
        print(f"WARN: EnergyPlus CDL trace failed: {err}")
        ep_frame = pd.DataFrame()
    detailed = simulate("LittleHouse.Stage06_ExternalSchedule", stop=71 * 3600, intervals=int(71 * 6))
    t_key = next(c for c in detailed[0] if c.endswith("TRoomSensor") or c.endswith("TAir"))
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
    RESULTS.mkdir(parents=True, exist_ok=True)
    mo_frame.to_csv(RESULTS / "cdl_lumped_trace.csv", index=False)
    det.to_csv(RESULTS / "cdl_detailed_trace.csv", index=False)
    ep_frame.to_csv(RESULTS / "cdl_ep_trace.csv", index=False)
    n = min(len(mo_frame), len(det))
    rmse = float(np.sqrt(np.mean((mo_frame["TRoom_C"].iloc[:n].to_numpy() - det["TRoom_C"].iloc[:n].to_numpy()) ** 2)))
    report = {
        "label": "External CDL @ 600 s; EP via Lesson 3 python controller; detailed Modelica replays edge schedule",
        "dt_s": DT,
        "temperature_rmse_lumped_vs_detailed_c": rmse,
        "ep_rows": len(ep_frame),
    }
    (RESULTS / "cdl_cosim.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"CDL co-sim: lumped vs detailed RMSE={rmse:.2f} C")
    return report


if __name__ == "__main__":
    main()