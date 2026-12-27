"""Compare edge FMU (HVAC off) against native OMC Stage06_EdgeIdle."""
from __future__ import annotations

import math
import os

import pandas as pd

from cdl_edge import CONTROL_DT_S
from edge_fmu_loop import DT, _do_physics_step, _open_slave, _release_slave, export_edge_fmu
from omc_util import DEFAULT_VARIABLE_FILTER, simulate


def _fmu_idle_trace(hours: float, *, zone_start_k: float) -> pd.DataFrame:
    n = max(1, int(hours * 3600.0 / DT))
    stop_s = n * DT
    fmu_path = export_edge_fmu()
    slave, refs, unzip = _open_slave(fmu_path, stop_s=stop_s, zone_start_k=zone_start_k)
    rows: list[dict] = []
    try:
        t = 0.0
        for _ in range(n):
            t, zone_k, _ = _do_physics_step(slave, refs, t=t, mode=0)
            rows.append({"time_s": t, "TRoom_C": zone_k - 273.15})
    finally:
        _release_slave(slave, unzip)
    return pd.DataFrame(rows)


def _native_idle_trace(hours: float) -> pd.DataFrame:
    stop_s = hours * 3600.0
    intervals = max(int(hours * 3600 / CONTROL_DT_S), 6)
    raw = simulate(
        "LittleHouse.Stage06_EdgeIdle",
        stop=stop_s,
        intervals=intervals,
        work_name="edge_fmu_native_idle",
        variable_filter=DEFAULT_VARIABLE_FILTER,
    )
    t_key = next(k for k in raw[0] if k.endswith(".time") or k == "time")
    z_key = next(k for k in raw[0] if k.endswith("TRoomSensor") or "heaPorAir" in k)
    return pd.DataFrame(
        {
            "time_s": [float(r[t_key]) for r in raw],
            "TRoom_C": [float(r[z_key]) - 273.15 for r in raw],
        }
    )


def main() -> None:
    from edge_fmu_loop import assert_fmu_teardown_clean

    zone_start_k = 293.15
    assert_fmu_teardown_clean(zone_start_k=zone_start_k)
    hours = float(os.environ.get("LESSON15_FMU_NATIVE_HOURS", "6"))
    fmu = _fmu_idle_trace(hours, zone_start_k=zone_start_k)
    native = _native_idle_trace(hours)
    merged = pd.merge_asof(
        fmu.sort_values("time_s"),
        native.sort_values("time_s"),
        on="time_s",
        direction="nearest",
        tolerance=DT / 2,
        suffixes=("_fmu", "_omc"),
    ).dropna()
    if len(merged) < 6:
        raise SystemExit(f"FAIL: too few aligned FMU/native samples ({len(merged)})")
    err = merged["TRoom_C_fmu"] - merged["TRoom_C_omc"]
    rmse = float(math.sqrt((err**2).mean()))
    print(
        f"FMU idle vs native Stage06_EdgeIdle RMSE={rmse:.3f} C "
        f"over {hours:g} h ({len(merged)} samples)"
    )
    limit = float(os.environ.get("LESSON15_FMU_NATIVE_RMSE_LIMIT_C", "1.25"))
    if rmse > limit:
        raise SystemExit(f"FAIL: FMU/native idle RMSE {rmse:.2f} C exceeds {limit} C")


if __name__ == "__main__":
    main()