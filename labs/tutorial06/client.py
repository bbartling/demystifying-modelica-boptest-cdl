"""Minimal BOPTEST REST client stub (black-box building over HTTP).

Uses the same heating hysteresis as Lessons 2–4. When BOPTEST_URL is
unset, callers should skip without failing (see run_all.py).

This is a teaching stub: point names and payload shapes vary by test case.
Adjust KEYS for your deployed BOPTEST case.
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

# Common BOPTEST-style env. Set BOPTEST_URL to enable a live run, e.g.
#   set BOPTEST_URL=http://127.0.0.1:80
ENV_URL = "BOPTEST_URL"

# Placeholder point names — replace with your test-case map.
KEYS = {
    "zone_temp": "TRooAir_y",
    "heating_setpoint": "oveTSetHea_u",
    "heating_activate": "oveTSetHea_activate",
}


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


def put_advance(base: str, seconds: float) -> dict:
    return _request("POST", f"{base}/advance", {"timestep": seconds})


def put_inputs(base: str, inputs: dict) -> dict:
    return _request("PUT", f"{base}/inputs", inputs)


def get_measurements(base: str) -> dict:
    return _request("GET", f"{base}/measurements")


def control_step(ctl: HeatingThermostat, measurements: dict) -> dict:
    """Map measurements -> CDL/G36 heating command -> BOPTEST-style inputs."""
    raw = measurements.get(KEYS["zone_temp"], measurements.get("TRooAir_y"))
    if raw is None:
        # Some stacks nest values as {"TRooAir_y": {"value": ...}}
        for key, val in measurements.items():
            if "Roo" in key or "zone" in key.lower():
                raw = val.get("value", val) if isinstance(val, dict) else val
                break
    if raw is None:
        raise KeyError(
            f"No zone temperature in measurements; expected {KEYS['zone_temp']}. "
            f"Keys: {sorted(measurements)[:20]}"
        )
    t_room = float(raw)
    heating, _cooling = ctl.step(t_room)
    # While ON, request the controller setpoint; while OFF, drop the heating SP.
    t_cmd = ctl.t_set_C if heating else ctl.t_set_C - 10.0
    return {
        KEYS["heating_setpoint"]: t_cmd,
        KEYS["heating_activate"]: 1,
        "_heating_boolean": heating,
        "_t_room_C": t_room,
    }


def run_loop(base: str, steps: int = 6, timestep_s: float = 300.0) -> list[dict]:
    ctl = HeatingThermostat()
    history: list[dict] = []
    for i in range(steps):
        put_advance(base, timestep_s)
        meas = get_measurements(base)
        inputs = control_step(ctl, meas)
        heating = inputs.pop("_heating_boolean")
        t_room = inputs.pop("_t_room_C")
        put_inputs(base, inputs)
        row = {"step": i, "t_room_C": t_room, "heating": heating, "inputs": inputs}
        history.append(row)
        print(f"step {i}: TRoom={t_room:.2f} C heating={heating}")
    return history


def main() -> int:
    base = server_url()
    if not base:
        print(f"SKIP: set {ENV_URL} to run against a BOPTEST server (e.g. http://127.0.0.1:80)")
        return 0
    try:
        run_loop(base)
    except urllib.error.URLError as exc:
        print(f"FAIL: could not reach BOPTEST at {base}: {exc}")
        return 1
    print("PASS: BOPTEST client loop finished")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
