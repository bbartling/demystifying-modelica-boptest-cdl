"""Does a forecast that is fed minute by minute stay on time, and what grows while it runs? Everything here is synthetic.

    python examples/scale/soak.py paced --minutes 120 --out DIR        real time: one minute of the run takes one minute
    python examples/scale/soak.py accelerated --days 3 --out DIR       an injected clock: simulated days, as fast as the computer can

The building is the made two-zone one of examples/forecast/synthetic.py and the source is the history API double of examples/sources.
inbox.Follower and inbox.LiveForecaster decide each minute, as library calls: the HTTP service has no route for them. Both runs inject
a source that is down, a process that is restarted and a source clock that steps. DIR must be new or empty; progress.jsonl and
status.json in it say how far the run is, report.json and report.md how it ended. Needs EnergyPlus (ENERGYPLUS_DIR).
"""
from __future__ import annotations

import argparse
import bisect
import ctypes
import datetime as dt
import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Mapping

LAB = Path(__file__).resolve().parents[2]
for _folder in (LAB, LAB / "examples" / "sources", LAB / "examples" / "forecast"):
    if str(_folder) not in sys.path:
        sys.path.append(str(_folder))

import http_double  # noqa: E402
import synthetic  # noqa: E402
from twin_server import forecast, inbox, model  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402
from twin_server.store import SqliteRepository  # noqa: E402

UTC, STEP = dt.timezone.utc, dt.timedelta(minutes=1)
DOWN_MINUTES, KILL_FOR_S, STEP_S, STEP_MINUTES, SAMPLE_S, SEED = 5, 150, 90, 2, 5.0, 7
PACED, FAST = "paced (real time)", "accelerated (injected clock, not real time)"


# --- what a process tree uses ------------------------------------------------------------------------------------------------------
if os.name == "nt":
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateToolhelp32Snapshot.restype = _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    for _name in ("CloseHandle", "Process32FirstW", "Process32NextW", "K32GetProcessMemoryInfo", "GetProcessHandleCount", "GetProcessTimes", "TerminateProcess"):
        getattr(_k32, _name).argtypes = None

    class _Entry(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t), ("module", wintypes.DWORD),
                    ("threads", wintypes.DWORD), ("parent", wintypes.DWORD), ("priority", ctypes.c_long), ("flags", wintypes.DWORD), ("exe", wintypes.WCHAR * 260)]

    class _Memory(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [(n, ctypes.c_size_t) for n in
                    ("peak_working", "working", "peak_paged", "paged", "peak_nonpaged", "nonpaged", "pagefile", "peak_pagefile", "private")]

    def _processes() -> dict[int, tuple[int, int]]:
        """pid -> parent, threads."""
        snap = wintypes.HANDLE(_k32.CreateToolhelp32Snapshot(2, 0))
        entry, out = _Entry(size=ctypes.sizeof(_Entry)), {}
        try:
            more = _k32.Process32FirstW(snap, ctypes.byref(entry))
            while more:
                out[entry.pid] = (entry.parent, entry.threads)
                more = _k32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            _k32.CloseHandle(snap)
        return out

    def _look(pid: int) -> tuple[float, int, int] | None:
        """Private bytes, handles and the time the process was made."""
        handle = _k32.OpenProcess(0x1000 | 0x10, False, pid)
        if not handle:
            return None
        handle = wintypes.HANDLE(handle)
        try:
            memory, count, times = _Memory(cb=ctypes.sizeof(_Memory)), wintypes.DWORD(), [wintypes.FILETIME() for _ in range(4)]
            if not _k32.K32GetProcessMemoryInfo(handle, ctypes.byref(memory), memory.cb) or not _k32.GetProcessTimes(handle, *map(ctypes.byref, times)):
                return None
            _k32.GetProcessHandleCount(handle, ctypes.byref(count))
            return memory.private, count.value, (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        finally:
            _k32.CloseHandle(handle)

    def _end(pid: int) -> None:
        if handle := _k32.OpenProcess(1, False, pid):
            _k32.TerminateProcess(wintypes.HANDLE(handle), 1)
            _k32.CloseHandle(wintypes.HANDLE(handle))

    def cpu_times() -> tuple[float, float]:
        idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        _k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        seconds = lambda t: ((t.dwHighDateTime << 32) | t.dwLowDateTime) / 1e7
        return seconds(idle), seconds(kernel) + seconds(user)
else:
    def _processes() -> dict[int, tuple[int, int]]:
        out = {}
        for stat in Path("/proc").glob("[0-9]*/stat"):
            try:
                rest = stat.read_text().rsplit(")", 1)[1].split()
            except OSError:
                continue
            out[int(stat.parent.name)] = (int(rest[1]), int(rest[17]))
        return out

    def _look(pid: int) -> tuple[float, int, int] | None:
        try:
            status = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines())
            made = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])
            return int(status["VmRSS"].split()[0]) * 1024, len(os.listdir(f"/proc/{pid}/fd")), made
        except (OSError, KeyError):
            return None

    def _end(pid: int) -> None:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass

    def cpu_times() -> tuple[float, float]:
        v = [int(x) / os.sysconf("SC_CLK_TCK") for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
        return v[3] + v[4], sum(v)


def tree(pid: int) -> dict[int, tuple[float, int, int]]:
    """The process and what it started: pid -> bytes, handles, threads. A child older than its parent belongs to an ended process."""
    all_ = _processes()
    first = _look(pid)
    if pid not in all_ or first is None:
        return {}
    out, todo = {}, [(pid, first)]
    while todo:
        at, (memory, handles, made) = todo.pop()
        out[at] = (memory, handles, all_[at][1])
        todo += [(child, seen) for child, (parent, _) in all_.items() if parent == at and child not in out and (seen := _look(child)) and seen[2] >= made]
    return out


def used(pid: int) -> dict[str, Any]:
    """Private memory (resident on Linux), handles or files, threads and processes of a tree."""
    found = tree(pid).values()
    return {"mb": round(sum(f[0] for f in found) / 1e6, 1), "handles": sum(f[1] for f in found), "threads": sum(f[2] for f in found), "processes": len(found)}


def end_tree(pid: int) -> None:
    for each in tree(pid):
        _end(each)


def busy_percent(before: tuple[float, float], after: tuple[float, float]) -> float | None:
    """CPU use of the whole computer between two looks, this run included."""
    total = after[1] - before[1]
    return round(100 * (1 - (after[0] - before[0]) / total), 1) if total > 0 else None


def slope_per_hour(samples: list[tuple[float, float]]) -> float | None:
    """Least squares over (seconds, value)."""
    if len(samples) < 2:
        return None
    x, y = (sum(s[i] for s in samples) / len(samples) for i in (0, 1))
    spread = sum((s - x) ** 2 for s, _ in samples)
    return round(sum((s - x) * (v - y) for s, v in samples) / spread * 3600, 3) if spread else None


def sizes(folder: Path) -> dict[str, int]:
    out = {}
    for path in sorted(folder.glob("*")):
        try:
            if path.is_file():
                out[path.name] = path.stat().st_size
        except OSError:
            pass
    return out


# --- the plan of a run -------------------------------------------------------------------------------------------------------------
def events(minutes: int) -> dict[str, tuple]:
    """When what is injected, in minutes after the first decision. A run under 10 minutes has no room for them."""
    if minutes < 10:
        return {}
    down = max(1, int(0.1 * minutes))
    kill = max(down + DOWN_MINUTES + 1, round(0.55 * minutes))
    return {"down": (down, DOWN_MINUTES), "kill": (kill, KILL_FOR_S), "step": (max(kill + 2, round(0.8 * minutes)), STEP_MINUTES, STEP_S)}


class Double(http_double.ExampleFramework):
    """The framework double of examples/sources, which can also be down and have a clock that steps."""

    def __init__(self, now: Any, rows: list[Mapping[str, Any]]):
        ms = lambda text: http_double.millis(dt.datetime.fromisoformat(text))
        items = [{"point_id": r["point"], "time_ms": ms(r["event"]), "value": r.get("value"), "status": "ok", "rev": r.get("revision", 0),
                  "received_ms": ms(r["receipt"]), "arrived_ms": ms(r["receipt"])} for r in rows]
        super().__init__(now, items)
        self.arrived = [i["arrived_ms"] for i in self.items]
        self.address, self.handler = self.server.server_address, self.server.RequestHandlerClass
        self.outages: list[tuple[int, int]] = []
        self.steps: list[tuple[int, int, int]] = []
        self.open = True

    def outage(self, begin: dt.datetime, end: dt.datetime) -> None:
        self.outages.append((http_double.millis(begin), http_double.millis(end)))

    def step(self, begin: dt.datetime, end: dt.datetime, seconds: float) -> None:
        """Between begin and end the clock of the source is ahead by `seconds`: its stamps and the time it says."""
        self.steps.append((http_double.millis(begin), http_double.millis(end), int(seconds * 1000)))

    def down(self) -> None:
        if self.open:
            self.open = False
            self.server.shutdown()
            self.server.server_close()

    def up(self) -> None:
        if not self.open:
            self.server = ThreadingHTTPServer(self.address, self.handler)
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
            self.open = True

    def close(self) -> None:
        self.down()

    def _ahead(self, at: int) -> int:
        return sum(by for begin, end, by in self.steps if begin <= at < end)

    def answer(self, path: str, query: Mapping[str, str]) -> tuple[int, dict[str, Any]]:
        now = http_double.millis(self.now())
        if any(begin <= now < end for begin, end in self.outages):
            return 503, {"error": "the source is down"}
        if path != "/api/history":
            return 404, {"error": "no such path"}
        run, _, at = query.get("page_token", f"{self.run}.0").partition(".")
        if run != str(self.run) or not at.isdigit():
            return 410, {"error": "this page token is not known any more"}
        at, size = int(at), int(query.get("page_size", 100))
        visible = bisect.bisect_right(self.arrived, now)
        page = []
        for item in self.items[at:min(at + size, visible)]:
            ahead = self._ahead(item["arrived_ms"])
            page.append({**{k: v for k, v in item.items() if k != "arrived_ms"}, "time_ms": item["time_ms"] + ahead, "received_ms": item["received_ms"] + ahead})
        return 200, {"items": page, "page_token": f"{self.run}.{at + len(page)}", "has_more": at + len(page) < visible, "server_time_ms": now + self._ahead(now)}


def source_for(url: str, header: Mapping[str, Any]) -> http_double.ExampleFrameworkSource:
    return http_double.ExampleFrameworkSource(url, header, [{**p, "id": p["point"]} for p in header["points"]])


def made_rows(adapter: Any, begin: dt.datetime, minutes: int) -> list[dict[str, Any]]:
    """Readings of the made building from `begin` on. No gaps or late rows: what goes wrong here is injected."""
    begin = begin.astimezone(synthetic.STANDARD)
    weather = synthetic.make_weather(SEED, begin, minutes)
    text = synthetic.other_building(synthetic.MODEL.read_text(encoding="utf-8"))
    states = synthetic.simulate(adapter, text, adapter.weather(), begin, minutes, weather, synthetic.schedule)
    return synthetic.readings(SEED, begin, states, weather, synthetic.schedule, trouble=False)


class Forecasts:
    """The forecasts of a run and their steps, stored as the service stores them."""

    def __init__(self, path: Path):
        self.repo = SqliteRepository(str(path))
        self.store = forecast.Store(self.repo)

    def all(self) -> list[dict[str, Any]]:
        return self.store.all()

    def live(self, adapter: Any, follower: inbox.Follower, first: dt.datetime, lead_in: int, intervals: int, key: str | None) -> tuple[inbox.LiveForecaster, str]:
        text, epw = synthetic.MODEL.read_text(encoding="utf-8"), adapter.weather()
        body = {"first_issue_at": first.isoformat(), "lead_in_minutes": lead_in, "intervals": intervals}
        run = inbox.LiveForecaster(adapter, text, epw, follower, body)
        if key is None:
            key = self.store.add({"title": first.isoformat(), "config": run.cfg, "begin": run.plan["begin"]}, {"model.idf": text.encode(), "weather.epw": epw})["forecast_id"]
        return run, key

    def chain(self, key: str) -> dict[str, Any]:
        """Each stored step follows from the one before it, and no step is missing."""
        doc = self.store.get(key)
        text, epw = (self.store.file(doc["files"][n]) for n in ("model.idf", "weather.epw"))
        before = hashlib.sha256(json.dumps([forecast.FORMAT, doc["config"], doc["begin"], model.sha256(text.decode()), hashlib.sha256(epw).hexdigest()], sort_keys=True).encode()).hexdigest()
        steps = self.store.steps(key)
        for k, step in enumerate(steps):
            stored = step.pop("chain")
            before = hashlib.sha256((before + json.dumps(step, sort_keys=True)).encode()).hexdigest()
            if step["k"] != k or before != stored:
                return {"ok": False, "steps": len(steps), "why": f"step {k} does not fit"}
        return {"ok": True, "steps": len(steps), "head": before}

    def close(self) -> None:
        self.repo.close()


def inbox_chain(path: Path, header: Mapping[str, Any]) -> dict[str, Any]:
    with inbox.Inbox(path, header, readonly=True) as box:
        began = time.perf_counter()
        try:
            found = box.verify()
        except RuntimeError as exc:
            return {"ok": False, "why": str(exc)}
        return {"ok": True, **found, "readings": box.count(), "refused": box.count("refused"), "decisions": box.count("decision"), "verify_s": round(time.perf_counter() - began, 2)}


def minute_line(k: int, record: Mapping[str, Any], box: inbox.Inbox, now: dt.datetime, step_ms: float) -> dict[str, Any]:
    issue = dt.datetime.fromisoformat(record["issue_at"])
    decision = box.decision(issue) or {}
    return {"k": k, "issue_at": record["issue_at"], "status": record["status"], "why": record["why"][:3], "decision_late_s": decision.get("late_s"),
            "stored_after_s": round((now - issue).total_seconds(), 3), "step_ms": round(step_ms, 1), "problems": decision.get("problems", [])}


def append(path: Path, doc: Mapping[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(doc) + "\n")


# --- the paced run -----------------------------------------------------------------------------------------------------------------
def worker(out: Path) -> None:
    """The process that decides. Started again after it was ended, it goes on with the same files."""
    plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))
    adapter, forecasts = EnergyPlusAdapter(), Forecasts(out / "runs.db")
    source = source_for(plan["url"], plan["header"])
    box = inbox.Inbox(out / "inbox.db", source.header)
    follower = inbox.Follower(source, box)
    known = forecasts.all()
    key = known[0]["forecast_id"] if known else None
    run, key = forecasts.live(adapter, follower, dt.datetime.fromisoformat(plan["first"]), plan["lead_in"], plan["minutes"], key)
    stored = forecasts.store.steps(key)

    def keep(k: int, record: dict, chain: str, ms: float) -> None:
        forecasts.store.keep(key, k, record, chain, ms)
        if record["status"] != "lead-in":
            append(out / "minutes.jsonl", minute_line(k, record, box, follower.clock.now(), ms))

    result = run.run(keep, stored=stored)
    (out / "result.json").write_text(json.dumps({**result, "replayed": len(stored)}), encoding="utf-8")
    forecasts.close()
    box.close()


def paced(out: Path, minutes: int = 120, lead_in: int = 720) -> dict[str, Any]:
    if not 1 <= minutes <= forecast.MAX_INTERVALS:
        raise SystemExit(f"--minutes must be 1 to {forecast.MAX_INTERVALS}: a forecast has no more")
    out = fresh(out)
    adapter = EnergyPlusAdapter()
    now = dt.datetime.now(UTC)
    first = (now + dt.timedelta(seconds=90)).replace(second=0, microsecond=0) + STEP
    begin = first - lead_in * STEP
    rows = made_rows(adapter, begin, lead_in + minutes + 3)
    double = Double(lambda: dt.datetime.now(UTC), rows)
    at = lambda minute: first + minute * STEP
    plan = events(minutes)
    if "step" in plan:
        double.step(at(plan["step"][0]), at(plan["step"][0] + plan["step"][1]), plan["step"][2])
    header = synthetic.header()
    (out / "plan.json").write_text(json.dumps({"url": double.url, "header": header, "first": first.isoformat(), "lead_in": lead_in, "minutes": minutes, "events": plan}, indent=1), encoding="utf-8")
    log = (out / "worker.log").open("ab")
    start = lambda: subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--worker", str(out)], stdout=log, stderr=subprocess.STDOUT)
    done: list[str] = []
    failures: list[str] = []
    happened: list[dict[str, Any]] = []
    samples: list[dict[str, Any]] = []
    seen: list[dict[str, Any]] = []
    read, life, child, restart_at = 0, 1, start(), None
    cpu = cpu_times()
    deadline = at(minutes) + dt.timedelta(seconds=KILL_FOR_S + 300)

    def clocks() -> dict[str, float]:
        covered = seen[-1]["minute"] if seen else 0
        return {"elapsed_s": round((dt.datetime.now(UTC) - first).total_seconds(), 1), "simulated_s": covered * 60}

    def say(kind: str, doc: Mapping[str, Any]) -> None:
        line = {**clocks(), "wall": dt.datetime.now(UTC).isoformat(timespec="seconds"), "kind": kind, **doc}
        append(out / "progress.jsonl", line)
        if kind == "event":
            happened.append(line)

    def event(name: str, what: str) -> None:
        done.append(name)
        say("event", {"event": name, "what": what})

    say("start", {"mode": PACED, "first_issue_at": first.isoformat(), "minutes": minutes, "readings": len(rows)})
    try:
        next_sample = 0.0
        while True:
            now = dt.datetime.now(UTC)
            if "down" in plan:
                if "down" not in done and now >= at(plan["down"][0]):
                    double.down()
                    event("down", f"the source refuses connections for {plan['down'][1]} minutes")
                if "up" not in done and now >= at(sum(plan["down"])):
                    double.up()
                    event("up", "the source answers again")
                if "kill" not in done and now >= at(plan["kill"][0]) and child.poll() is None:
                    end_tree(child.pid)
                    child.wait(20)
                    restart_at = now + dt.timedelta(seconds=plan["kill"][1])
                    event("kill", f"the deciding process is ended; it is started again after {plan['kill'][1]} s")
                if "step" not in done and now >= at(plan["step"][0]):
                    event("step", f"the clock of the source is {plan['step'][2]} s ahead for {plan['step'][1]} minutes")
            if restart_at and now >= restart_at:
                restart_at, life, child = None, life + 1, start()
                event("restart", "the process is started again with the same files")
            if (out / "minutes.jsonl").is_file():
                with (out / "minutes.jsonl").open(encoding="utf-8") as handle:
                    handle.seek(read)
                    while (line := handle.readline()).endswith("\n"):
                        read = handle.tell()
                        entry = json.loads(line)
                        entry["minute"] = round((dt.datetime.fromisoformat(entry["issue_at"]) - first).total_seconds() / 60) + 1
                        seen.append(entry)
                        say("minute", entry)
            if time.monotonic() >= next_sample and child.poll() is None:
                next_sample = time.monotonic() + SAMPLE_S
                sample = {**used(child.pid), "life": life, "files": sizes(out)}
                if sample["mb"] > 20:  # less is a process that is only just starting
                    samples.append({**sample, "at": time.monotonic()})
                    say("sample", sample)
                (out / "status.json").write_text(json.dumps({**clocks(), "mode": PACED, "of_minutes": minutes, "minutes_stored": len(seen), "last": seen[-1] if seen else None, "process": sample}, indent=1), encoding="utf-8")
            if child.poll() is not None and not restart_at:
                if child.returncode or not (out / "result.json").is_file():
                    failures.append(f"the deciding process ended with {child.returncode}: {tail(out / 'worker.log')}")
                break
            if now > deadline:
                failures.append("the run did not end in time")
                break
            time.sleep(0.5)
    finally:
        if child.poll() is None:
            end_tree(child.pid)
            child.wait(20)
        double.close()
        log.close()
    result = json.loads((out / "result.json").read_text(encoding="utf-8")) if (out / "result.json").is_file() else None
    lives = {}
    for number in sorted({s["life"] for s in samples}):
        mine = [s for s in samples if s["life"] == number]
        steady = [s for s in mine if s["at"] >= mine[0]["at"] + 60] or mine
        lives[number] = {"samples": len(mine), "seconds": round(mine[-1]["at"] - mine[0]["at"]), "mb_first": steady[0]["mb"], "mb_last": mine[-1]["mb"], "mb_peak": max(s["mb"] for s in mine),
                         "mb_per_hour_after_first_minute": slope_per_hour([(s["at"], s["mb"]) for s in steady]), "handles_first": steady[0]["handles"], "handles_last": mine[-1]["handles"],
                         "handles_per_hour": slope_per_hour([(s["at"], s["handles"]) for s in steady]), "processes": mine[-1]["processes"]}
    return finish(out, header, {"mode": PACED, "first_issue_at": first.isoformat(), "planned_minutes": minutes, **clocks(), "events": happened, "processes": lives,
                                "cpu_percent_whole_computer": busy_percent(cpu, cpu_times()), "result": result, "failures": failures}, seen, minutes)


# --- the accelerated run -----------------------------------------------------------------------------------------------------------
class Clock:
    def __init__(self, at: dt.datetime):
        self.t = at

    def now(self) -> dt.datetime:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += dt.timedelta(seconds=seconds)


def accelerated(out: Path, days: int = 3, minutes_per_day: int = 1440, lead_in: int = 720) -> dict[str, Any]:
    """One forecast a day, because a forecast has at most MAX_INTERVALS minutes; all of them read the same inbox."""
    out = fresh(out)
    began, cpu = time.perf_counter(), cpu_times()
    adapter, forecasts = EnergyPlusAdapter(), Forecasts(out / "runs.db")
    zero = dt.datetime(2026, 7, 13, tzinfo=synthetic.STANDARD)
    total = days * minutes_per_day
    at = lambda minute: zero + minute * STEP
    clock = Clock(at(-lead_in) - dt.timedelta(seconds=5))
    rows = made_rows(adapter, at(-lead_in), lead_in + total + 3)
    made_s = time.perf_counter() - began
    double = Double(clock.now, rows)
    plan = events(total)
    if plan:
        double.outage(at(plan["down"][0]), at(sum(plan["down"])))
        double.step(at(plan["step"][0]), at(plan["step"][0] + plan["step"][1]), plan["step"][2])
    header = synthetic.header()
    seen: list[dict[str, Any]] = []
    happened, per_day, keys, failures, samples = [], [], [], [], []
    restarted = not plan
    clocks = lambda: {"elapsed_s": round(time.perf_counter() - began, 1), "simulated_s": len(seen) * 60}

    def say(kind: str, doc: Mapping[str, Any]) -> None:
        append(out / "progress.jsonl", {**clocks(), "kind": kind, **doc})

    say("start", {"mode": FAST, "days": days, "minutes_per_day": minutes_per_day, "readings": len(rows)})
    try:
        for day in range(days):
            start, key, steps_ms = time.perf_counter(), None, []
            while True:
                source = source_for(double.url, header)
                box = inbox.Inbox(out / "inbox.db", source.header, clock=clock)
                follower = inbox.Follower(source, box, clock)
                run, key = forecasts.live(adapter, follower, at(day * minutes_per_day), lead_in, minutes_per_day, key)
                stop = threading.Event()

                def keep(k: int, record: dict, chain: str, ms: float) -> None:
                    nonlocal restarted
                    forecasts.store.keep(key, k, record, chain, ms)
                    steps_ms.append(ms)
                    if record["status"] == "lead-in":
                        return
                    line = minute_line(k, record, box, clock.now(), ms)
                    line["minute"] = len(seen) + 1
                    seen.append(line)
                    if line["minute"] % 60 == 0 or line["status"] != "issued" or line["problems"]:
                        say("minute", line)
                    if len(seen) % 240 == 0 or len(seen) == 1:
                        sample = {**used(os.getpid()), "files": sizes(out)}
                        samples.append((len(seen) * 60, sample["mb"]))
                        say("sample", sample)
                        (out / "status.json").write_text(json.dumps({**clocks(), "mode": FAST, "of_minutes": total, "minutes_stored": len(seen)}), encoding="utf-8")
                    if not restarted and len(seen) >= plan["kill"][0]:
                        restarted = True
                        stop.set()

                try:
                    run.run(keep, stop, forecasts.store.steps(key))
                    box.close()
                    break
                except forecast.Interrupted:
                    box.close()
                    clock.sleep(KILL_FOR_S)
                    happened.append({**clocks(), "event": "restart", "what": f"the objects are dropped and made again {KILL_FOR_S} simulated seconds later (no process was ended)"})
                    say("event", happened[-1])
            keys.append(key)
            wall = time.perf_counter() - start
            ms = sorted(steps_ms)
            per_day.append({"day": day + 1, "elapsed_s": round(wall, 1), "steps_computed": len(ms), "step_ms_p50": round(ms[len(ms) // 2], 1), "step_ms_max": round(ms[-1], 1),
                            "elapsed_ms_per_minute": round(1000 * wall / (minutes_per_day + lead_in), 1), "inbox_mb": round(sizes(out).get("inbox.db", 0) / 1e6, 2)})
            say("day", per_day[-1])
    except Exception as exc:  # noqa: BLE001 - the report must say what ended the run
        failures.append(f"{type(exc).__name__}: {str(exc)[:500]}")
    finally:
        double.close()
    if plan:
        happened = [{"event": "down", "what": f"source down for minutes {plan['down'][0]} to {sum(plan['down'])} (simulated)"}, *happened,
                    {"event": "step", "what": f"source clock {plan['step'][2]} s ahead from minute {plan['step'][0]} for {plan['step'][1]} minutes (simulated)"}]
    forecasts.close()
    return finish(out, header, {"mode": FAST, "days": days, "minutes_per_day": minutes_per_day, **clocks(), "made_readings_s": round(made_s, 1), "events": happened, "per_day": per_day,
                                "memory_mb": [s[1] for s in samples], "mb_per_simulated_hour": slope_per_hour(samples), "cpu_percent_whole_computer": busy_percent(cpu, cpu_times()),
                                "failures": failures}, seen, total, keys)


# --- the report --------------------------------------------------------------------------------------------------------------------
def fresh(out: Path) -> Path:
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise SystemExit(f"{out} is not empty; give a new folder, so that no earlier evidence is mixed in")
    return out


def tail(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")[-1500:] if path.is_file() else ""


def spread(values: list[float]) -> dict[str, float] | None:
    if not values:
        return None
    v = sorted(values)
    return {"n": len(v), "p50": v[len(v) // 2], "p95": v[int(0.95 * (len(v) - 1))], "max": v[-1]}


def finish(out: Path, header: Mapping[str, Any], report: dict[str, Any], seen: list[dict[str, Any]], planned: int, keys: list[str] | None = None) -> dict[str, Any]:
    stored = {s["minute"] for s in seen}
    missed = [s for s in seen if any(w.startswith("missed") for w in s["why"])]
    report |= {"steps_judged": len(stored), "never_stored_minutes": planned - len(stored), "missed_minutes": len(missed), "missed_at": [s["minute"] for s in missed][:50],
               "withheld_minutes": sum(s["status"] == "withheld" for s in seen), "decision_late_s": spread([s["decision_late_s"] for s in seen if s["decision_late_s"] is not None]),
               "stored_after_decision_time_s": spread([s["stored_after_s"] for s in seen]), "step_ms": spread([s["step_ms"] for s in seen]),
               "problems_seen": sorted({p.split(":")[0] if p.startswith("the source could not") else p for s in seen for p in s["problems"]})[:20], "files_bytes": sizes(out)}
    if report["mode"] == FAST:  # the injected clock stands still while the computer works, so it can say nothing about delay
        report["decision_late_s"] = report["stored_after_decision_time_s"] = None
    if (out / "inbox.db").is_file():
        report["inbox_chain"] = inbox_chain(out / "inbox.db", source_for("http://127.0.0.1:1", header).header)
    if (out / "runs.db").is_file():
        forecasts = Forecasts(out / "runs.db")
        report["forecast_chains"] = [forecasts.chain(k) for k in (keys or [d["forecast_id"] for d in forecasts.all()])]
        forecasts.close()
    (out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    lines = [f"# Soak: {report['mode']}", "", f"Elapsed {report['elapsed_s']} s of this computer's clock; simulated {report['simulated_s']} s of building time. Synthetic data.", ""]
    lines += [f"- {k}: {json.dumps(v)}" for k, v in report.items() if k not in ("mode", "elapsed_s", "simulated_s", "result")]
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        worker(Path(sys.argv[2]))
        return 0
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=("paced", "accelerated"))
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--minutes", type=int, default=120, help="paced: decisions, one a minute of real time")
    ap.add_argument("--days", type=int, default=3, help="accelerated: simulated days")
    ap.add_argument("--lead-in", type=int, default=720)
    a = ap.parse_args()
    report = paced(a.out, a.minutes, a.lead_in) if a.mode == "paced" else accelerated(a.out, a.days, lead_in=a.lead_in)
    print(json.dumps({k: v for k, v in report.items() if k != "result"}, indent=2))
    broken = report["failures"] or not report.get("inbox_chain", {}).get("ok") or not all(c["ok"] for c in report.get("forecast_chains", [])) or report["never_stored_minutes"]
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
