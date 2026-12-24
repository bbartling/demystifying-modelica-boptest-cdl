"""A controller for the twin server in plain Python: the Lesson 2 CDL thermostat runs here, the house runs there.

  python labs/tutorial14/examples/cdl_controller.py --url http://127.0.0.1:5010 --minutes 1440

Any language that can send JSON can do the same. The server never sees which one it is.
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.request

BAND_K = 0.5  # HeatingThermostat.mo: on above +0.5 K, off below -0.5 K, otherwise keep the last call
MARGIN_K = 2.0  # a call opens the setpoint by this much, so the unit runs at full capacity


def request(url: str, body: dict | None = None) -> dict:
    data = None if body is None else json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data, {"Content-Type": "application/json"}), timeout=60) as r:
        return json.load(r)


def hysteresis(error_k: float, before: bool) -> bool:
    return True if error_k > BAND_K else False if error_k < -BAND_K else before


def commands(heat_c: float, cool_c: float, heating: bool, cooling: bool) -> dict:
    return {"heating_setpoint_c": heat_c + (MARGIN_K if heating else -MARGIN_K), "cooling_setpoint_c": cool_c + (-MARGIN_K if cooling else MARGIN_K),
            "unit_enable": int(heating or cooling)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:5010")
    ap.add_argument("--minutes", type=int, default=1440)
    ap.add_argument("--start", default="now", help="now, MM-DD or MM-DDTHH:MM")
    ap.add_argument("--heat", type=float, default=20.0)
    ap.add_argument("--cool", type=float, default=22.0)
    args = ap.parse_args()
    runs = args.url.rstrip("/") + "/v1/runs"
    run = request(runs, {"clock_mode": "external", "duration_s": args.minutes * 60, "config": {"start_at": args.start}})["run_id"]
    try:
        while (status := request(f"{runs}/{run}"))["status"] != "ready":
            if status["status"] == "failed":
                raise SystemExit("FAIL: " + status["error_text"])
            time.sleep(0.2)
        zone = next(v["value"] for v in request(f"{runs}/{run}/values?point=zone_temp_c"))
        heating = cooling = False
        zones, calls, begin = [], 0, time.perf_counter()
        for _ in range(args.minutes):
            heating, cooling = hysteresis(args.heat - zone, heating), hysteresis(zone - args.cool, cooling)
            step = request(f"{runs}/{run}/advance", {"wait": True, "inputs": commands(args.heat, args.cool, heating, cooling)})
            zone = step["result"]["points"]["zone_temp_c"]
            zones.append(zone)
            calls += heating or cooling
        took = time.perf_counter() - begin
        print(f"PASS: {args.minutes} simulated minutes in {took:.1f} s, zone {min(zones):.1f} to {max(zones):.1f} C, unit called {100 * calls / args.minutes:.0f} % of the time")
    finally:
        request(f"{runs}/{run}/stop", {})


if __name__ == "__main__":
    main()
