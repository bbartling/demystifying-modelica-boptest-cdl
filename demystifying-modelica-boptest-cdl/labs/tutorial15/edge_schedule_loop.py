"""Causal edge CDL on Stage06_CosimStep (600 s windows, thermal -iif carry, fresh commands each step)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from cdl_edge import EdgeMemory, step
from mat_result import _dymat_array, value_at_end
from omc_util import run_cosim_step

DT = 600.0


@dataclass(frozen=True)
class ScheduleRow:
    time_s: float
    u_heat: bool
    u_cool: bool


def causal_edge_closed_loop(
    *,
    hours: float,
    zone_start_k: float,
    heat_sp_k: float,
    cool_sp_k: float,
    results_dir: Path,
) -> tuple[pd.DataFrame, dict]:
    """Same Python CDL as EnergyPlus: read zone at end of each 600 s, apply commands on the next step."""
    n_steps = max(1, int(hours * 3600.0 / DT))
    mem = EdgeMemory()
    issued: list[dict] = []
    applied: list[dict] = []
    hourly: list[dict] = []
    carry = None
    zone_k = zone_start_k

    for i in range(n_steps):
        t0 = i * DT
        t1 = (i + 1) * DT
        uh, uc = step(mem, heat_sp_k=heat_sp_k, cool_sp_k=cool_sp_k, zone_k=zone_k)
        issued.append(
            {
                "time_s": t0,
                "zone_read_C": zone_k - 273.15,
                "uHeat_issued": bool(uh),
                "uCool_issued": bool(uc),
            }
        )
        carry = run_cosim_step(
            start_s=t0,
            stop_s=t1,
            u_heat=uh,
            u_cool=uc,
            init_mat=carry,
            init_time_s=t0 if i else None,
            t_air_start_k=zone_start_k if i == 0 else None,
        )
        zone_k = value_at_end(carry)
        uh_ap = float(_dymat_array(carry, "uHeatEcho")[1][-1]) >= 0.5
        uc_ap = float(_dymat_array(carry, "uCoolEcho")[1][-1]) >= 0.5
        applied.append(
            {
                "time_s": t1,
                "uHeat_applied": bool(uh_ap),
                "uCool_applied": bool(uc_ap),
            }
        )
        hourly.append({"time_s": t1, "TRoom_C": zone_k - 273.15})

    edge_frame = pd.DataFrame(hourly)
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "cdl_edge_commands.json").write_text(
        json.dumps({"issued": issued, "applied": applied}, indent=2) + "\n",
        encoding="utf-8",
    )
    pd.DataFrame(issued).to_csv(results_dir / "cdl_edge_commands.csv", index=False)
    heat_on = sum(1 for row in issued if row["uHeat_issued"])
    cool_on = sum(1 for row in issued if row["uCool_issued"])
    meta = {
        "edge_mode": "cosim_step_causal",
        "modelica_edge_model": "LittleHouse.Stage06_CosimStep",
        "cdl_steps": n_steps,
        "schedule_iterations": 1,
        "schedule_final_distance": 0,
        "schedule_converged": True,
        "edge_heat_steps_on": heat_on,
        "edge_cool_steps_on": cool_on,
        "edge_heat_fraction_on": heat_on / n_steps if n_steps else 0.0,
    }
    return edge_frame, meta


def assert_commands_reachable(
    *,
    zone_start_k: float,
    heat_sp_k: float,
    cool_sp_k: float,
) -> None:
    """Prove a later command changes applied HVAC output (not just the first step)."""
    _ = cool_sp_k
    warm_mat = run_cosim_step(
        start_s=0,
        stop_s=DT,
        u_heat=True,
        u_cool=False,
        t_air_start_k=zone_start_k,
    )
    heat_follow = run_cosim_step(
        start_s=DT,
        stop_s=2 * DT,
        u_heat=True,
        u_cool=False,
        init_mat=warm_mat,
        init_time_s=DT,
    )
    cool_follow = run_cosim_step(
        start_s=DT,
        stop_s=2 * DT,
        u_heat=False,
        u_cool=True,
        init_mat=warm_mat,
        init_time_s=DT,
    )
    _, q_heat = _dymat_array(heat_follow, "QHvac")
    _, q_cool = _dymat_array(cool_follow, "QHvac")
    if q_heat[-1] <= 0.0 or q_cool[-1] >= 0.0:
        raise RuntimeError(
            f"CDL command regression failed: QHvac heat={q_heat[-1]:.0f} W cool={q_cool[-1]:.0f} W"
        )


# Backward-compatible alias for imports during transition.
fixed_point_edge_closed_loop = causal_edge_closed_loop