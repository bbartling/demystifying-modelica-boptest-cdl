"""Stage 5 lumped plant for external CDL stepping (matches Stage05_IdealHVAC)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOUSE = json.loads((ROOT.parent / "house.json").read_text(encoding="utf-8"))


@dataclass
class PlantState:
    t_room_k: float = 293.15
    t_wall_k: float = 293.15
    time_s: float = 0.0


def outdoor_k(epw_tout_table: list[tuple[float, float]], time_s: float) -> float:
    hour = int(time_s // 3600)
    idx = min(max(hour, 0), len(epw_tout_table) - 1)
    return epw_tout_table[idx][1]


def derive_plant_constants() -> dict[str, float]:
    sys_path = ROOT / "LittleHouse" / "Data.mo"
    if sys_path.is_file():
        text = sys_path.read_text(encoding="utf-8")
        out: dict[str, float] = {}
        for name in (
            "uaEnvelope_WK",
            "uaInfiltration_WK",
            "cAir_JK",
            "cWall_JK",
            "internalGain_W",
            "qHvacMax_W",
        ):
            token = f"constant Real {name} = "
            line = next((ln for ln in text.splitlines() if token in ln), "")
            if line:
                out[name] = float(line.split("=")[1].strip().rstrip(";"))
        return out
    raise FileNotFoundError("Run derive_parameters.py first")


def step(
    state: PlantState,
    *,
    dt_s: float,
    u_heat: bool,
    u_cool: bool,
    t_out_k: float,
    params: dict[str, float],
) -> PlantState:
    g_out = params["uaEnvelope_WK"] / 2.0
    g_in = params["uaEnvelope_WK"] / 2.0
    q_hvac = params["qHvacMax_W"] * ((1.0 if u_heat else 0.0) - (1.0 if u_cool else 0.0))
    q_net = (
        g_in * (state.t_wall_k - state.t_room_k)
        + params["uaInfiltration_WK"] * (t_out_k - state.t_room_k)
        + params["internalGain_W"]
        + q_hvac
    )
    d_wall = (g_out * (t_out_k - state.t_wall_k) + g_in * (state.t_room_k - state.t_wall_k)) / params["cWall_JK"]
    d_room = q_net / params["cAir_JK"]
    state.t_wall_k += d_wall * dt_s
    state.t_room_k += d_room * dt_s
    state.time_s += dt_s
    return state