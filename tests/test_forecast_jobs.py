"""Starting, cancelling and resuming forecasts: one id for a key, one attempt at a time, and nothing is left over after a crash."""
from __future__ import annotations

import copy
import hashlib
import json
import queue
import random
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from fastapi import Depends, FastAPI, HTTPException  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from test_forecast import HEAD, STEADY, Box, at, double  # noqa: E402
from twin_server import api_forecast, experiments, forecast, telemetry  # noqa: E402
from twin_server.store import Conflict, SqliteRepository  # noqa: E402

LEAD, COUNT = 2, 3
TEXT = "\n".join(json.dumps(x) for x in (HEAD, *STEADY)) + "\n"
TERMINAL = ("done", "cancelled", "interrupted", "failed")


class Stop:
    """A place where a thread waits until the test lets it go on."""

    def __init__(self):
        self.reached, self.go = threading.Event(), threading.Event()

    def __call__(self):
        self.reached.set()
        if not self.go.wait(20):
            raise RuntimeError("the test forgot this thread")


class Fast(Box):
    root = None

    def __init__(self):
        self.starts, self.advances, self.hook = 0, 0, lambda n: None

    def prepare(self): ...

    def build(self):
        return {"version": "1", "build": "double"}

    def weather(self):
        return b"epw"

    def start(self, run):
        self.starts += 1
        return super().start(run)

    def advance(self, s, seconds, inputs):
        self.advances += 1
        self.hook(self.advances)
        return super().advance(s, seconds, inputs)


class Server:
    """The forecast routes over a database file, with the test double as the engine."""

    def __init__(self, path):
        self.engine, self.repo = Fast(), SqliteRepository(str(path))
        self.lab, self.app = experiments.Lab(self.engine), FastAPI()

        @self.app.exception_handler(HTTPException)
        async def plain(_request, exc):
            return JSONResponse(exc.detail, exc.status_code)

        @self.app.exception_handler(Conflict)
        async def reused(_request, exc):
            return JSONResponse({"error": "conflict", "detail": str(exc)}, 409)
        free = Depends(lambda: None)
        api_forecast.add_routes(self.app, self.engine, self.repo, self.lab, lambda code, error, detail: HTTPException(code, {"error": error, "detail": detail}), free, free)
        self.http = TestClient(self.app, raise_server_exceptions=False)

    def body(self, **more):
        trace = self.http.post("/api/traces", json={"text": TEXT})
        assert trace.status_code == 201, trace.text
        return {"trace_id": trace.json()["trace_id"], "first_issue_at": at(LEAD).isoformat(), "lead_in_minutes": LEAD, "intervals": COUNT, **more}

    def start(self, body, key=None):
        return self.http.post("/api/forecasts", json=body, headers={"Idempotency-Key": key} if key else {})

    def resume(self, key):
        return self.http.post(f"/api/forecasts/{key}/resume")

    def cancel(self, key):
        return self.http.delete(f"/api/forecasts/{key}")

    def get(self, key):
        return self.http.get(f"/api/forecasts/{key}").json()

    def all(self):
        return self.http.get("/api/forecasts").json()["forecasts"]

    def wait(self, key, *states):
        end = time.monotonic() + 20
        while (doc := self.get(key))["state"] not in (states or TERMINAL):
            assert time.monotonic() < end, doc
            time.sleep(0.002)
        return doc

    def idle(self):
        """Until the laboratory has finished everything it was given."""
        done = threading.Event()
        self.lab.submit({}, lambda *_: done.set() or {})
        assert done.wait(20)

    def close(self):
        self.lab.close()
        self.repo.close()


def together(n, call):
    """The answers of n calls from n threads."""
    out = [None] * n
    threads = [threading.Thread(target=lambda i=i: out.__setitem__(i, call(i))) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    return out


def chain_of(rows, chain):
    """The last hash when every minute fits to the one before it, or None. `chain` is the hash of the inputs, where it begins."""
    for r in rows:
        chain = hashlib.sha256((chain + json.dumps({k: v for k, v in r.items() if k != "chain"}, sort_keys=True)).encode()).hexdigest()
        if chain != r["chain"]:
            return None
    return chain


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder, self.path = Path(folder.name), Path(folder.name) / "runs.sqlite"
        planned = {"availability": "recorded", "assumed_receipts": {}, "graph": {}, "last_target": at(LEAD + COUNT).isoformat(), "assumed": {}, **double(STEADY, intervals=COUNT, lead_in=LEAD)[2].plan}
        self.planning = lambda: None

        def plan(adapter, text, epw, source, body):
            if threading.current_thread().name != "experiments":
                self.planning()
            return copy.deepcopy(planned)
        snap = SimpleNamespace(text="text", weather=b"epw", identity=lambda: {"sha256": "0" * 64, "revision": 1, "weather_sha256": None, "selector": "active"})
        for target, name, value in ((forecast, "plan", plan), (forecast, "made_weather", lambda epw, v: b"w"), (forecast.model, "live_idf", lambda text, day: text),
                                    (api_forecast, "resolver", lambda fail: lambda version: snap), (api_forecast.model_workspace, "score_of", lambda snap, adapter: None)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.seed = forecast.Forecaster(Fast(), "text", b"epw", telemetry.MemorySource(HEAD, STEADY), {}).chain

    def server(self, path=None):
        s = Server(path or self.path)
        self.addCleanup(s.close)
        return s

    def stop(self):
        s = Stop()
        self.addCleanup(s.go.set)
        return s

    def whole(self, s, key):
        """The forecast ended well and its minutes are one unbroken chain."""
        doc, rows = s.wait(key), forecast.Store.steps(SimpleNamespace(repo=s.repo), key)
        self.assertEqual((doc["state"], [x["k"] for x in rows]), ("done", list(range(LEAD + COUNT))), doc["error"])
        self.assertEqual(chain_of(rows, self.seed), doc["result"]["chain"])
        return doc

    def held(self, s, stop):
        """Work that the laboratory takes waits at `stop` before it does anything."""
        real = s.lab.submit
        def submit(doc, work, *rest):
            return real(doc, lambda *a: (stop(), work(*a))[1], *rest)
        return mock.patch.object(s.lab, "submit", submit)


class KeyTests(Base):
    def first_requests(self, n, bodies):
        """All are past the look for an earlier answer before any of them has written one."""
        s, barrier, real = self.server(), threading.Barrier(n), SqliteRepository.replay
        full, met = s.body(), threading.local()

        def replay(repo, scope, key, body):
            old = real(repo, scope, key, body)
            if not getattr(met, "once", False):
                met.once = True
                barrier.wait(20)
            return old
        with mock.patch.object(SqliteRepository, "replay", replay):
            got = together(n, lambda i: s.start({**full, "title": bodies[i % len(bodies)]}, "one"))
        return s, got

    def test_simultaneous_first_requests_are_one_forecast(self):
        for n in (2, 8):
            with self.subTest(n):
                self.path = self.folder / f"{n}.sqlite"
                s, got = self.first_requests(n, ["a"])
                self.assertEqual({g.status_code for g in got}, {202}, [g.text for g in got])
                self.assertEqual(len({g.json()["forecast_id"] for g in got}), 1)
                self.whole(s, got[0].json()["forecast_id"])
                s.idle()
                self.assertEqual((len(s.all()), s.engine.starts), (1, 1))

    def test_of_two_bodies_with_one_key_the_second_is_refused(self):
        s, got = self.first_requests(2, ["a", "b"])
        self.assertEqual(sorted(g.status_code for g in got), [202, 409], [g.text for g in got])
        kept = next(g.json()["forecast_id"] for g in got if g.status_code == 202)
        self.whole(s, kept)
        self.assertEqual([f["forecast_id"] for f in s.all()], [kept])

    def test_the_loser_gets_the_forecast_also_when_it_could_not_plan_one(self):
        s, body = self.server(), None
        body = s.body()
        def beaten():
            self.planning = lambda: None
            first.append(s.start(body, "one").json()["forecast_id"])
            raise ValueError("the candidate is gone")
        first, self.planning = [], beaten
        got = s.start(body, "one")
        self.assertEqual((got.status_code, got.json().get("forecast_id")), (202, first[0]), got.text)

    def test_a_full_queue_then_the_same_request_again(self):
        s, stop = self.server(), self.stop()
        body = s.body()
        s.lab.submit({}, lambda *_: stop() or {})
        self.assertTrue(stop.reached.wait(10))
        waiting = [s.lab.submit({}, lambda *_: {}) for _ in range(experiments.MAX_WAITING)]
        self.assertEqual([s.start(body, "one").status_code for _ in range(2)], [429, 429])
        self.assertEqual(len(s.all()), 1)
        key = s.all()[0]["forecast_id"]
        self.assertEqual(s.get(key)["state"], "interrupted")
        stop.go.set()
        while s.lab.get(waiting[-1]["id"])["state"] != "done":
            time.sleep(0.001)
        got = together(4, lambda _: s.start(body, "one"))
        self.assertEqual({(g.status_code, g.json()["forecast_id"]) for g in got}, {(202, key)})
        self.whole(s, key)
        s.idle()
        self.assertEqual(s.engine.starts, 1)

    def test_an_answer_that_was_lost(self):
        s = self.server()
        body, real = s.body(), s.lab.submit
        def submit(*args):
            real(*args)
            raise OSError("the connection broke")
        with mock.patch.object(s.lab, "submit", submit):
            self.assertEqual(s.start(body, "one").status_code, 500)
        got = s.start(body, "one")
        self.assertEqual((got.status_code, len(s.all())), (202, 1), got.text)
        s.idle()
        if s.get(got.json()["forecast_id"])["state"] == "interrupted":
            self.assertEqual(s.resume(got.json()["forecast_id"]).status_code, 202)
        self.whole(s, got.json()["forecast_id"])
        self.assertEqual(s.start(body, "one").json()["state"], "done")
        self.assertEqual((len(s.all()), s.engine.starts), (1, 1))

    def test_a_crash_at_any_write_leaves_one_forecast_that_can_be_finished(self):
        s, body, images, seen = self.server(), None, [], set()
        body = s.body()

        def image(sql):
            """What a killed server leaves: everything committed before this statement."""
            if not sql.lstrip().upper().startswith(("BEGIN", "COMMIT", "INSERT", "UPDATE")):
                return
            source = sqlite3.connect(self.path)
            sha = hashlib.sha256("\n".join(source.iterdump()).encode()).hexdigest()
            if sha not in seen:
                seen.add(sha)
                images.append(self.folder / f"crash{len(images)}.sqlite")
                copied = sqlite3.connect(images[-1])
                source.backup(copied)
                copied.close()
            source.close()
        s.repo.db.set_trace_callback(image)
        chain = self.whole(s, s.start(body, "one").json()["forecast_id"])["result"]["chain"]
        s.idle()
        image("COMMIT")
        s.repo.db.set_trace_callback(None)
        self.assertGreaterEqual(len(images), LEAD + COUNT + 3)  # nothing yet, accepted, running, each minute, finished
        for path in images:
            with self.subTest(path.name):
                again = self.server(path)
                known = [f["forecast_id"] for f in again.all()]
                self.assertTrue(all(f["state"] in ("interrupted", "done") for f in again.all()))
                before = again.all()
                got = again.start(body, "one")
                self.assertEqual(got.status_code, 202, got.text)
                key = got.json()["forecast_id"]
                if got.json()["state"] == "interrupted":  # minutes are stored, so going on is a decision of the client
                    self.assertGreater(got.json()["steps_stored"], 0)
                    self.assertEqual(again.resume(key).status_code, 202)
                self.assertEqual(self.whole(again, key)["result"]["chain"], chain)
                again.idle()
                self.assertEqual(again.start(body, "one").json()["forecast_id"], key)
                self.assertEqual([f["forecast_id"] for f in again.all()], known or [key])
                self.assertEqual(again.engine.starts, 0 if before and before[0]["state"] == "done" else 1)
                again.close()


class AttemptTests(Base):
    def test_cancel_between_admission_and_running_and_resume_before_the_old_work_has_ended(self):
        s, stop = self.server(), self.stop()
        with self.held(s, stop):
            key = s.start(s.body()).json()["forecast_id"]
        self.assertTrue(stop.reached.wait(10))
        self.assertEqual(s.cancel(key).json()["state"], "cancelled")
        refused = s.resume(key)
        self.assertEqual(refused.status_code, 409, refused.text)
        self.assertIn("still", refused.json()["detail"])
        stop.go.set()
        s.idle()
        self.assertEqual((s.get(key)["state"], s.engine.starts), ("cancelled", 0))

        again = self.stop()
        with self.held(s, again):
            self.assertEqual(s.resume(key).status_code, 202)
        self.assertTrue(again.reached.wait(10))
        self.assertEqual(s.get(key)["state"], "queued")
        self.assertEqual(s.cancel(key).json()["state"], "cancelled")  # the new attempt is known and can be stopped
        again.go.set()
        s.idle()
        self.assertEqual(s.engine.starts, 0)
        self.assertEqual(s.resume(key).status_code, 202)
        self.whole(s, key)

    def test_minutes_of_an_earlier_format_are_refused_before_anything_starts(self):
        s, stop = self.server(), self.stop()
        with self.held(s, stop):
            key = s.start(s.body()).json()["forecast_id"]
        self.assertTrue(stop.reached.wait(10))
        s.cancel(key)
        stop.go.set()
        s.idle()
        store = forecast.Store(s.repo)
        store.keep(key, 0, {"format": "twin-forecast/v1", "k": 0, "target": at(1).isoformat()}, "0" * 64, 1.0)
        refused = s.resume(key)
        self.assertEqual((refused.status_code, s.engine.starts), (409, 0), refused.text)
        self.assertIn("earlier version", refused.json()["detail"])

    def test_a_waiting_forecast_that_is_cancelled_can_go_on_at_once(self):
        s, stop = self.server(), self.stop()
        s.lab.submit({}, lambda *_: stop() or {})
        self.assertTrue(stop.reached.wait(10))
        key = s.start(s.body()).json()["forecast_id"]
        for _ in range(experiments.MAX_WAITING + 2):  # each cancelled attempt gives its place back
            self.assertEqual(s.cancel(key).json()["state"], "cancelled")
            self.assertEqual(s.resume(key).status_code, 202)
        stop.go.set()
        self.whole(s, key)
        s.idle()
        self.assertEqual(s.engine.starts, 1)

    def test_resume_while_a_running_attempt_is_ending(self):
        s, stop = self.server(), self.stop()
        s.engine.hook = lambda n: stop() if n == 3 else None
        key = s.start(s.body()).json()["forecast_id"]
        self.assertTrue(stop.reached.wait(10))
        s.cancel(key)
        self.assertIn("still", s.resume(key).json()["detail"])
        self.assertEqual(s.start({**s.body(), "title": "another"}).status_code, 202)
        stop.go.set()
        self.assertEqual(s.wait(key, "cancelled")["steps_stored"], 3)  # the minute that was simulated is kept
        self.assertEqual(s.resume(key).status_code, 202)
        self.assertEqual(self.whole(s, key)["result"]["repeated_after_interruption"], 3)

    def test_a_worker_that_was_replaced_changes_nothing(self):
        old, slow = self.server(), self.stop()
        old.engine.hook = lambda n: slow() if n == 3 else None
        key = old.start(old.body()).json()["forecast_id"]
        self.assertTrue(slow.reached.wait(10))
        new, held = self.server(), self.stop()
        self.assertEqual(new.get(key)["state"], "interrupted")
        new.engine.hook = lambda n: held() if n == 2 else None
        self.assertEqual(new.resume(key).status_code, 202)
        self.assertTrue(held.reached.wait(10))
        before = new.get(key)
        slow.go.set()
        old.idle()
        self.assertEqual(new.get(key), before)  # neither a state nor a minute of the old one
        self.assertEqual(before["state"], "running")
        self.assertEqual(new.resume(key).status_code, 409)
        held.go.set()
        self.whole(new, key)

    def test_a_server_that_closes_while_a_minute_is_stored(self):
        s, stop, real = self.server(), self.stop(), forecast.Store.keep
        def keep(store, key, k, *rest):
            if k == 1:
                stop()
            real(store, key, k, *rest)
        with mock.patch.object(forecast.Store, "keep", keep):
            key = s.start(s.body(), "one").json()["forecast_id"]
            self.assertTrue(stop.reached.wait(10))
            closing = threading.Thread(target=s.close)
            closing.start()
            for event in list(s.lab.stops.values()):
                self.assertTrue(event.wait(10))
            stop.go.set()
            closing.join(20)
        again = self.server()
        doc = again.get(key)
        self.assertEqual((doc["state"], doc["steps_stored"]), ("interrupted", 2))
        self.assertEqual(again.resume(key).status_code, 202)
        self.whole(again, key)

    def test_a_cancel_that_a_crash_overtook_is_still_a_cancel(self):
        old, slow = self.server(), self.stop()
        old.engine.hook = lambda n: slow() if n == 2 else None
        body = old.body()
        key = old.start(body, "one").json()["forecast_id"]
        self.assertTrue(slow.reached.wait(10))
        old.cancel(key)
        new = self.server()
        self.assertEqual(new.get(key)["state"], "cancelled")
        self.assertEqual(new.start(body, "one").json()["state"], "cancelled")
        self.assertEqual(new.resume(key).status_code, 202)
        self.whole(new, key)

    def test_a_laboratory_that_took_nothing_strands_nothing(self):
        s = self.server()
        body = s.body()
        with mock.patch.object(s.lab, "submit", side_effect=RuntimeError("can't start new thread")):
            self.assertEqual(s.start(body, "one").status_code, 500)
        self.assertEqual([f["state"] for f in s.all()], ["interrupted"])
        got = s.start(body, "one")
        self.assertEqual((got.status_code, len(s.all())), (202, 1))
        self.whole(s, got.json()["forecast_id"])

    def test_an_end_that_could_not_be_stored_strands_nothing(self):
        s = self.server()
        with mock.patch.object(api_forecast.Jobs, "end", side_effect=sqlite3.OperationalError("disk full")):
            key = s.start(s.body()).json()["forecast_id"]
            s.idle()
            self.assertEqual([s.get(key)["state"], s.all()[0]["state"]], ["interrupted"] * 2)  # nobody waits for it for ever
        self.assertEqual(s.get(key)["state"], "interrupted")
        self.assertEqual(s.resume(key).status_code, 202)
        self.whole(s, key)

    def test_a_read_that_fails_while_starting_strands_nothing(self):
        for again in ("start", "resume"):
            with self.subTest(again):
                s = self.server(self.folder / f"{again}.sqlite")
                body, real, failed = s.body(), forecast.Store.get, []

                def get(store, key):
                    if not failed:
                        failed.append(1)
                        raise sqlite3.OperationalError("disk I/O error")
                    return real(store, key)
                with mock.patch.object(forecast.Store, "get", get):
                    self.assertEqual(s.start(body, "one").status_code, 500)
                self.assertEqual([f["state"] for f in s.all()], ["interrupted"])
                key = s.all()[0]["forecast_id"]
                self.assertEqual((s.start(body, "one") if again == "start" else s.resume(key)).status_code, 202)
                self.assertEqual(len(s.all()), 1)
                self.whole(s, key)

    def test_a_database_of_the_version_before(self):
        repo = SqliteRepository(str(self.path))
        store = forecast.Store(repo)  # it wrote these rows by itself
        trace = store.add_trace(TEXT, {"name": "", "origin": "synthetic", "tz": None})
        planned = forecast.plan(None, "", b"", None, {})
        doc = {"title": "", "trace_id": trace["trace_id"], "config": planned["config"], "model": {"sha256": "0" * 64}, "engine": Fast().build(), "steps": LEAD + COUNT, "targets": planned["targets"], "bindings": planned["bindings"], "graph": {}}
        body = {"trace_id": trace["trace_id"], "first_issue_at": at(LEAD).isoformat(), "lead_in_minutes": LEAD, "intervals": COUNT}
        keys = {}
        for state in ("queued", "running", "cancelled"):
            keys[state] = store.add({**doc, "state": state}, {"model.idf": b"text", "weather.epw": b"epw"})["forecast_id"]
            repo.remember("forecasts", state, api_forecast.ForecastBody(**body).model_dump_json(), {"forecast_id": keys[state]})
        self.assertFalse(repo._all("SELECT 1 FROM sqlite_master WHERE name = 'forecast_attempts'"))
        repo.close()
        s = self.server()
        self.assertEqual({k: s.get(v)["state"] for k, v in keys.items()}, {"queued": "interrupted", "running": "interrupted", "cancelled": "cancelled"})
        for state, key in keys.items():
            self.assertEqual(s.start(body, state).json()["forecast_id"], key)
        self.assertEqual(s.resume(keys["cancelled"]).status_code, 202)
        for key in keys.values():
            self.whole(s, key)
        s.idle()
        self.assertEqual((len(s.all()), s.engine.starts), (3, 3))


class LabTests(unittest.TestCase):
    def setUp(self):
        self.lab, self.stop = experiments.Lab(None), Stop()
        self.addCleanup(self.lab.close)
        self.addCleanup(self.stop.go.set)
        self.first = self.lab.submit({}, lambda *_: self.stop() or {})
        self.assertTrue(self.stop.reached.wait(10))

    def test_a_cancelled_job_leaves_the_queue_and_says_so_once(self):
        dropped = []
        jobs = [self.lab.submit({}, lambda *_: {}, lambda i=i: dropped.append(i)) for i in range(experiments.MAX_WAITING)]
        self.assertEqual(self.lab.cancel(jobs[1]["id"])["state"], "cancelled")
        self.assertEqual(dropped, [1])
        last = self.lab.submit({}, lambda *_: {})
        self.assertRaises(experiments.Full, self.lab.submit, {}, lambda *_: {})
        self.stop.go.set()
        while self.lab.get(last["id"])["state"] != "done":
            time.sleep(0.001)
        self.assertEqual((dropped, [self.lab.get(j["id"])["state"] for j in jobs]), ([1], ["done", "cancelled", "done", "done"]))

    def test_closing_tells_every_job_that_never_began(self):
        dropped = []
        for i in range(2):
            self.lab.submit({}, lambda *_: {}, lambda i=i: dropped.append(i) or 1 / 0)
        closing = threading.Thread(target=self.lab.close)
        closing.start()
        for event in list(self.lab.stops.values()):
            self.assertTrue(event.wait(10))
        self.stop.go.set()
        closing.join(20)
        self.assertEqual(dropped, [0, 1])
        self.assertRaises(experiments.Full, self.lab.submit, {}, lambda *_: {})


class Schedule:
    """Lets one thread at a time go on, from one marked place to the next, in an order that the seed fixes."""

    def __init__(self, seed):
        self.rng, self.cond = random.Random(seed), threading.Condition()
        self.actors, self.parked, self.turn, self.over = {}, {}, None, False

    def park(self, ready=lambda: True):
        me = threading.current_thread()
        with self.cond:
            if me not in self.actors or self.over:
                return
            self.parked[me] = ready
            self.cond.notify_all()
            self.cond.wait_for(lambda: self.turn is me or self.over)
            self.turn = None if self.turn is me else self.turn

    def spawn(self, name, work):
        def body():
            try:
                self.park()
                work()
            finally:
                with self.cond:
                    del self.actors[threading.current_thread()]
                    self.cond.notify_all()
        t = threading.Thread(target=body, daemon=True)
        self.actors[t] = name
        t.start()
        return t

    def drive(self, check):
        while True:
            with self.cond:
                if not self.cond.wait_for(lambda: self.turn is None and all(t in self.parked for t in self.actors), 20):
                    raise AssertionError(f"stuck: {[n for t, n in self.actors.items() if t not in self.parked]}")
                able = sorted((t for t in self.actors if self.parked[t]()), key=self.actors.get)
                check()
                if not able:
                    return
                self.turn = self.rng.choice(able)
                del self.parked[self.turn]
                self.cond.notify_all()

    def end(self):
        with self.cond:
            self.over = True
            self.cond.notify_all()


class RandomTests(Base):
    def one(self, seed):
        schedule = Schedule(seed)
        rng, servers, answers, bad = random.Random(seed + 1000), [], {}, []
        path = self.folder / f"seed{seed}.sqlite"

        def server():
            s = self.server(path)

            class Turns(queue.Queue):
                def get(self):
                    schedule.park(lambda: not self.empty())
                    item = super().get()
                    schedule.park()
                    return item
            s.lab.waiting, s.engine.hook = Turns(), lambda n: schedule.park()
            s.lab.thread = schedule.spawn(f"lab{len(servers)}", s.lab._loop)
            s.call = {r.endpoint.__name__: r.endpoint for r in s.app.routes if hasattr(r, "endpoint")}
            servers.append(s)
            return s
        first = server()
        trace = first.body()["trace_id"]
        bodies = [api_forecast.ForecastBody(**{**first.body(), "trace_id": trace, "title": t}) for t in "ab"]
        db = first.repo

        def act(op, pick):
            s = servers[-1]
            ids = [f for (f,) in db._all("SELECT forecast_id FROM forecasts ORDER BY created_at, forecast_id")]
            try:
                if op == "start":
                    key, body = f"key{pick % 2}", bodies[pick % 5 == 4]
                    answers.setdefault(key, set()).add((body.title, s.call["start_forecast"](body, key)["forecast_id"]))
                elif op == "restart":
                    server()
                elif ids:
                    s.call[op](ids[pick % len(ids)])
            except (HTTPException, Conflict) as exc:
                if getattr(exc, "status_code", 409) not in (409, 429):
                    bad.append(exc)
            except Exception as exc:  # noqa: BLE001
                bad.append(exc)

        def client(plan):
            for op, pick in plan:
                schedule.park()
                act(op, pick)

        def check():
            """After every single step."""
            rows = db._all("SELECT forecast_id, state FROM forecasts")
            opened = db._all("SELECT forecast_id FROM forecast_attempts WHERE ended_at IS NULL")
            self.assertEqual(len(opened), len(set(opened)))
            self.assertLessEqual({f for f, state in rows if state in ("queued", "running")}, {f for (f,) in opened})
            self.assertEqual([(f, state) for f, state in rows if (f,) in opened and state not in ("queued", "running", "cancelled")], [])  # an end that a replaced worker wrote
            self.assertLessEqual({state for _, state in rows}, {"queued", "running", "done", "cancelled", "interrupted"})

        def settled():
            self.assertEqual(bad, [])
            check()
            self.assertEqual(db._all("SELECT 1 FROM forecast_attempts WHERE ended_at IS NULL"), [])
            for s in servers:
                self.assertTrue(s.lab.waiting.empty())
                self.assertLessEqual({d["state"] for d in s.lab.docs.values()}, {"done", "cancelled", "failed"})
            for key, got in answers.items():
                self.assertLessEqual(len(got), 1, key)  # none, when the queue was full each time
            self.assertEqual(len(db._all("SELECT 1 FROM forecasts")), len({f for got in answers.values() for _, f in got} | {f for (f,) in db._all("SELECT json_extract(answer, '$.forecast_id') FROM answers WHERE scope = 'forecasts'")}))
            for (f, state) in db._all("SELECT forecast_id, state FROM forecasts"):
                rows = forecast.Store.steps(SimpleNamespace(repo=db), f)
                self.assertEqual([x["k"] for x in rows], list(range(len(rows))))
                self.assertIsNotNone(chain_of(rows, self.seed))
                self.assertTrue(state != "done" or len(rows) == LEAD + COUNT)
        self.planning = schedule.park
        try:
            for i in range(3):
                ops = [(rng.choices(("start", "cancel_forecast", "resume_forecast", "restart"), (5, 4, 4, 3))[0], rng.randrange(60)) for _ in range(rng.randint(3, 5))]
                schedule.spawn(f"client{i}", lambda ops=[("start", i), *ops]: client(ops))
            schedule.drive(check)
            settled()
            # Whatever happened, everything that is not finished can be finished: no place and no attempt was lost.
            for (f, state) in db._all("SELECT forecast_id, state FROM forecasts"):
                if state != "done":
                    servers[-1].call["resume_forecast"](f)
                    schedule.drive(check)
            settled()
            self.assertEqual({(state, forecast.Store.count(SimpleNamespace(repo=db), f)) for f, state in db._all("SELECT forecast_id, state FROM forecasts")}, {("done", LEAD + COUNT)})
        finally:
            self.planning = lambda: None
            schedule.end()
            for s in servers:
                s.close()

    def test_random_orders_of_starts_cancels_resumes_and_restarts(self):
        with mock.patch.object(experiments, "MAX_WAITING", 1):
            for seed in range(50):
                with self.subTest(seed=seed):
                    self.one(seed)


if __name__ == "__main__":
    unittest.main()
