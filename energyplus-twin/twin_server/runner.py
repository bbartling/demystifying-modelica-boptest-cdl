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
from typing import Any, Callable, Iterable, Mapping

import os

from . import control_run, model
from .engine_log import engine_log
from .store import Repository, utc_now

sys.path.insert(0, str(model.LAB))
from adapter_contract import EngineAdapter, RunConfig  # noqa: E402

DAY_S = 86400
START_WAIT_S = 15.0
RUN_FIELDS = ("status", "sim_time_s", "step_index", "progress_pct", "eta_s", "finished", "model_time", "step_ms", "error_text")


class Busy(Exception):
    """The run is in a state that does not allow this request."""


class StaleRun(Exception):
    """The run changed after the caller last looked."""


class KeyLocks:
    """One lock for each Idempotency-Key in use, so that a repeated request waits for the first one instead of running beside it."""

    def __init__(self):
        self.guard, self.locks = threading.Lock(), {}

    @contextlib.contextmanager
    def __call__(self, scope: str, key: str | None):
        if not key:
            yield
            return
        with self.guard:
            entry = self.locks.setdefault((scope, key), [threading.Lock(), 0])
            entry[1] += 1
        try:
            with entry[0]:
                yield
        finally:
            with self.guard:
                entry[1] -= 1
                if not entry[1]:
                    del self.locks[(scope, key)]


def next_step_s(run: Mapping[str, Any], time_s: float) -> float:
    """Length of the next step. The last one is shorter when the duration is not a multiple of the step, so a run never passes its end."""
    total = run.get("duration_s")
    return min(run["step_seconds"], total - time_s) if total else run["step_seconds"]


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
    remember: Callable[[dict], None] | None = None  # keeps the final answer for a retry
    done: threading.Event = field(default_factory=threading.Event)

    def public(self) -> dict:
        out = {"run_id": self.run_id, "job_id": self.job_id, "kind": self.kind, "state": self.state}
        return {**out, **({"error_text": self.error_text} if self.error_text else {}), **({"result": self.result} if self.result else {})}


class RunThread(threading.Thread):
    """Locks, always taken in this order: lock (engine state), admit (jobs and the end of the run), doc_lock (run_doc)."""

    def __init__(self, runner: "Runner", run: dict, artifact: str, commands: Iterable[dict] = (), files: Mapping[str, bytes] | None = None, table: Any = None):
        super().__init__(daemon=True, name="run-" + run["run_id"][:8])
        self.runner, self.run_doc, self.artifact = runner, run, artifact
        self.files, self.table = files or {}, table  # frozen inputs and point table of this run
        self.shown_applied: Any = None
        self.adapter, self.repo = runner.adapter, runner.repo
        self.run_id = run["run_id"]
        self.jobs: queue.Queue[Job] = queue.Queue()
        self.stop_job: Job | None = None
        self.stop_now = threading.Event()
        self.started = threading.Event()  # set once the engine has answered, or has failed to start
        self.lock = threading.Lock()  # guards the adapter state against input writes from the API
        self.admit = threading.Lock()
        self.doc_lock = threading.Lock()
        self.open_job: Job | None = None  # accepted and not finished; the queue is already empty while its steps run
        self.closed = False  # the engine is going away: no more writes and jobs
        self.finished = False
        self.last_input: float | None = None  # on the monotonic clock, so a corrected wall clock releases nothing
        self.commands = list(commands)  # recorded commands of an earlier run, applied at the same steps
        self.is_replay = run.get("replay_of") is not None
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
    def update(self, **changes: Any) -> dict:
        with self.doc_lock:
            self.run_doc = self.repo.update_run(self.run_id, **changes)
            return self.run_doc

    def merge_comfort(self, comfort: Mapping[str, Any]) -> None:
        with self.doc_lock:
            self.run_doc = self.repo.update_run(self.run_id, inputs=control_run.merge_comfort(self.run_doc.get("inputs") or {}, comfort))

    def require_engine(self) -> None:
        if self.state is None:
            raise Busy("the engine did not start; see error_text of the run" if self.started.is_set() else "the engine is still starting; send the request again with the same key")

    def require_open(self) -> None:
        if self.stop_now.is_set():
            raise Busy("the run is stopping")
        if self.closed:
            raise Busy("the run has ended")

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
        if self.last_input is None or self.is_replay:
            return
        if time.monotonic() - self.last_input <= self.input_stale_s():
            return
        names = self.table.inputs if self.table else control_run.writable_keys(self.adapter)
        clear = {k: None for k in names if k not in self.state.data.get("missing", ())}
        self.adapter.write_points(self.state, clear)
        self.last_input = None
        self.repo.add_command(self.run_id, self.state.step_index, "stale", clear)
        self.update(last_input_at=None)
        data = self.state.data
        if "overrides" in data:
            data["overrides"].clear()

    def step(self, inputs: Mapping[str, Any]) -> None:
        with self.lock:
            self.relinquish_if_stale()
            at, given = self.state.step_index, inputs
            inputs = self.recorded(inputs)
            begin = time.perf_counter()
            result = self.adapter.advance(self.state, next_step_s(self.run_doc, self.state.time_s), inputs)
            self.busy_s += time.perf_counter() - begin
            if given:  # only now: a refused command changed nothing, and a repetition must not apply it
                self.repo.add_command(self.run_id, at, "command", given)
        self.repo.add_values(self.run_id, result.step_index, self.model_time(), "engine", result.points)
        self.log_applied()

    def split(self, inputs: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        return control_run.split_inputs(self.run_doc.get("controller_id") or "", inputs, self.adapter, self.table and self.table.inputs)

    def log_applied(self) -> None:
        """Store what the actuators held, when it changed."""
        applied = dict(self.adapter.applied(self.state)) if hasattr(self.adapter, "applied") else {}
        if applied and applied != self.shown_applied:
            self.repo.add_values(self.run_id, self.state.step_index, self.model_time(), "applied", applied)
            self.shown_applied = applied

    def recorded(self, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        """The commands of the earlier run that were given before this step."""
        while self.commands and self.commands[0]["step_index"] <= self.state.step_index:
            command = self.commands.pop(0)
            self.repo.add_command(self.run_id, self.state.step_index, command["kind"], command["values"])
            if command["kind"] == "command":
                inputs = {**inputs, **command["values"]}
            else:
                self.adapter.write_points(self.state, command["values"])
        return inputs

    def run(self) -> None:
        run = self.run_doc
        failure, log, last_most = None, None, {}
        try:
            self.repo.update_run(self.run_id, status="starting")
            self.state = self.adapter.start(RunConfig(self.run_id, self.artifact, self.adapter.engine, self.adapter.engine_version,
                                                      run["step_seconds"], run["clock_mode"], {**run["config"], **({"start_at": run["model_start"]} if run.get("model_start") else {})}, self.files))
            self.files = {}
            _, actuator = self.split(run.get("inputs") or {})
            if actuator:
                self.adapter.write_points(self.state, actuator)
            self.repo.add_values(self.run_id, 0, self.model_time(), "engine", self.adapter.read_points(self.state))
            self.log_applied()
            external = run["clock_mode"] == "external"
            self.began = time.monotonic()
            self.started.set()
            self.repo.update_run(self.run_id, status="ready" if external else "running", started_at=utc_now(), **self.progress())
            (self.external if external else self.self_clocked)()
        except Exception as exc:  # noqa: BLE001 - every failure has to reach the client
            failure = f"{type(exc).__name__}: {exc}" if not isinstance(exc, RuntimeError) else str(exc)
        finally:
            with self.lock, self.admit:  # a write that is under way finishes first; every later one is refused
                self.closed = True
            self.started.set()
            try:
                if self.state is not None:
                    try:
                        self.adapter.stop(self.state)
                    except Exception as exc:  # noqa: BLE001 - the run still has to end for its clients
                        failure = failure or f"the engine did not end cleanly: {exc}"
                    log = engine_log(self.state.data.get("log") or "")
                    if most := self.state.data.get("most"):
                        last_most = {"largest_water_flow_kg_s": most}
                last = self.progress(self.at_end()) if self.state is not None else {}
                self.repo.update_run(self.run_id, **{**last, "status": "failed" if failure else "stopped", "error_text": failure or self.idle_text, "eta_s": None, "engine_log": log, **last_most})
            finally:  # also when the disk is full: the slot is free again and nobody waits for ever
                self.close_jobs(failure)

    idle_text: str | None = None

    def close_jobs(self, failure: str | None) -> None:
        self.runner.forget(self.run_id)
        with self.admit:
            if self.open_job:
                self.open_job.state, self.open_job.error_text = "failed", failure or "the run was stopped"
            try:
                if self.open_job:
                    self._complete(self.open_job)
            finally:  # the answer can not be stored on a full disk
                self.finished = True
                if self.stop_job:
                    self.stop_job.state = "done"
                    self.stop_job.done.set()

    def _complete(self, job: Job) -> None:
        """The caller holds admit. The answer is stored before anyone who waits for it goes on."""
        self.open_job = None
        try:
            if job.remember:
                job.remember(job.public())
        finally:
            self.runner.jobs.pop(job.job_id, None)
            job.done.set()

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
                with self.admit:
                    self._complete(job)

    def self_clocked(self) -> None:
        run = self.run_doc
        realtime = run["clock_mode"] == "realtime"
        pace = run["step_seconds"] / run["speed"] if realtime else (1 / run["steps_per_second"] if run["steps_per_second"] else 0)
        shown = 0.0
        first = time.monotonic()
        advances = 0
        while not self.at_end():
            if pace:
                due = first + ((self.state.time_s + next_step_s(run, self.state.time_s)) / run["speed"] if realtime else pace * (advances + 1))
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
        self.jobs: dict[int, Job] = {}  # accepted and not finished
        self.once = KeyLocks()
        self.closing = False
        self.ids = itertools.count(1)
        self.lock = threading.Lock()

    def forget(self, run_id: str) -> None:
        with self.lock:
            self.threads.pop(run_id, None)

    def create(self, run: dict, artifact: str, key: tuple[str, str | None, str] | None = None, commands: Iterable[dict] = (),
               files: Mapping[str, bytes] | None = None, table: Any = None) -> dict:
        """key: scope, Idempotency-Key and body, stored together with the run so that no crash separates them."""
        with self.lock:
            if self.closing:
                raise Busy("the server is closing")
            if len(self.threads) >= self.max_runs:
                raise Busy(f"{self.max_runs} runs are active; stop one first (GET /api/runs?active=true)")
            doc = self.repo.add_run({**run, "status": "created", "worker_id": "in-process", "sim_time_s": 0, "step_index": 0,
                                     "progress_pct": 0 if run["duration_s"] else None, "eta_s": None, "finished": False,
                                     "model_time": None, "step_ms": None, "error_text": None}, key)
            thread = self.threads[doc["run_id"]] = RunThread(self, doc, artifact, commands, files, table)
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

    def check_version(self, run_id: str, expected: int | None) -> None:
        if expected is not None and (now := self.repo.run(run_id)["version"]) != expected:
            raise StaleRun(f"the run is at version {now}")

    def advance(self, run_id: str, steps: int, inputs: Mapping[str, Any], control_owner: str | None = None, expected: int | None = None,
                remember: Callable[[dict], None] | None = None) -> Job:
        """Queue one advance. Another one is refused until its last step is done, not only until it has left the queue."""
        thread = self.thread(run_id)
        control_run.assert_control_owner(thread.run_doc, control_owner)
        if thread.run_doc["clock_mode"] != "external":
            raise Busy("this run keeps its own clock; only clock_mode external can be advanced")
        thread.started.wait(START_WAIT_S)
        thread.require_engine()
        with thread.admit:
            thread.require_open()
            if thread.open_job:
                raise Busy("another advance is still open")
            self.check_version(run_id, expected)
            comfort, actuator = thread.split(inputs)
            if comfort:
                thread.merge_comfort(comfort)
            job = Job(next(self.ids), run_id, "advance", steps, actuator, remember=remember)
            if remember:
                remember(job.public())
            thread.open_job = self.jobs[job.job_id] = job
            thread.jobs.put(job)
        return job

    def write(self, run_id: str, inputs: Mapping[str, Any], control_owner: str | None = None, expected: int | None = None) -> dict:
        """Store overrides. The engine uses them from the next step on. The version is compared and the write made in one piece."""
        thread = self.thread(run_id)
        control_run.assert_control_owner(thread.run_doc, control_owner)
        thread.started.wait(START_WAIT_S)  # a setpoint may arrive while the engine is still starting
        thread.require_engine()
        thread.require_open()  # at once, also while a long step holds the lock
        comfort, actuator = thread.split(inputs)
        with thread.lock:
            thread.require_open()
            self.check_version(run_id, expected)
            step, ts = thread.state.step_index, thread.model_time()
            if actuator:
                self.adapter.write_points(thread.state, actuator)
                self.repo.add_command(run_id, step, "override", actuator)
                logged = {k: v for k, v in actuator.items() if v is not None}
                if logged:
                    self.repo.add_values(run_id, step, ts, "override", logged)
                thread.last_input = time.monotonic()
                thread.update(last_input_at=time.time())
            if comfort:
                thread.merge_comfort(comfort)
            data = thread.state.data
            if "overrides" in data:
                overrides = dict(data.get("overrides") or {})
            elif "override" in data:
                ov = data["override"]
                overrides = {} if ov is None else {"u": ov}
            else:
                overrides = {k: v for k, v in actuator.items() if v is not None}
            return {
                "run_id": run_id,
                "version": thread.run_doc["version"],
                "comfort": thread.run_doc.get("inputs") or {},
                "overrides": overrides,
                "applies_from_step": step + 1,
            }

    def stop(self, run_id: str) -> Job:
        thread = self.thread(run_id)
        with thread.admit:
            job = thread.stop_job = thread.stop_job or Job(next(self.ids), run_id, "stop")
            thread.stop_now.set()
            thread.jobs.put(Job(0, run_id, "wake"))
            if thread.finished:  # it ended while this request was on its way
                job.state = "done"
                job.done.set()
        return job

    def close(self, timeout: float = 30.0) -> bool:
        """Stop every run and wait for its thread. False: a thread is still busy and may still use the repository."""
        with self.lock:
            self.closing = True
            threads = list(self.threads.values())
        for thread in threads:
            with contextlib.suppress(Busy):  # it ended by itself
                self.stop(thread.run_id)
        end = time.monotonic() + timeout
        for thread in threads:
            thread.join(max(0.0, end - time.monotonic()))
        return not any(thread.is_alive() for thread in threads)
