"""Sanity-check edge FMU integration stability (HVAC off drift bounds)."""
from __future__ import annotations

import math
import os

from edge_fmu_loop import DT, _do_step_hold_inputs, _open_slave, export_edge_fmu


def main() -> None:
    zone_start_k = 293.15
    hours = float(os.environ.get("LESSON15_FMU_NATIVE_HOURS", "6"))
    n = max(1, int(hours * 3600.0 / DT))
    stop_s = n * DT
    fmu_path = export_edge_fmu()
    slave, refs, unzip = _open_slave(fmu_path, stop_s=stop_s, zone_start_k=zone_start_k)
    temps: list[float] = []
    try:
        t = 0.0
        for _ in range(n):
            _, zone_k, _ = _do_step_hold_inputs(slave, refs, t=t, heat_frac=0.0, cool_frac=0.0)
            t += DT
            temps.append(zone_k - 273.15)
    finally:
        slave.terminate()
        slave.freeInstance()
        import shutil

        shutil.rmtree(unzip, ignore_errors=True)
    lo, hi = min(temps), max(temps)
    swing = hi - lo
    print(f"FMU HVAC-off over {hours:g} h: zone {lo:.2f}..{hi:.2f} C (swing {swing:.2f} C)")
    if lo < 5.0 or hi > 40.0 or swing > 8.0:
        raise SystemExit(f"FAIL: FMU HVAC-off temperature drift unreasonable ({lo:.1f}..{hi:.1f} C)")
    if math.isnan(lo) or math.isnan(hi):
        raise SystemExit("FAIL: FMU returned non-finite zone temperature")


if __name__ == "__main__":
    main()