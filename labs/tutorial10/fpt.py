"""Lesson 10 functional performance test (FPT) of the CDL thermostat through the Normal Framework API.

  NF_URL=http://<bosspi>:8090 python fpt.py --boptest http://<windows-lan-ip>:5000

The script only calls Normal Framework (/api/v1/apps/boptest-twin/hooks/...). NF's hook calls BOPTEST.
Checks, each printed PASS/FAIL:
  1 NF hook starts a BOPTEST 0.9 session on the peak heating day
  2 CDL heating call turns ON when the zone is more than 0.5 K below the heating setpoint
  3 setpoint step: raising the heating setpoint makes the zone warmer than the setback run
  4 override and release: release returns the setpoint to the BOPTEST baseline controller
  5 NF virtual points match the hook results (Unity reads these points)
  6 BOPTEST KPI discomfort and energy are finite; session stops cleanly
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

APP = "boptest-twin"
RESULTS = Path(__file__).resolve().parent / "results"


class NF:
    def __init__(self, url: str):
        self.url = url.rstrip("/")
        self.token = os.environ.get("NF_TOKEN", "")

    def call(self, method: str, path: str, body=None):
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read().decode()
            return json.loads(raw) if raw.strip() else {}

    def hook(self, args: dict, timeout_s: float = 900) -> dict:
        """Trigger the hook and wait for its run result."""
        trig = self.call("POST", f"/api/v1/apps/{APP}/hooks/{APP}", {k: str(v) for k, v in args.items()})
        pid = str(trig.get("pid", ""))
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            runs = self.call("GET", f"/api/v1/apps/{APP}/hooks/{APP}/runs?page_size=5&include_results=true").get("runs", [])
            for run in runs:
                if pid and str(run.get("pid", "")) != pid:
                    continue
                if run.get("state") in ("STATE_SUCCESS", "STATE_FAILED", "STATE_ABORTED"):
                    if run["state"] != "STATE_SUCCESS":
                        raise RuntimeError(f"hook {args} {run['state']}: {run.get('results') or run.get('error')}")
                    result = run.get("results", run.get("result"))
                    return json.loads(result) if isinstance(result, str) else (result or {})
            time.sleep(1)
        raise TimeoutError(f"hook {args} did not finish")

    def points(self) -> dict:
        found = {}
        page = self.call("GET", "/api/v1/point/points?layer=automation&page_size=200")
        for p in page.get("points", []):
            lv = p.get("latestValue") or {}
            for key in ("double", "real", "int", "value"):
                if lv.get(key) is not None:
                    found[str(p.get("name"))] = float(lv[key])
                    break
        return found


class Report:
    def __init__(self):
        self.checks = []

    def check(self, name: str, ok: bool, detail: str) -> None:
        self.checks.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})
        print(f"{'PASS' if ok else 'FAIL'}: {name} - {detail}", flush=True)

    @property
    def ok(self) -> bool:
        return all(c["result"] == "PASS" for c in self.checks)


def run_steps(nf: NF, n: int) -> list[dict]:
    out = []
    for _ in range(n):
        out.append(nf.hook({"action": "step"}))
    return out


def fpt(nf: NF, boptest_url: str, hours: float = 6.0) -> Report:
    rep = Report()
    steps = int(hours * 4)
    start = nf.hook({"action": "start", "boptest_url": boptest_url, "mode": "cdl", "heat_sp_c": 21})
    rep.check("1 NF starts BOPTEST session", start.get("status") == "running" and bool(start.get("testid")),
              f"status={start.get('status')} testid={start.get('testid')}")

    cdl = run_steps(nf, steps)
    cold = [r for r in cdl if r["points"]["bop_zone_temp_c"] < 20.5]
    rep.check("2 CDL heating call ON below setpoint - 0.5 K",
              bool(cold) and all(r["points"]["bop_cdl_heating"] == 1 for r in cold),
              f"{len(cold)} samples below 20.5 C, heating calls={sorted({r['points']['bop_cdl_heating'] for r in cold})}")
    cdl_zone_end = cdl[-1]["points"]["bop_zone_temp_c"]

    nf.hook({"action": "start", "boptest_url": boptest_url, "mode": "setback", "heat_sp_c": 21})
    setback = run_steps(nf, steps)
    setback_end = setback[-1]["points"]["bop_zone_temp_c"]
    rep.check("3 setpoint step response", cdl_zone_end > setback_end + 1.0,
              f"after {hours:g} h: CDL zone {cdl_zone_end:.2f} C vs setback zone {setback_end:.2f} C")

    held = nf.hook({"action": "step"})["points"]
    nf.hook({"action": "release"})
    released = run_steps(nf, 2)[-1]["points"]
    nf.hook({"action": "stop"})
    rep.check("4 override release returns baseline control",
              held["bop_override_active"] == 1 and released["bop_override_active"] == 0
              and abs(released["bop_setpoint_c"] - released["bop_baseline_setpoint_c"]) < 0.01,
              f"held: overwrite active={held['bop_override_active']} setpoint {held['bop_setpoint_c']} C; "
              f"released: overwrite active={released['bop_override_active']} setpoint {released['bop_setpoint_c']} C "
              f"= baseline {released['bop_baseline_setpoint_c']} C")

    nf.hook({"action": "start", "boptest_url": boptest_url, "mode": "baseline"})
    run_steps(nf, steps)
    status = nf.hook({"action": "status"})
    pts = nf.points()
    diffs = {k: (v, pts.get(k)) for k, v in status["points"].items()
             if v is not None and (pts.get(k) is None or abs(pts[k] - v) > 1e-3)}
    rep.check("5 NF virtual points match hook results", not diffs, f"mismatches: {diffs or 'none'}")

    kpi = nf.hook({"action": "kpi"}).get("kpi") or {}
    stop = nf.hook({"action": "stop"})
    finite = all(isinstance(kpi.get(k), (int, float)) for k in ("ener_tot", "tdis_tot"))
    rep.check("6 KPI finite and session stopped", finite and stop.get("status") == "stopped",
              f"baseline KPI ener_tot={kpi.get('ener_tot')} kWh/m2 tdis_tot={kpi.get('tdis_tot')} Kh/zone; stop={stop.get('status')}")
    return rep


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--nf", default=os.environ.get("NF_URL", "http://127.0.0.1:8090"))
    ap.add_argument("--boptest", default=os.environ.get("BOPTEST_URL", "http://127.0.0.1:5000"),
                    help="BOPTEST URL as reachable from Normal Framework")
    ap.add_argument("--hours", type=float, default=6.0)
    args = ap.parse_args()
    rep = fpt(NF(args.nf), args.boptest, args.hours)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "fpt_report.json").write_text(json.dumps(rep.checks, indent=2), encoding="utf-8")
    print(("PASS" if rep.ok else "FAIL") + f": Lesson 10 FPT {sum(c['result'] == 'PASS' for c in rep.checks)}/{len(rep.checks)} checks passed")
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main())
