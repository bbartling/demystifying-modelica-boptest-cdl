"""Clock and communication interval regressions without an EnergyPlus installation."""
import datetime as dt
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
sys.path.insert(0, str(ROOT / "energyplus-twin"))
sys.path.insert(0, str(ROOT / "energyplus-twin" / "controller"))

from adapter_contract import AdapterState, FirstOrderLagAdapter
from fastapi.testclient import TestClient
from twin_server import catalog, clock, model, runner
from twin_server.api import create_app
from twin_server.store import SqliteRepository
from twin_server.eplus_adapter import EnergyPlusAdapter
import controller_service


class ClockTests(unittest.TestCase):
    def simulate(self, mode, step=600, speed=600, rate=0, slow=0, cancel_at=None):
        clock = SimpleNamespace(now=0.0)
        arrivals = []

        class Event:
            def wait(self, delay):
                if cancel_at is not None and clock.now + delay >= cancel_at:
                    clock.now = cancel_at
                    return True
                clock.now += delay
                return False

            def is_set(self):
                return False

        state = SimpleNamespace(time_s=0, step_index=0)
        thread = SimpleNamespace(
            run_doc={"clock_mode": mode, "step_seconds": step, "speed": speed, "steps_per_second": rate},
            state=state, stop_now=Event(), repo=SimpleNamespace(update_run=lambda *a, **kw: None),
            run_id="test",
        )

        def advance(_):
            arrivals.append(clock.now)
            state.time_s += step
            # Deliberately mimic an engine with internal substeps.
            state.step_index += step // 60
            clock.now += slow

        thread.step = advance
        thread.progress = lambda: {}
        thread.at_end = lambda: state.time_s >= 2 * step
        with patch.object(runner.time, "monotonic", lambda: clock.now):
            runner.RunThread.self_clocked(thread)
        return arrivals

    def test_realtime_uses_model_seconds(self):
        self.assertEqual(self.simulate("realtime"), [1, 2])
        self.assertEqual(self.simulate("realtime", slow=1.5), [1, 2.5])

    def test_paced_batch_uses_number_of_advances(self):
        self.assertEqual(self.simulate("batch", rate=2), [0.5, 1])
        self.assertEqual(self.simulate("batch", rate=2, cancel_at=0.75), [0.5])

    def test_energyplus_coarse_advance_counts_once(self):
        sent = []
        state = AdapterState("test", data={
            "commands": {}, "overrides": {}, "sample": {},
            "conn": SimpleNamespace(send=sent.append),
        })
        adapter = EnergyPlusAdapter()
        with patch.object(adapter, "_receive", return_value={"zone_temp_c": 20}):
            result = adapter.advance(state, 600, {})
        self.assertEqual((result.time_s, result.step_index, len(sent)), (600, 1, 10))

    def test_minute_default_and_explicit_coarse_override(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(catalog.default_step_seconds(), 60)
        with patch.dict("os.environ", {"TWIN_STEP_SECONDS": "600"}):
            self.assertEqual(catalog.default_step_seconds(), 600)

    def test_controller_requests_and_checks_minute_interval(self):
        requests = []

        def request(url, body=None, method=None):
            requests.append((url, body))
            if url.endswith("/api/runs"):
                return {"run_id": "test"}
            if url.endswith("/values?point=zone_temp_c"):
                return [{"value": 20}]
            if url.endswith("/advance"):
                return {"result": {"points": {"zone_temp_c": 20, "heating_power_w": 0, "cooling_power_w": 0}}}
            if url.endswith("/stop"):
                return {}
            return {"status": "ready", "step_seconds": 60}

        with patch.object(controller_service, "request", request):
            controller_service.run(controller_service.CdlBackend(), "http://test", 1440, "01-15", 20, 22, "auto")
        self.assertEqual(requests[0][1]["step_seconds"], 60)
        self.assertEqual(sum(url.endswith("/advance") for url, _ in requests), 1440)

        def coarse(url, body=None, method=None):
            if url.endswith("/api/runs"):
                return {"run_id": "test"}
            return {"status": "ready", "step_seconds": 600}

        with patch.object(controller_service, "request", coarse):
            with self.assertRaisesRegex(controller_service.ControllerError, "60 s"):
                controller_service.run(controller_service.CdlBackend(), "http://test", 1, "01-15", 20, 22, "auto")


class DurationTests(unittest.TestCase):
    """A request for 61 s at a step of 600 s used to simulate 600 s."""

    def client(self):
        client = TestClient(create_app(FirstOrderLagAdapter(), SqliteRepository()))
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return client

    def finish(self, client, **body):
        answer = client.post("/api/runs", json=body)
        self.assertEqual(answer.status_code, 202, answer.text)
        run = answer.json()["run_id"]
        thread = client.app.state.runner.threads.get(run)
        if thread:
            thread.join(20)
        return client.get(f"/api/runs/{run}").json(), client.app.state.repo.values(run, ["time_s"], start="2000", limit=5000)

    def test_a_duration_the_engine_can_not_reach_is_refused_with_the_nearest_ones(self):
        answer = self.client().post("/api/runs", json={"duration_s": 61, "step_seconds": 600})
        self.assertEqual(answer.status_code, 422)
        self.assertIn("use 60 or 120", answer.json()["detail"])

    def test_the_last_step_is_shortened_so_that_a_run_ends_on_time(self):
        client = self.client()
        for duration, times in ((60, [0, 60]), (900, [0, 600, 900]), (1200, [0, 600, 1200])):
            for mode in ("batch", "realtime"):
                with self.subTest(duration=duration, mode=mode):
                    run, rows = self.finish(client, clock_mode=mode, step_seconds=600, duration_s=duration, config={"speed": 3600})
                    self.assertEqual((run["sim_time_s"], run["finished"], run["progress_pct"]), (duration, True, 100))
                    self.assertEqual([r["value"] for r in rows], times)

    def test_an_external_run_ends_on_time_too(self):
        client = self.client()
        run = client.post("/api/runs", json={"clock_mode": "external", "step_seconds": 600, "duration_s": 900}).json()["run_id"]
        result = client.post(f"/api/runs/{run}/advance", json={"steps": 5, "wait": True}).json()["result"]
        self.assertEqual((result["sim_time_s"], result["step_index"], result["finished"]), (900, 2, True))

    def test_a_day_has_1440_steps_and_an_initial_sample(self):
        run, rows = self.finish(self.client(), clock_mode="batch")
        self.assertEqual((run["step_seconds"], run["step_index"], run["sim_time_s"], len(rows)), (60, 1440, 86400, 1441))


class ClockMeaningTests(unittest.TestCase):
    CHICAGO = "America/Chicago"

    def test_standard_time_against_the_clock_of_the_building(self):
        lst = dt.timezone(dt.timedelta(hours=-6))
        self.assertEqual(clock.site_time(dt.datetime(2026, 7, 1, 12, tzinfo=lst), self.CHICAGO), "2026-07-01T13:00:00-05:00")
        self.assertEqual(clock.site_time(dt.datetime(2026, 1, 1, 12, tzinfo=lst), self.CHICAGO), "2026-01-01T12:00:00-06:00")
        with self.assertRaises(ValueError):
            clock.site_time(dt.datetime(2026, 1, 1), self.CHICAGO)

    def test_the_hour_that_happens_twice_and_the_hour_that_does_not(self):
        with self.assertRaisesRegex(ValueError, "happened twice"):
            clock.from_site_time("2026-11-01T01:30", self.CHICAGO)
        first, second = (clock.from_site_time("2026-11-01T01:30", self.CHICAGO, fold) for fold in (0, 1))
        self.assertEqual((first.hour, second - first), (6, dt.timedelta(hours=1)))
        with self.assertRaisesRegex(ValueError, "does not exist"):
            clock.from_site_time("2026-03-08T02:30", self.CHICAGO)
        self.assertEqual(clock.from_site_time("2026-11-01T01:30-06:00", self.CHICAGO), second)
        # Simulation minutes across both changes are even: the engine never leaves standard time.
        for day in ("2026-03-08", "2026-11-01"):
            ends = [e for _, e in clock.intervals(dt.datetime.fromisoformat(day + "T00:00-06:00"), 60, 1440)]
            self.assertEqual({b - a for a, b in zip(ends, ends[1:])}, {dt.timedelta(minutes=1)})
            self.assertEqual(ends[-1] - ends[0], dt.timedelta(minutes=1439))

    def test_leap_day_and_now(self):
        with self.assertRaises(ValueError):
            model.parse_start("02-29", -6)
        leap = dt.datetime(2028, 2, 29, 23, 30, tzinfo=dt.timezone.utc)
        self.assertEqual(model.parse_start("now", -6, leap), dt.datetime(model.MODEL_YEAR, 2, 28, 17, 30))
        self.assertEqual(model.parse_start("now", -6, dt.datetime(2026, 7, 1, 3, tzinfo=dt.timezone.utc)), dt.datetime(2026, 6, 30, 21))

    def test_readings_fall_into_the_interval_that_they_end(self):
        start = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
        ts = lambda text: f"2026-01-01T00:{text}+00:00"
        rows = [{"ts": ts("02:00"), "value": 2}, {"ts": ts("01:00"), "value": 1}, {"ts": ts("00:00"), "value": 0},  # out of order; on the start edge
                {"ts": ts("03:10"), "value": 9, "arrival": ts("03:10")}, {"ts": ts("03:10"), "value": 3, "arrival": ts("06:00")}]
        out = clock.align(rows, start, 60, 5)
        self.assertEqual([r["value"] for r in out], [1, 2, None, 3, None])
        self.assertEqual([r["quality"] for r in out], ["ok", "ok", "missing", "ok", "missing"])
        self.assertEqual((out[3]["duplicates"], out[3]["age_s"], out[3]["end"]), (1, 50.0, ts("04:00")))
        # At 00:04 the correction had not arrived. A forecast sees the first value and is told that more came later.
        early = clock.align(rows, start, 60, 5, known_at=start + dt.timedelta(minutes=4))
        self.assertEqual((early[3]["value"], early[3]["not_yet_arrived"]), (9, 1))
        held = clock.align(rows, start, 60, 5, max_age_s=60)
        self.assertEqual([(r["value"], r["quality"]) for r in held[2:]], [(2, "held"), (3, "ok"), (None, "missing")])
        with self.assertRaises(ValueError):
            clock.align([{"ts": "2026-01-01T00:01:00", "value": 1}], start, 60, 1)


if __name__ == "__main__":
    unittest.main()
