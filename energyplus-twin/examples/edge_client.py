"""Minimal external controller: hold comfort setpoints on a realtime twin run.

The twin service steps EnergyPlus on its own (default 600 s). Refresh inputs before
they go stale so actuators stay under your control; otherwise the IDF takes over.

  python energyplus-twin/examples/edge_client.py --url http://127.0.0.1:5010 --minutes 20

For the Lesson 2 CDL thermostat as a client, use examples/cdl_controller.py instead.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
import urllib.error
import urllib.request


def _read(url: str, timeout: float = 30.0) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read())


def _post(url: str, body: dict, *, idem: str | None = None, timeout: float = 30.0) -> dict:
    headers = {"Content-Type": "application/json"}
    if idem:
        headers["Idempotency-Key"] = idem
    req = urllib.request.Request(url, json.dumps(body).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", default="http://127.0.0.1:5010", help="Twin base URL")
    p.add_argument("--minutes", type=int, default=30, help="Simulated wall-clock duration")
    p.add_argument("--heat", type=float, default=21.0, help="heating_setpoint_c")
    p.add_argument("--cool", type=float, default=24.0, help="cooling_setpoint_c")
    args = p.parse_args(argv)
    base = args.url.rstrip("/")

    for attempt in range(30):
        try:
            if not _read(f"{base}/health")["ok"]:
                raise OSError("health not ok")
            break
        except (OSError, urllib.error.URLError, KeyError):
            time.sleep(1)
    else:
        print("FAIL: twin not healthy at", base, file=sys.stderr)
        return 1

    run = _post(
        f"{base}/api/runs",
        {
            "clock_mode": "realtime",
            "duration_s": max(60, args.minutes * 60),
            "controller_id": "energyplus_builtin",
            "inputs": {"heating_setpoint_c": args.heat, "cooling_setpoint_c": args.cool},
        },
        idem=f"edge-run-{uuid.uuid4()}",
    )
    run_id = run["run_id"]
    step_s = int(run.get("step_seconds") or 600)
    print(f"run {run_id}: realtime, step {step_s} s, heat {args.heat} C, cool {args.cool} C")

    deadline = time.time() + args.minutes * 60 + step_s * 2
    last = ""
    while time.time() < deadline:
        st = _read(f"{base}/api/runs/{run_id}")
        if st.get("finished") or st.get("status") in ("completed", "failed", "stopped"):
            print("finished", st.get("status"), "steps", st.get("step_index"))
            return 0 if st.get("status") == "completed" else 1
        msg = f"sim {st.get('sim_time_s', 0)} s, progress {st.get('progress_pct', 0):.1f}%"
        if msg != last:
            print(msg)
            last = msg
        _post(
            f"{base}/api/runs/{run_id}/inputs",
            {"inputs": {"heating_setpoint_c": args.heat, "cooling_setpoint_c": args.cool}},
            idem=str(uuid.uuid4()),
        )
        time.sleep(max(5.0, step_s * 0.85))
    print("FAIL: timed out waiting for run", run_id, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())