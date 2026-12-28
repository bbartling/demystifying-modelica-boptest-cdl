"""Requests that arrive together, during a step, during shutdown or after a retry. Every order is forced with events, never with a sleep."""
from __future__ import annotations

import itertools
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))

from adapter_contract import FirstOrderLagAdapter  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.runner import Job  # noqa: E402
from twin_server.store import SqliteRepository  # noqa: E402

WAIT = 10


class GatedAdapter(FirstOrderLagAdapter):
    """Stands still inside an engine call until the test lets it go on."""

    def __init__(self):
        self.hold = {"advance": False, "stop": False}
        self.inside = {name: threading.Event() for name in self.hold}
        self.go = {name: threading.Event() for name in self.hold}
        self.written_after_stop = []

    def _gate(self, name):
        if self.hold[name]:
            self.inside[name].set()
            assert self.go[name].wait(WAIT)

    def advance(self, state, dt, inputs):
        self._gate("advance")
        return super().advance(state, dt, inputs)

    def stop(self, state):
        super().stop(state)
        self._gate("stop")

    def write_points(self, state, overrides):
        if state.stopped:
            self.written_after_stop.append(dict(overrides))
        super().write_points(state, overrides)


class Case(unittest.TestCase):
    def setUp(self):
        self.adapter = GatedAdapter()
        self.repo = SqliteRepository()
        self.client = TestClient(create_app(self.adapter, self.repo, max_runs=8))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.addCleanup(lambda: [event.set() for event in self.adapter.go.values()])
        self.pool = ThreadPoolExecutor(8)
        self.addCleanup(self.pool.shutdown)

    def run_id(self, **body) -> str:
        answer = self.client.post("/api/runs", json={"clock_mode": "external", **body})
        self.assertEqual(answer.status_code, 202, answer.text)
        run_id = answer.json()["run_id"]
        self.assertTrue(self.client.app.state.runner.threads[run_id].started.wait(WAIT))
        return run_id

    def advance(self, run_id, key=None, **body):
        return self.client.post(f"/api/runs/{run_id}/advance", json=body, headers={"Idempotency-Key": key} if key else {})

    def together(self, calls):
        """Start all calls from one barrier."""
        gate = threading.Barrier(len(calls))
        return [f.result(30) for f in [self.pool.submit(lambda call=call: (gate.wait(WAIT), call())[1]) for call in calls]]


class RetryTests(Case):
    def test_the_same_key_creates_one_run(self):
        """Both requests look for an earlier answer before either has stored one."""
        both, real = threading.Barrier(2), self.repo.replay

        def look(scope, key, body):
            found = real(scope, key, body)
            if scope == "runs":
                try:
                    both.wait(1)
                except threading.BrokenBarrierError:
                    pass  # the server let only one of them look
            return found

        with mock.patch.object(self.repo, "replay", look):
            answers = self.together([lambda: self.client.post("/api/runs", json={"clock_mode": "external"}, headers={"Idempotency-Key": "k"})] * 2)
        self.assertEqual([a.status_code for a in answers], [202, 202])
        self.assertEqual(len({a.json()["run_id"] for a in answers}), 1)
        self.assertEqual(len(self.repo.runs()), 1)

    def test_a_crash_right_after_the_run_was_stored_does_not_lose_its_key(self):
        """The key and the run are one transaction, so a retry finds the run and never makes a second one."""
        body = {"clock_mode": "external"}
        with mock.patch.object(self.repo, "remember", side_effect=RuntimeError("process ended")):
            try:
                self.client.post("/api/runs", json=body, headers={"Idempotency-Key": "k"})
            except RuntimeError:
                pass
        self.assertEqual(self.client.post("/api/runs", json=body, headers={"Idempotency-Key": "k"}).status_code, 202)
        self.assertEqual(len(self.repo.runs()), 1)

    def test_a_key_that_is_used_for_something_else_is_refused(self):
        self.client.post("/api/runs", json={"clock_mode": "external"}, headers={"Idempotency-Key": "k"})
        self.assertEqual(self.client.post("/api/runs", json={"clock_mode": "batch"}, headers={"Idempotency-Key": "k"}).status_code, 409)

    def test_a_repeated_advance_moves_once_and_shows_the_present_state(self):
        run = self.run_id()
        self.adapter.hold["advance"] = True
        first = self.advance(run, "a", steps=2)
        self.assertTrue(self.adapter.inside["advance"].wait(WAIT))
        self.assertEqual((first.status_code, self.advance(run, "a", steps=2).status_code), (202, 202))
        job = self.client.app.state.runner.jobs[first.json()["job_id"]]
        self.adapter.hold["advance"] = False
        self.adapter.go["advance"].set()
        self.assertTrue(job.done.wait(WAIT))
        again = self.advance(run, "a", steps=2)
        self.assertEqual((again.status_code, again.json()["state"], again.json()["result"]["step_index"]), (200, "done", 2))
        self.assertEqual(self.client.get(f"/api/runs/{run}").json()["step_index"], 2)

    def test_a_refused_advance_answers_a_retry_the_same_way(self):
        run = self.run_id()
        with mock.patch.object(self.adapter, "advance", side_effect=ValueError("not possible")):
            first = self.advance(run, "a", steps=1, wait=True)
        again = self.advance(run, "a", steps=1, wait=True)
        self.assertEqual((first.status_code, again.status_code, again.json()), (409, 409, first.json()))
        self.assertEqual(self.client.get(f"/api/runs/{run}").json()["step_index"], 0)


class AdvanceTests(Case):
    def test_an_advance_during_a_step_is_refused(self):
        run = self.run_id()
        self.adapter.hold["advance"] = True
        self.assertEqual(self.advance(run, steps=1).status_code, 202)
        self.assertTrue(self.adapter.inside["advance"].wait(WAIT))
        second = self.advance(run, steps=1)
        self.adapter.hold["advance"] = False
        self.adapter.go["advance"].set()
        self.assertEqual(second.status_code, 409, second.text)

    def test_of_many_advances_at_once_one_is_taken(self):
        run = self.run_id()
        self.adapter.hold["advance"] = True
        answers = self.together([lambda: self.advance(run, steps=1)] * 6)
        self.assertEqual(sorted(a.status_code for a in answers), [202] + [409] * 5)
        self.adapter.go["advance"].set()


class WriteTests(Case):
    def write(self, run, key, value, version=None):
        headers = {"Idempotency-Key": key, **({"If-Match-Version": str(version)} if version is not None else {})}
        return self.client.post(f"/api/runs/{run}/inputs", json={"inputs": {"u": value}}, headers=headers)

    def test_of_two_writes_on_the_same_version_one_wins(self):
        run = self.run_id()
        for turn in range(10):
            version = self.repo.run(run)["version"]
            answers = self.together([lambda v=v: self.write(run, f"{turn}-{v}", v, version) for v in range(4)])
            codes = sorted(a.status_code for a in answers)
            self.assertEqual(codes, [200, 412, 412, 412])
            won = next(a.json() for a in answers if a.status_code == 200)
            thread = self.client.app.state.runner.threads[run]
            self.assertEqual(won["overrides"]["u"], thread.state.data["override"])

    def test_the_version_is_checked_when_the_write_happens(self):
        """The second request has passed every earlier check when the first one changes the run."""
        run = self.run_id()
        version = self.repo.run(run)["version"]
        arrived, go = threading.Event(), threading.Event()
        runner, real = self.client.app.state.runner, self.client.app.state.runner.write

        def late(run_id, inputs, *args, **kwargs):
            if inputs["u"] == 2:
                arrived.set()
                assert go.wait(WAIT)
            return real(run_id, inputs, *args, **kwargs)

        with mock.patch.object(runner, "write", late):
            second = self.pool.submit(self.write, run, "b", 2, version)
            self.assertTrue(arrived.wait(WAIT))
            self.assertEqual(self.write(run, "a", 1, version).status_code, 200)
            go.set()
            self.assertEqual(second.result(WAIT).status_code, 412)
        self.assertEqual(runner.threads[run].state.data["override"], 1)

    def test_a_write_during_shutdown_is_refused(self):
        run = self.run_id()
        self.adapter.hold["stop"] = True
        stop = self.pool.submit(self.client.post, f"/api/runs/{run}/stop")
        self.assertTrue(self.adapter.inside["stop"].wait(WAIT))  # the engine is gone, the run thread is not
        answer = self.write(run, "late", 1)
        self.adapter.go["stop"].set()
        stop.result(WAIT)
        self.assertEqual(answer.status_code, 409, answer.text)
        self.assertEqual(self.adapter.written_after_stop, [])
        self.assertEqual(self.repo.values(run, source="override"), [])

    def test_a_stop_ends_a_run_of_steps_and_later_requests_are_refused(self):
        run = self.run_id()
        self.adapter.hold["advance"] = True
        self.advance(run, steps=100)
        self.assertTrue(self.adapter.inside["advance"].wait(WAIT))
        stop = self.client.post(f"/api/runs/{run}/stop?wait=false")
        self.assertEqual(stop.status_code, 202)
        self.assertEqual((self.advance(run, steps=1).status_code, self.pool.submit(self.write, run, "x", 1).result(WAIT).status_code), (409, 409))
        thread = self.client.app.state.runner.threads[run]
        self.adapter.hold["advance"] = False
        self.adapter.go["advance"].set()
        thread.join(WAIT)
        self.assertEqual((self.repo.run(run)["status"], self.repo.run(run)["step_index"]), ("stopped", 1))


class ShutdownTests(Case):
    def test_no_run_starts_once_the_server_is_closing(self):
        runner = self.client.app.state.runner
        self.assertTrue(runner.close())
        self.assertEqual(self.client.post("/api/runs", json={"clock_mode": "external"}).status_code, 409)
        self.assertEqual((runner.threads, self.repo.runs(active_only=True)), ({}, []))


class EndingTests(Case):
    def test_a_failing_shutdown_still_frees_the_slot(self):
        run = self.client.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
        thread = self.client.app.state.runner.threads[run]
        thread.started.wait(WAIT)
        with mock.patch.object(self.adapter, "stop", side_effect=OSError("disk full")):
            self.assertEqual(self.client.post(f"/api/runs/{run}/stop").json()["state"], "done")
        doc = self.client.get(f"/api/runs/{run}").json()
        self.assertEqual(doc["status"], "failed")
        self.assertIn("disk full", doc["error_text"])
        self.assertNotIn(run, self.client.app.state.runner.threads)

    def test_waiting_requests_leave_threads_for_the_others(self):
        run = self.client.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
        self.adapter.hold["advance"] = True
        send = lambda: self.client.post(f"/api/runs/{run}/advance", json={"wait": True}, headers={"Idempotency-Key": "one"})
        with ThreadPoolExecutor(45) as many:
            answers = [many.submit(send) for _ in range(45)]
            self.assertTrue(self.adapter.inside["advance"].wait(WAIT))
            try:
                early = list(itertools.islice(as_completed(answers, WAIT), 29))  # answered although the step has not ended
                self.assertEqual(self.client.get("/health").status_code, 200)
                self.assertFalse(self.adapter.go["advance"].is_set())
            finally:
                self.adapter.go["advance"].set()
            self.assertEqual({f.result().status_code for f in early}, {202})
            self.assertEqual([f.result(WAIT).status_code for f in answers if f not in early], [200] * 16)

    def test_a_refused_command_is_not_recorded(self):
        run = self.client.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
        self.client.app.state.runner.threads[run].started.wait(WAIT)
        with mock.patch.object(FirstOrderLagAdapter, "advance", side_effect=ValueError("no")):
            self.assertEqual(self.client.post(f"/api/runs/{run}/advance", json={"inputs": {"u": 0.7}, "wait": True}).status_code, 409)
        self.assertEqual(self.repo.commands(run), [])
        self.assertEqual(self.client.post(f"/api/runs/{run}/advance", json={"inputs": {"u": 0.2}, "wait": True}).status_code, 200)
        self.assertEqual([(c["step_index"], c["values"]) for c in self.repo.commands(run)], [(0, {"u": 0.2})])

    def test_the_original_of_a_repetition_is_not_pruned(self):
        add = lambda i, **more: self.repo.add_run({"run_id": f"r{i}", "status": "stopped", "created_at": f"2026-01-01T00:00:{i:02d}Z", "duration_s": None, "clock_mode": "batch", "step_seconds": 60, **more})
        for i in range(4):
            add(i)
        add(4, replay_of="r0")
        self.assertEqual(self.repo.prune(2), ["r2", "r1"])
        self.assertIsNotNone(self.repo.run("r0"))
        self.repo.update_run("r4", status="running")  # and also when newer runs push a repetition that still runs out of the window
        add(5)
        self.assertEqual(self.repo.prune(1), ["r3"])
        self.assertIsNotNone(self.repo.run("r0"))

    def test_an_answer_that_can_not_be_stored_does_not_hold_the_stop(self):
        run = self.client.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
        thread = self.client.app.state.runner.threads[run]
        thread.started.wait(WAIT)

        def full(_answer):
            raise OSError("disk full")
        with thread.admit:
            thread.open_job = Job(10**6, run, "advance", remember=full)
        self.assertEqual(self.client.post(f"/api/runs/{run}/stop").json()["state"], "done")
        self.assertTrue(thread.finished)


if __name__ == "__main__":
    unittest.main()
