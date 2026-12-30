"""What the made buildings cost a server: reading, checking, starting and simulating minute by minute, with more and more surface points.

  python energyplus-twin/examples/buildings/measure.py results.json --minutes 240

It starts its own server on a free port of this computer with stores in a temporary folder, and stops it. The first call of a route is `cold`, the median
of the next five is `warm`; the server keeps the last few answers. A minute step is the whole call: engine, points, store and HTTP. The deadline is
one second, as for a day that runs sixty times as fast as the clock. In real time a step has sixty. Run it on a quiet computer.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[2]), str(HERE.parent)]

import make  # noqa: E402

READS = {"model text": "/api/model/export", "geometry": "/api/model/geometry", "graph": "/api/model/graph", "air and water": "/api/model/flow", "plausibility": "/api/model/plausibility", "physics": "/api/model/physics", "engineering report": "/api/model/engineering-report"}
START = "01-21T06:00"


class Server:
    def __init__(self, folder: Path, port: int):
        self.base, self.folder = f"http://127.0.0.1:{port}", folder
        env = {**os.environ, "TWIN_DB": str(folder / "runs.db"), "TWIN_MODEL_DB": str(folder / "models.db"), "TEMP": str(folder), "TMP": str(folder), "TMPDIR": str(folder)}
        self.log = open(folder / "server.log", "w", encoding="utf-8")
        began = time.perf_counter()
        self.process = subprocess.Popen([sys.executable, "-m", "uvicorn", "twin_server.api:app", "--host", "127.0.0.1", "--port", str(port), "--no-access-log"], cwd=HERE.parents[2], env=env, stdout=self.log, stderr=self.log)
        while True:
            try:
                self.ask("/health")
                break
            except OSError:
                if self.process.poll() is not None or time.perf_counter() - began > 60:
                    self.close()  # it may run and not be healthy, for example without EnergyPlus
                    raise SystemExit("FAIL: the server did not start, or found no EnergyPlus; set ENERGYPLUS_DIR") from None
                time.sleep(0.05)
        self.start_s = round(time.perf_counter() - began, 2)

    def ask(self, path: str, body: Any = None, method: str | None = None) -> Any:
        return json.loads(self.raw(path, body, method))

    def raw(self, path: str, body: Any = None, method: str | None = None) -> bytes:
        request = urllib.request.Request(self.base + path, json.dumps(body).encode() if body is not None else None, {"Content-Type": "application/json"}, method=method or ("POST" if body is not None else "GET"))
        with urllib.request.urlopen(request, timeout=1500) as answer:
            return answer.read()

    def memory_mb(self) -> dict[str, float]:
        """Working set of the server and of its newest engine process, now and at most."""
        if os.name == "nt":
            script = "Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,WorkingSetSize,PeakWorkingSetSize | ConvertTo-Json -Compress"
            rows = json.loads(subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, check=True).stdout)
            table = {r["ProcessId"]: (r["ParentProcessId"], r["WorkingSetSize"] / 1e6, r["PeakWorkingSetSize"] * 1024 / 1e6) for r in rows}
        else:
            table = {}
            for p in Path("/proc").glob("[0-9]*"):
                try:
                    f = dict(line.split(":", 1) for line in (p / "status").read_text().splitlines() if ":" in line)
                    table[int(p.name)] = (int(f["PPid"]), int(f.get("VmRSS", "0 kB").split()[0]) / 1e3, int(f.get("VmHWM", "0 kB").split()[0]) / 1e3)
                except (OSError, ValueError, KeyError):
                    continue
        mine, more = {self.process.pid}, True
        while more:
            more = {i for i, (parent, _, _) in table.items() if parent in mine} - mine
            mine |= more
        big = sorted(((now, most, i) for i, (_, now, most) in table.items() if i in mine), reverse=True)
        return {"all_processes": round(sum(b[0] for b in big), 1), "largest_process": round(big[0][0], 1), "largest_process_peak": round(big[0][1], 1)} if big else {}

    def close(self) -> None:
        self.process.terminate()
        self.process.wait(20)
        self.log.close()


def quantiles(values: list[float]) -> dict[str, float]:
    v = sorted(values)
    return {"p50": round(statistics.median(v), 1), "p95": round(v[min(len(v) - 1, int(0.95 * len(v)))], 1), "max": round(v[-1], 1)}


def timed(call: Any) -> tuple[Any, float]:
    began = time.perf_counter()
    out = call()
    return out, round((time.perf_counter() - began) * 1000, 1)


def stored(folder: Path) -> int:
    """Bytes in use in the store. The size of its files says less: SQLite keeps free pages and a log of changes."""
    with closing(sqlite3.connect(folder / "runs.db", timeout=30)) as db:
        pages, free, size = (db.execute(f"PRAGMA {n}").fetchone()[0] for n in ("page_count", "freelist_count", "page_size"))
    return (pages - free) * size


def minutes_of(s: Server, count: int) -> dict[str, Any]:
    run, _ = timed(lambda: s.ask("/api/runs", {"clock_mode": "external", "config": {"start_at": START}}))
    began, ident = time.perf_counter(), run["run_id"]
    while (state := s.ask(f"/api/runs/{ident}"))["status"] in ("starting", "queued"):
        time.sleep(0.25)
    if state["status"] in ("failed", "error"):
        raise SystemExit(f"FAIL: {state}")
    ready, before, steps = time.perf_counter() - began, stored(s.folder), []
    for _ in range(count):
        steps.append(timed(lambda: s.ask(f"/api/runs/{ident}/advance", {"steps": 1, "wait": True}))[1])
    memory, after = s.memory_mb(), stored(s.folder)
    points = len(s.ask(f"/api/runs/{ident}/points"))
    latest = [timed(lambda: s.raw(f"/api/runs/{ident}/values?limit=10000")) for _ in range(5)]
    s.ask(f"/api/runs/{ident}/stop", {})
    return {"points": points, "ready_s": round(ready, 2), "step_ms": quantiles(steps[1:]), "first_step_ms": steps[0], "missed_1s": sum(x > 1000 for x in steps), "missed_60s": sum(x > 60000 for x in steps), "memory_mb": memory,
            "stored_kb_per_minute": round((after - before) / count / 1000, 2), "latest_values_ms": round(statistics.median(x[1] for x in latest), 1), "latest_values_kb": round(len(latest[0][0]) / 1000, 1)}


def together(s: Server, count: int, runs: int) -> dict[str, Any]:
    """The same building in several runs at the same time, each with a client of its own that asks for its next minute as soon as it has the last one."""
    before = stored(s.folder)
    with ThreadPoolExecutor(runs) as pool:
        got = list(pool.map(lambda _: minutes_of(s, count), range(runs)))
    return {"runs_together": runs, "points": got[0]["points"], "ready_s": max(g["ready_s"] for g in got), "step_ms": {k: max(g["step_ms"][k] for g in got) for k in ("p50", "p95", "max")}, "missed_1s": sum(g["missed_1s"] for g in got), "missed_60s": sum(g["missed_60s"] for g in got),
            "memory_mb": max((g["memory_mb"] for g in got), key=lambda m: m.get("all_processes", 0)), "stored_kb_per_minute": round((stored(s.folder) - before) / count / 1000, 2), "latest_values_ms": max(g["latest_values_ms"] for g in got), "latest_values_kb": got[0]["latest_values_kb"]}


def building(name: str, text: str, count: int, choices: list[dict[str, Any]], port: int, parallel: int = 1) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="twin-measure-", ignore_cleanup_errors=True) as tmp:
        s = Server(Path(tmp), port)
        try:
            kept, took = timed(lambda: s.ask("/api/model/imports", {"kind": "fresh", "model": {"name": f"{name}.idf", "text": text}}))
            staged = s.ask(f"/api/model/imports/{kept['id']}/candidate", {})
            check, checked = timed(lambda: s.ask(f"/api/model/candidates/{staged['id']}/check", {}))
            if not check["ok"]:
                raise SystemExit(f"FAIL: {name} does not pass its check: {check}")
            s.ask(f"/api/model/candidates/{staged['id']}/publish", {})
            out: dict[str, Any] = {"building": name, "text_kb": round(len(text) / 1000), "server_start_s": s.start_s, "import_ms": took, "check_ms": checked, "reads": {}, "runs": []}
            for label, path in READS.items():
                body, cold = timed(lambda path=path: s.raw(path))
                out["reads"][label] = {"kb": round(len(body) / 1000), "cold_ms": cold, "warm_ms": round(statistics.median(timed(lambda path=path: s.raw(path))[1] for _ in range(5)), 1)}
            shape = s.ask("/api/model/geometry")
            out |= {"zones": len(shape["zones"]), "surfaces": shape["totals"]["surfaces"]}
            for choice in choices:
                chosen = s.ask("/api/model/points", choice, "PUT")
                out["runs"].append({"choice": choice, "surfaces_with_points": chosen["surfaces"], **minutes_of(s, count)})
                print(f"  {name}: {json.dumps(out['runs'][-1])}", flush=True)
            if parallel > 1:  # with the last choice
                out["together"] = {"choice": choices[-1], **together(s, count, parallel)}
                print(f"  {name}: {json.dumps(out['together'])}", flush=True)
            return out
        finally:
            s.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--minutes", type=int, default=240)
    ap.add_argument("--only", nargs="*", default=["workshop", "office-2", "office-4", "stress"])
    ap.add_argument("--together", type=int, default=1, help="then as many runs at the same time, at most 3")
    ap.add_argument("--choices", choices=("none", "outside", "all"), nargs="*", help="which surfaces have points; otherwise the usual ones of the building")
    args = ap.parse_args()
    root = Path(os.environ.get("ENERGYPLUS_DIR") or r"C:\EnergyPlusV26-1-0")
    texts = {"workshop": lambda: make.workshop(1), "office-2": lambda: make.office(root, floors=2), "office-4": lambda: make.office(root, floors=4), "stress": lambda: make.stress(1), **{f"office-{n}": lambda n=n: make.office(root, floors=n) for n in (6, 8, 10, 12, 16)}}
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    doc = {"computer": {"processor": platform.processor(), "cores": os.cpu_count(), "system": platform.platform(), "python": platform.python_version()}, "minutes": args.minutes, "deadline_s": 1, "buildings": []}
    for name in args.only:
        print(name, flush=True)
        doc["buildings"].append(building(name, texts[name](), args.minutes, [{"none": NONE, "outside": OUTSIDE, "all": ALL}[c] for c in args.choices] if args.choices else CHOICES.get(name, CHOICES["*"]), port, min(3, args.together)))
        args.out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    print(f"PASS: wrote {args.out}")
    return 0


NONE, OUTSIDE, ALL = {"mode": "none"}, {"mode": "chosen", "outside": True}, {"mode": "all"}
CHOICES = {"*": [NONE, OUTSIDE, ALL], "stress": [NONE, OUTSIDE]}


if __name__ == "__main__":
    raise SystemExit(main())
