"""Minimal Alfalfa REST client stub (EnergyPlus-backed black box).

Same heating hysteresis as Lessons 2–4. When ALFALFA_URL is unset,
callers skip without failing (see run_all.py).

Alfalfa's HTTP routes differ by version; adjust ENDPOINTS and KEYS for your
deploy. Goal: same controller as BOPTEST, different plant backend.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
sys.path.insert(0, str(LABS / "tutorial04"))
from reference import HeatingThermostat  # noqa: E402

ENV_URL = "ALFALFA_URL"

# Placeholder routes / point ids — replace for your Alfalfa version.
ENDPOINTS = {
    "advance": "/api/v2/simulations/{sim_id}/advance",
    "points": "/api/v2/simulations/{sim_id}/points",
}
KEYS = {
    "zone_temp": "zone_air_temperature",
    "heating_setpoint": "heating_setpoint",
}
DEFAULT_SIM_ID = os.environ.get("ALFALFA_SIM_ID", "demo").strip() or "demo"


def server_url() -> str | None:
    value = os.environ.get(ENV_URL, "").strip()
    return value.rstrip("/") if value else None


def _request(method: str, url: str, payload: dict | None = None, timeout: float = 10.0) -> dict:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8")
        return json.loads(body) if body else {}


def advance(base: str, sim_id: str, seconds: float) -> dict:
    path = ENDPOINTS["advance"].format(sim_id=sim_id)
    return _request("POST", f"{base}{path}", {"timestep": seconds})


def read_points(base: str, sim_id: str) -> dict:
    path = ENDPOINTS["points"].format(sim_id=sim_id)
    return _request("GET", f"{base}{path}")


def write_points(base: str, sim_id: str, points: dict) -> dict:
    path = ENDPOINTS["points"].format(sim_id=sim_id)
    return _request("PUT", f"{base}{path}", points)


def control_step(ctl: HeatingThermostat, points: dict) -> dict:
    raw = points.get(KEYS["zone_temp"])
    if isinstance(raw, dict):
        raw = raw.get("value", raw.get("val"))
    if raw is None:
        raise KeyError(
            f"No zone temperature in points; expected {KEYS['zone_temp']}. "
            f"Keys: {sorted(points)[:20]}"
        )
    t_room = float(raw)
    heating, _cooling = ctl.step(t_room)
    t_cmd = ctl.t_set_C if heating else ctl.t_set_C - 10.0
    return {
        KEYS["heating_setpoint"]: t_cmd,
        "_heating_boolean": heating,
        "_t_room_C": t_room,
    }


def run_loop(base: str, steps: int = 6, timestep_s: float = 300.0, sim_id: str = DEFAULT_SIM_ID) -> list[dict]:
    ctl = HeatingThermostat()
    history: list[dict] = []
    for i in range(steps):
        advance(base, sim_id, timestep_s)
        points = read_points(base, sim_id)
        writes = control_step(ctl, points)
        heating = writes.pop("_heating_boolean")
        t_room = writes.pop("_t_room_C")
        write_points(base, sim_id, writes)
        row = {"step": i, "t_room_C": t_room, "heating": heating, "writes": writes}
        history.append(row)
        print(f"step {i}: TRoom={t_room:.2f} C heating={heating}")
    return history


def main() -> int:
    base = server_url()
    if not base:
        print(f"SKIP: set {ENV_URL} to run against an Alfalfa server (e.g. http://127.0.0.1:8000)")
        return 0
    try:
        run_loop(base)
    except urllib.error.URLError as exc:
        print(f"FAIL: could not reach Alfalfa at {base}: {exc}")
        return 1
    print("PASS: Alfalfa client loop finished")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
