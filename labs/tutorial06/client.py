"""Minimal BOPTEST REST client stub (black-box building over HTTP).

Uses the same heat+cool hysteresis as Lessons 2–4. When BOPTEST_URL is
unset, callers should skip without failing (see run_all.py).

This is a teaching stub: point names and payload shapes vary by test case.
Adjust KEYS for your deployed BOPTEST case.

Override mapping (documented placeholders — rename to your test-case map):

  CDL heating Boolean  -> oveHea_u (0/1) + oveHea_activate=1
  CDL cooling Boolean  -> oveCoo_u (0/1) + oveCoo_activate=1
  Optional setpoints   -> oveTSetHea_u / oveTSetCoo_u held at the controller
                         setpoints while the Boolean calls stage the plant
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

ENV_URL = "BOPTEST_URL"

# Placeholder point names — replace with your test-case map.
KEYS = {
    "zone_temp": "TRooAir_y",
    "heating_call": "oveHea_u",
    "heating_activate": "oveHea_activate",
    "cooling_call": "oveCoo_u",
    "cooling_activate": "oveCoo_activate",
    "heating_setpoint": "oveTSetHea_u",
    "cooling_setpoint": "oveTSetCoo_u",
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
    """Map measurements -> CDL heat/cool Booleans -> BOPTEST-style overrides."""
    raw = measurements.get(KEYS["zone_temp"])
    if isinstance(raw, dict):
        raw = raw.get("value")
    if raw is None:
        raise KeyError(
            f"No zone temperature in measurements; expected {KEYS['zone_temp']}. "
            f"Keys: {sorted(measurements)[:20]}"
        )
    # This example maps kelvin at the API boundary and Celsius inside the Python reference.
    t_room = float(raw) - 273.15
    if not -50 <= t_room <= 80:
        raise ValueError("Expected a finite zone air temperature in kelvin. Check the BOPTEST point map.")
    heating, cooling = ctl.step(t_room)
    return {
        KEYS["heating_call"]: 1 if heating else 0,
        KEYS["heating_activate"]: 1,
        KEYS["cooling_call"]: 1 if cooling else 0,
        KEYS["cooling_activate"]: 1,
        KEYS["heating_setpoint"]: ctl.t_set_heat_C + 273.15,
        KEYS["cooling_setpoint"]: ctl.t_set_cool_C + 273.15,
        "_heating_boolean": heating,
        "_cooling_boolean": cooling,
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
        cooling = inputs.pop("_cooling_boolean")
        t_room = inputs.pop("_t_room_C")
        put_inputs(base, inputs)
        row = {
            "step": i,
            "t_room_C": t_room,
            "heating": heating,
            "cooling": cooling,
            "inputs": inputs,
        }
        history.append(row)
        print(f"step {i}: TRoom={t_room:.2f} C heating={heating} cooling={cooling}")
    return history


def main() -> int:
    base = server_url()
    if not base:
        print(f"SKIP: set {ENV_URL} to run against a BOPTEST server (e.g. http://127.0.0.1:80)")
        return 0
    try:
        run_loop(base)
    except urllib.error.URLError as exc:
        print(f"FAIL: could not reach BOPTEST server: {exc}")
        return 1
    print("STUB: BOPTEST request loop returned; this does not validate the test case or control response")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
