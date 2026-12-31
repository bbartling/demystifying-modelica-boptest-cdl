"""A made edge device for any published building: it reads the graph, commands every zone and reads back what the simulation did.

  python energyplus-twin/examples/buildings/mock_edge.py --url http://127.0.0.1:5010 --minutes 120

It knows no zone, no product and no BACnet point beforehand. Everything comes from GET /api/model/graph: which points can be written, their units
and limits, and the point that reads each command back. It owns the run, sends one group of commands each simulated minute with its own key, and
steps the clock itself. In the first half the rooms are kept, in the second half they may cool down. It starts its own run and stops it. A command
that was taken is not a room that became warm: both are printed.
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
import urllib.error
import urllib.request
import uuid
from typing import Any

KEEP, SETBACK = (21.0, 24.0), (16.0, 28.0)


class Edge:
    def __init__(self, base: str, token: str = ""):
        self.base, self.name = base.rstrip("/"), f"mock-edge-{uuid.uuid4().hex[:8]}"
        self.token = {"Authorization": f"Bearer {token}"} if token else {}

    def ask(self, path: str, body: Any = None, owner: str | None = None, key: str = "") -> Any:
        headers = {"Content-Type": "application/json", **self.token, **({"X-Control-Owner": owner} if owner else {}), **({"Idempotency-Key": key} if key else {})}
        request = urllib.request.Request(self.base + path, json.dumps(body).encode() if body is not None else None, headers)
        try:
            with urllib.request.urlopen(request, timeout=120) as answer:
                return json.load(answer)
        except urllib.error.HTTPError as exc:
            exc.msg = f"{exc.msg}, {path}: {exc.read().decode(errors='replace')[:400]}"
            raise


def plan(graph: dict[str, Any]) -> list[dict[str, Any]]:
    """One row for each zone with both setpoints: what to write, and where its answer can be read."""
    zones: dict[str, dict[str, Any]] = {}
    for p in graph["points"]:
        if p.get("writable") and p["name"].endswith(("heating_setpoint_c", "cooling_setpoint_c")) and str(p.get("object", "")).startswith("zone:"):
            zones.setdefault(p["object"], {})["heat" if "heating" in p["name"] else "cool"] = p
    rows = [{"zone": z, **pair, "air": next((p["name"] for p in graph["points"] if p.get("object") == z and p["name"].endswith((".temp_c", "zone_temp_c"))), None)} for z, pair in zones.items() if len(pair) == 2]
    if not rows:
        raise SystemExit("FAIL: this model has no zone with two setpoints that can be written")
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:5010")
    ap.add_argument("--token", default="")
    ap.add_argument("--minutes", type=int, default=120)
    ap.add_argument("--start", default="01-21T06:00")
    args = ap.parse_args(argv)
    edge = Edge(args.url, args.token)
    rows = plan(edge.ask("/api/model/graph"))
    run = edge.ask("/api/runs", {"clock_mode": "external", "control_owner": edge.name, "config": {"start_at": args.start}}, key=str(uuid.uuid4()))["run_id"]
    try:
        while (state := edge.ask(f"/api/runs/{run}"))["status"] in ("starting", "queued"):
            time.sleep(0.05)
        if state["status"] == "failed":
            raise SystemExit(f"FAIL: {state.get('error')}")
        print(f"{edge.name}: {len(rows)} zones, run {run}")
        try:  # somebody else must not be able to take over
            edge.ask(f"/api/runs/{run}/inputs", {"inputs": {rows[0]["heat"]["name"]: 30.0}}, owner="another-client", key=str(uuid.uuid4()))
            raise SystemExit("FAIL: another client could write")
        except urllib.error.HTTPError as exc:
            if exc.code not in (403, 409, 423):
                raise
            print(f"another client was refused ({exc.code})")
        wrong, unread, took, air = 0, 0, [], []
        for minute in range(args.minutes):
            heat, cool = KEEP if minute < args.minutes // 2 else SETBACK
            began = time.perf_counter()
            edge.ask(f"/api/runs/{run}/inputs", {"inputs": {p["name"]: v for r in rows for p, v in ((r["heat"], heat), (r["cool"], cool))}}, owner=edge.name, key=str(uuid.uuid4()))
            edge.ask(f"/api/runs/{run}/advance", {"steps": 1, "wait": True}, owner=edge.name)
            values = {v["point_name"]: v for v in edge.ask(f"/api/runs/{run}/values?source=engine&limit=10000")}
            took.append((time.perf_counter() - began) * 1000)
            for r in rows:
                for p, v in ((r["heat"], heat), (r["cool"], cool)):
                    seen = values.get(p["senses"] or "", {}).get("value")
                    unread += seen is None
                    wrong += seen is not None and abs(seen - v) > 0.01
            temps = [values[r["air"]]["value"] for r in rows if r["air"] in values]
            air.append(statistics.mean(temps) if temps else None)
        took.sort()
        print(f"commands: {2 * len(rows) * args.minutes} sent, {wrong} read back with another value, {unread} without a reading")
        print(f"rooms: on average {air[0]:.2f} °C at first, {air[args.minutes // 2 - 1]:.2f} °C when the setback began, {air[-1]:.2f} °C at the end")
        print(f"a minute with its commands and readings: p50 {statistics.median(took):.0f} ms, p95 {took[int(0.95 * (len(took) - 1))]:.0f} ms, max {took[-1]:.0f} ms")
        if wrong or unread:
            raise SystemExit("FAIL: a command was not read back")
        print("PASS")
        return 0
    finally:
        edge.ask(f"/api/runs/{run}/stop", {}, owner=edge.name)


if __name__ == "__main__":
    raise SystemExit(main())
