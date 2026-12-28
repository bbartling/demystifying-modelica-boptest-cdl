"""One thread per run: it owns the adapter state, keeps the clock and works through the queued jobs in order.

Clocks: external (a client asks for each step), realtime (one step per step_seconds of wall time, or faster with
config.speed) and batch (as fast as possible, or config.steps_per_second).
"""
from __future__ import annotations

import contextlib
import datetime as dt
import itertools
import queue
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

import os

from . import control_run, model
from .store import ACTIVE, Repository, utc_now

sys.path.insert(0, str(model.LAB))
from adapter_contract import EngineAdapter, RunConfig  # noqa: E402

DAY_S = 86400
START_WAIT_S = 15.0
RUN_FIELDS = ("status", "sim_time_s", "step_index", "progress_pct", "eta_s", "finished", "model_time", "step_ms", "error_text")


class Busy(Exception):
    """The run is in a state that does not allow this request."""


@dataclass
class Job:
    job_id: int
    run_id: str
    kind: str
    steps: int = 0
    inputs: Mapping[str, Any] = field(default_factory=dict)
    state: str = "queued"
    error_text: str | None = None
    result: dict | None = None
    done: threading.Event = field(default_factory=threading.Event)

    def public(self) -> dict:
        out = {"run_id": self.run_id, "job_id": self.job_id, "kind": self.kind, "state": self.state}
        return {**out, **({"error_text": self.error_text} if self.error_text else {}), **({"result": self.result} if self.result else {})}


class RunThread(threading.Thread):
    def __init__(self, runner: "Runner", run: dict, artifact: str):
        super().__init__(daemon=True, name="run-" + run["run_id"][:8])
        self.runner, self.run_doc, self.artifact = runner, run, artifact
        self.adapter, self.repo = runner.adapter, runner.repo
        self.run_id = run["run_id"]
        self.jobs: queue.Queue[Job] = queue.Queue()
        self.stop_job: Job | None = None
        self.stop_now = threading.Event()
        self.started = threading.Event()  # set once the engine has answered, or has failed to start
        self.lock = threading.Lock()  # guards the adapter state against input writes from the API
        self.state = None
        self.busy_s = 0.0
        self.began = 0.0

    # --- clock ---------------------------------------------------------------------------------
    def model_time(self) -> str:
        data = self.state.data
        start = data.get("start") or dt.datetime(model.MODEL_YEAR, 1, 1)
        zone = dt.timezone(dt.timedelta(hours=data.get("utc_offset_h", 0)))
        return (start + dt.timedelta(seconds=self.state.time_s)).replace(tzinfo=zone).isoformat()

    def progress(self, finished: bool = False) -> dict:
        """What a client needs to draw a clock and a progress bar."""
        run, s = self.run_doc, self.state
        total = run["duration_s"]
        left = None
        if total and s.step_index:
            rate = {"realtime": run["speed"]}.get(run["clock_mode"]) or s.time_s / max(time.monotonic() - self.began, 1e-6)
            left = round(max(total - s.time_s, 0) / rate, 1) if run["clock_mode"] != "external" else None
        return {"sim_time_s": s.time_s, "step_index": s.step_index, "model_time": self.model_time(), "finished": finished,
                "progress_pct": round(min(100.0, 100 * s.time_s / total), 1) if total else None, "eta_s": 0 if finished else left,
                "step_ms": round(1000 * self.busy_s / s.step_index, 3) if s.step_index else None}

    def at_end(self) -> bool:
        total = self.run_doc["duration_s"]
        return bool(total) and self.state.time_s >= total

    # --- work ----------------------------------------------------------------------------------
    def input_stale_s(self) -> float:
        run = self.run_doc
        cfg = run.get("config") or {}
        if cfg.get("input_stale_s") is not None:
            return float(cfg["input_stale_s"])
        env = (os.environ.get("TWIN_INPUT_STALE_S") or "").strip()
        if env:
            return float(env)
        return 3.0 * float(run["step_seconds"])

    def relinquish_if_stale(self) -> None:
        last = self.run_doc.get("last_input_at")
        if not last:
            return
        if time.time() - float(last) <= self.input_stale_s():
            return
        clear = {k: None for k in control_run.writable_keys(self.adapter)}
        self.adapter.write_points(self.state, clear)
        self.run_doc = self.repo.update_run(self.run_id, last_input_at=None)
        data = self.state.data
        if "overrides" in data:
            data["overrides"].clear()

    def step(self, inputs: Mapping[str, Any]) -> None:
        with self.lock:
            self.relinquish_if_stale()
            begin = time.perf_counter()
            result = self.adapter.advance(self.state, self.run_doc["step_seconds"], inputs)
            self.busy_s += time.perf_counter() - begin
        self.repo.add_values(self.run_id, result.step_index, self.model_time(), "engine", result.points)

    def run(self) -> None:
        run = self.run_doc
        failure = None
        try:
            self.repo.update_run(self.run_id, status="starting")
            self.state = self.adapter.start(RunConfig(self.run_id, self.artifact, self.adapter.engine, self.adapter.engine_version,
                                                      run["step_seconds"], run["clock_mode"], run["config"]))
            _, actuator = control_run.split_inputs(run.get("controller_id") or "", run.get("inputs") or {}, self.adapter)
            if actuator:
                self.adapter.write_points(self.state, actuator)
            self.repo.add_values(self.run_id, 0, self.model_time(), "engine", self.adapter.read_points(self.state))
            external = run["clock_mode"] == "external"
            self.began = time.monotonic()
            self.started.set()
            self.repo.update_run(self.run_id, status="ready" if external else "running", started_at=utc_now(), **self.progress())
            (self.external if external else self.self_clocked)()
        except Exception as exc:  # noqa: BLE001 - every failure has to reach the client
            failure = f"{type(exc).__name__}: {exc}" if not isinstance(exc, RuntimeError) else str(exc)
        finally:
            self.started.set()
            if self.state is not None:
                self.adapter.stop(self.state)
            last = self.progress(self.at_end()) if self.state is not None else {}
            self.repo.update_run(self.run_id, **{**last, "status": "failed" if failure else "stopped", "error_text": failure or self.idle_text, "eta_s": None})
            self.close_jobs(failure)

    idle_text: str | None = None

    def close_jobs(self, failure: str | None) -> None:
        self.runner.forget(self.run_id)
        while True:
            try:
                job = self.jobs.get_nowait()
            except queue.Empty:
                break
            job.state, job.error_text = "failed", failure or "the run was stopped"
            job.done.set()
        if self.stop_job:
            self.stop_job.state = "done"
            self.stop_job.done.set()

    def external(self) -> None:
        while not self.stop_now.is_set() and not self.at_end():
            try:
                job = self.jobs.get(timeout=self.runner.idle_stop_s)
            except queue.Empty:
                self.idle_text = f"stopped after {self.runner.idle_stop_s:g} s without a request"
                return
            if job.kind == "wake":
                continue
            job.state = "claimed"
            try:
                for i in range(job.steps):
                    if self.stop_now.is_set():
                        raise Busy("the run was stopped")
                    self.step(job.inputs if i == 0 else {})
                    if self.at_end():
                        break
                run = self.repo.update_run(self.run_id, status="ready", **self.progress(self.at_end()))
                job.result = {**{k: run.get(k) for k in RUN_FIELDS}, "version": run["version"], "points": dict(self.adapter.read_points(self.state))}
                job.state = "done"
            except (ValueError, KeyError, Busy) as exc:  # a refused input does not end the run
                job.state, job.error_text = "failed", str(exc).strip("'\"")
            except Exception as exc:
                job.state, job.error_text = "failed", str(exc)
                raise
            finally:
                job.done.set()

    def self_clocked(self) -> None:
        run = self.run_doc
        realtime = run["clock_mode"] == "realtime"
        pace = run["step_seconds"] / run["speed"] if realtime else (1 / run["steps_per_second"] if run["steps_per_second"] else 0)
        shown = 0.0
        first = time.monotonic()
        advances = 0
        while not self.at_end():
            if pace:
                due = first + ((self.state.time_s + run["step_seconds"]) / run["speed"] if realtime else pace * (advances + 1))
                if self.stop_now.wait(max(0.0, due - time.monotonic())):
                    return
            elif self.stop_now.is_set():
                return
            self.step({})
            advances += 1
            now = time.monotonic()
            if pace >= 0.05 or now - shown > 0.1:  # a fast run does not write its status for every step
                shown = now
                self.repo.update_run(self.run_id, **self.progress())


class Runner:
    def __init__(self, adapter: EngineAdapter, repo: Repository, max_runs: int = 3, idle_stop_s: float = 1800, keep_runs: int = 20,
                 on_pruned: Callable[[list[str]], None] | None = None):
        self.adapter, self.repo = adapter, repo
        self.max_runs, self.idle_stop_s, self.keep_runs = max_runs, idle_stop_s, keep_runs
        self.on_pruned = on_pruned
        self.threads: dict[str, RunThread] = {}
        self.ids = itertools.count(1)
        self.lock = threading.Lock()

    def forget(self, run_id: str) -> None:
        with self.lock:
            self.threads.pop(run_id, None)

    def create(self, run: dict, artifact: str) -> dict:
        with self.lock:
            if len(self.threads) >= self.max_runs:
                raise Busy(f"{self.max_runs} runs are active; stop one first (GET /api/runs?active=true)")
            doc = self.repo.add_run({**run, "status": "created", "worker_id": "in-process", "sim_time_s": 0, "step_index": 0,
                                     "progress_pct": 0 if run["duration_s"] else None, "eta_s": None, "finished": False,
                                     "model_time": None, "step_ms": None, "error_text": None})
            thread = self.threads[doc["run_id"]] = RunThread(self, doc, artifact)
        thread.start()
        pruned = self.repo.prune(self.keep_runs)
        if pruned and self.on_pruned:
            self.on_pruned(pruned)
        return doc

    def thread(self, run_id: str) -> RunThread:
        thread = self.threads.get(run_id)
        if thread is None:
            raise Busy("the run is not active")
        return thread

    def advance(self, run_id: str, steps: int, inputs: Mapping[str, Any], control_owner: str | None = None) -> Job:
        thread = self.thread(run_id)
        control_run.assert_control_owner(thread.run_doc, control_owner)
        if thread.run_doc["clock_mode"] != "external":
            raise Busy("this run keeps its own clock; only clock_mode external can be advanced")
        thread.started.wait(START_WAIT_S)
        if thread.state is None or thread.stop_now.is_set():
            raise Busy("the run is not ready yet" if thread.state is None else "the run is stopping")
        if not thread.jobs.empty():
            raise Busy("another advance is still open")
        comfort, actuator = control_run.split_inputs(thread.run_doc.get("controller_id") or "", inputs, self.adapter)
        if comfort:
            thread.run_doc = self.repo.update_run(run_id, inputs=control_run.merge_comfort(thread.run_doc.get("inputs") or {}, comfort))
        job = Job(next(self.ids), run_id, "advance", steps, actuator)
        thread.jobs.put(job)
        return job

    def write(self, run_id: str, inputs: Mapping[str, Any], control_owner: str | None = None) -> dict:
        """Store overrides. The engine uses them from the next step on."""
        thread = self.thread(run_id)
        control_run.assert_control_owner(thread.run_doc, control_owner)
        thread.started.wait(START_WAIT_S)  # a setpoint may arrive while the engine is still starting
        if thread.state is None:
            raise Busy("the run is not ready yet")
        comfort, actuator = control_run.split_inputs(thread.run_doc.get("controller_id") or "", inputs, self.adapter)
        if comfort:
            thread.run_doc = self.repo.update_run(run_id, inputs=control_run.merge_comfort(thread.run_doc.get("inputs") or {}, comfort))
        with thread.lock:
            if actuator:
                self.adapter.write_points(thread.state, actuator)
            step, ts = thread.state.step_index, thread.model_time()
            data = thread.state.data
            if "overrides" in data:
                overrides = dict(data.get("overrides") or {})
            elif "override" in data:
                ov = data["override"]
                overrides = {} if ov is None else {"u": ov}
            else:
                overrides = {k: v for k, v in actuator.items() if v is not None}
        if actuator:
            logged = {k: v for k, v in actuator.items() if v is not None}
            if logged:
                self.repo.add_values(run_id, step, ts, "override", logged)
            thread.run_doc = self.repo.update_run(run_id, inputs=thread.run_doc.get("inputs") or {}, last_input_at=time.time())
        return {
            "run_id": run_id,
            "version": thread.run_doc["version"],
            "comfort": thread.run_doc.get("inputs") or {},
            "overrides": overrides,
            "applies_from_step": step + 1,
        }

    def stop(self, run_id: str) -> Job:
        thread = self.thread(run_id)
        job = thread.stop_job or Job(next(self.ids), run_id, "stop")
        thread.stop_job = job
        thread.stop_now.set()
        thread.jobs.put(Job(0, run_id, "wake"))
        return job

    def close(self, timeout: float = 30.0) -> bool:
        """Stop every run and wait for its thread. False: a thread is still busy and may still use the repository."""
        threads = list(self.threads.values())
        for thread in threads:
            with contextlib.suppress(Busy):  # it ended by itself
                self.stop(thread.run_id)
        end = time.monotonic() + timeout
        for thread in threads:
            thread.join(max(0.0, end - time.monotonic()))
        return not any(thread.is_alive() for thread in threads)
