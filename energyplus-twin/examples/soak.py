"""Does the server stay on time, and does it give back memory, files and processes? Starts its own server with new databases.

    python examples/soak.py [--cycles 12] [--seconds 25] [--runs 3]

Needs EnergyPlus (ENERGYPLUS_DIR). Prints JSON, and ends with 1 when a limit is exceeded.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LAB = Path(__file__).resolve().parents[1]


def call(url: str, method: str = "GET", body: dict | None = None) -> dict:
    headers = {"Content-Type": "application/json", "Idempotency-Key": uuid.uuid4().hex}
    request = urllib.request.Request(url, None if body is None else json.dumps(body).encode(), headers, method=method)
    with urllib.request.urlopen(request, timeout=60) as answer:
        return json.loads(answer.read())


def used(pid: int) -> dict:
    """Memory, open handles or files, threads and child processes of the server."""
    if os.name == "nt":
        script = (f"$p=Get-Process -Id {pid}; $c=@(Get-CimInstance Win32_Process -Filter 'ParentProcessId={pid}').Count; "
                  "@{mb=[math]::Round($p.PrivateMemorySize64/1MB,1);handles=$p.HandleCount;threads=$p.Threads.Count;children=$c}|ConvertTo-Json")
        return json.loads(subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, check=True).stdout)
    status = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines())
    children = sum(int(p.read_text().rsplit(")", 1)[1].split()[1]) == pid for p in Path("/proc").glob("[0-9]*/stat"))
    return {"mb": round(int(status["VmRSS"].split()[0]) / 1024, 1), "handles": len(list(Path(f"/proc/{pid}/fd").iterdir())),
            "threads": int(status["Threads"]), "children": children}


def owner(port: int, started: int) -> int:
    """The process that listens. In a virtual environment on Windows, python.exe only starts the real one."""
    if os.name != "nt":
        return started
    script = f"(Get-NetTCPConnection -LocalPort {port} -State Listen).OwningProcess | Select-Object -First 1"
    return int(subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, check=True).stdout)


def spread(values: list[float]) -> dict:
    values = sorted(values)
    return {"n": len(values), "p50": round(statistics.median(values), 4), "p95": round(values[int(0.95 * (len(values) - 1))], 4), "max": round(values[-1], 4)}


def cycle(base: str) -> list[float]:
    """One run by steps: start, a command, 20 minutes, stop."""
    run = call(f"{base}/api/runs", "POST", {"clock_mode": "external", "duration_s": 7200, "config": {"start_at": "01-15"}})["run_id"]
    times = []
    for i in range(20):
        if i == 5:
            call(f"{base}/api/runs/{run}/inputs", "POST", {"inputs": {"heating_setpoint_c": 22}})
        begin = time.perf_counter()
        call(f"{base}/api/runs/{run}/advance", "POST", {"steps": 1})
        while call(f"{base}/api/runs/{run}")["step_index"] <= i:
            time.sleep(0.002)
        times.append(time.perf_counter() - begin)
    call(f"{base}/api/runs/{run}/stop", "POST")
    wait(base, run, ("stopped",))
    return times


def wait(base: str, run: str, states: tuple[str, ...], seconds: float = 60) -> dict:
    end = time.monotonic() + seconds
    while (doc := call(f"{base}/api/runs/{run}"))["status"] not in states:
        if time.monotonic() > end or doc["status"] == "failed":
            raise RuntimeError(f"run {run} is {doc['status']}: {doc.get('error')}")
        time.sleep(0.05)
    return doc


def paced(base: str, seconds: float, speed: int) -> dict:
    """A live run at `speed`: when does each minute arrive, compared with the first one?"""
    run = call(f"{base}/api/runs", "POST", {"clock_mode": "realtime", "duration_s": 86400, "config": {"speed": speed}})["run_id"]
    wait(base, run, ("running",))
    arrivals, end = {}, time.monotonic() + seconds
    while time.monotonic() < end:
        arrivals.setdefault(call(f"{base}/api/runs/{run}")["step_index"], time.monotonic())
        time.sleep(0.01)
    call(f"{base}/api/runs/{run}/stop", "POST")
    wait(base, run, ("stopped",))
    seen = sorted(k for k in arrivals if k > 0)
    interval = 60 / speed
    late = [arrivals[k] - arrivals[seen[0]] - (k - seen[0]) * interval for k in seen]
    return {"minutes": seen[-1] - seen[0] + 1, "skipped": seen[-1] - seen[0] + 1 - len(seen), "late": late, "missed": sum(x > interval for x in late)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cycles", type=int, default=12)
    ap.add_argument("--seconds", type=float, default=25)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--speed", type=int, default=120)
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="twin-soak-", ignore_cleanup_errors=True) as folder:
        scratch = Path(folder) / "tmp"
        scratch.mkdir()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        env = {k: v for k, v in os.environ.items() if not k.startswith("TWIN_")}
        env |= {"TWIN_DB": f"{folder}/runs.db", "TWIN_MODEL_DB": f"{folder}/models.db", "TEMP": str(scratch), "TMP": str(scratch),
                "TMPDIR": str(scratch), "TWIN_MAX_RUNS": str(a.runs)}
        with open(Path(folder) / "server.log", "wb") as log:
            server = subprocess.Popen([sys.executable, "-m", "uvicorn", "twin_server.api:create_app", "--factory", "--port", str(port),
                                       "--no-access-log"], cwd=LAB, env=env, stdout=log, stderr=subprocess.STDOUT)
            try:
                base = f"http://127.0.0.1:{port}"
                for _ in range(200):
                    try:
                        call(f"{base}/health")
                        break
                    except OSError:
                        time.sleep(0.1)
                pid = owner(port, server.pid)
                cycle(base)  # the first run loads what stays loaded
                before = used(pid)
                with ThreadPoolExecutor(a.runs) as pool:
                    steps = [t for times in pool.map(lambda _: cycle(base), range(a.cycles)) for t in times]
                    after = used(pid)
                    live = list(pool.map(lambda _: paced(base, a.seconds, a.speed), range(a.runs)))
                time.sleep(1)
                end, left = used(pid), sorted(p.name for p in scratch.iterdir())
            finally:
                server.terminate()
                server.wait(20)
    late = [x for r in live for x in r["late"]]
    result = {"step_s": spread(steps), "before": before, "after_cycles": after, "end": end, "temp_left": left,
              "paced": {"runs": a.runs, "speed": a.speed, "interval_s": 60 / a.speed, "minutes": sum(r["minutes"] for r in live),
                        "late_s": spread(late), "missed": sum(r["missed"] for r in live)}}
    problems = [] if before["mb"] > 20 else ["measured the wrong process"]
    if left:
        problems.append("temporary files left")
    if end["children"] > before["children"]:
        problems.append("processes left")
    if end["handles"] > before["handles"] + 40:
        problems.append("handles grow")
    if end["mb"] > before["mb"] + 60:
        problems.append("memory grows")
    if result["paced"]["missed"]:
        problems.append("minutes came late")
    print(json.dumps({**result, "problems": problems}, indent=2))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
