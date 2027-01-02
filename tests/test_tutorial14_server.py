"""Lesson 14 twin server with a small engine in place of EnergyPlus: no simulator, no building platform, no network."""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP as EPLUS_APP, COURSE, LABS

LAB = EPLUS_APP
sys.path.insert(0, str(LAB))

from adapter_contract import EngineAdapter, FirstOrderLagAdapter, RunConfig  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from twin_server import api, model  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402
from twin_server.store import SqliteRepository  # noqa: E402


class LagAdapter(FirstOrderLagAdapter):
    @staticmethod
    def check_inputs(values):
        for name, value in values.items():
            if name != "u":
                raise KeyError("point is not writable: " + name)
            if value is not None:
                float(value)


class BrokenAdapter(LagAdapter):
    def advance(self, state, dt, inputs):
        raise RuntimeError("the engine ended")


class SlowStartAdapter(LagAdapter):
    def start(self, config):
        time.sleep(0.3)
        return super().start(config)


class ServerTests(unittest.TestCase):
    def client(self, adapter=None, **limits):
        repo = SqliteRepository()
        client = TestClient(create_app(adapter or LagAdapter(), repo, **limits))
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return client

    def until(self, client, run_id, done, seconds=10.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            run = client.get(f"/api/runs/{run_id}").json()
            if done(run):
                return run
            time.sleep(0.01)
        self.fail(f"run stayed {run}")

    def start(self, client, **body):
        answer = client.post("/api/runs", json=body)
        self.assertEqual(answer.status_code, 202, answer.text)
        return answer.json()["run_id"]

    def test_service_pages_answer(self):
        c = self.client()
        health = c.get("/health").json()
        self.assertTrue(health["ok"])
        self.assertEqual(health["engine"], "example-first-order")
        self.assertEqual(c.get("/docs").status_code, 200)
        self.assertNotIn("access-control-allow-origin", c.get("/health", headers={"Origin": "http://elsewhere"}).headers)
        self.assertEqual(c.get("/health", headers={"Origin": "http://localhost:5173"}).headers["access-control-allow-origin"], "http://localhost:5173")

    def test_the_first_page_is_the_viewer_or_the_description(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(api, "VIEWER", Path(folder)):
            self.assertEqual(self.client().get("/", follow_redirects=False).headers["location"], "/docs")
            (Path(folder) / "index.html").write_text("<p>the page</p>", encoding="utf-8")
            c = self.client()
            self.assertEqual(c.get("/", follow_redirects=False).headers["location"], "/viewer/")
            self.assertEqual(c.get("/viewer?tab=live", follow_redirects=False).headers["location"], "/viewer/?tab=live")
            for path in ("/", "/viewer/", "/viewer/index.html"):
                answer = c.get(path)
                self.assertEqual((answer.status_code, answer.text), (200, "<p>the page</p>"), path)
                self.assertIn("text/html", answer.headers["content-type"])

    def test_a_run_keeps_the_label_of_its_client_and_reset_stops_it(self):
        c = self.client()
        runs = [self.start(c, clock_mode="external", **more) for more in ({}, {"controller_id": "edge"})]
        self.assertEqual([c.get(f"/api/runs/{r}").json()["controller_id"] for r in runs], ["energyplus_builtin", "edge"])
        self.assertEqual(set(c.post("/api/runs/reset").json()["stopped"]), set(runs))

    def test_a_setpoint_sent_while_the_engine_starts_is_kept(self):
        c = self.client(SlowStartAdapter())
        run = self.start(c, clock_mode="external")
        answer = c.post(f"/api/runs/{run}/inputs", json={"inputs": {"u": 1.0}}, headers={"Idempotency-Key": "early"})
        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertEqual(answer.json()["overrides"], {"u": 1.0})

    def test_external_clock_moves_only_when_told(self):
        c = self.client()
        run = self.start(c, clock_mode="external")
        self.until(c, run, lambda r: r["status"] == "ready")
        done = c.post(f"/api/runs/{run}/advance", json={"steps": 10, "inputs": {"u": 1.0}, "wait": True})
        self.assertEqual(done.status_code, 200, done.text)
        self.assertGreater(done.json()["result"]["points"]["y"], 0.5)
        self.assertEqual(c.get(f"/api/runs/{run}").json()["step_index"], 10)
        time.sleep(0.05)
        self.assertEqual(c.get(f"/api/runs/{run}").json()["step_index"], 10)

    def test_fast_day_reports_progress_and_answers_meanwhile(self):
        c = self.client()
        run = self.start(c, clock_mode="batch", step_seconds=60, config={"steps_per_second": 2000})
        seen = self.until(c, run, lambda r: (r["progress_pct"] or 0) > 5)
        self.assertLess(seen["progress_pct"], 100)
        self.assertTrue(c.get("/health").json()["ok"])  # polling is never blocked by the engine
        end = self.until(c, run, lambda r: r["finished"])
        self.assertEqual((end["step_index"], end["progress_pct"], end["sim_time_s"]), (1440, 100, 86400))

    def test_real_time_keeps_the_pace(self):
        c = self.client()
        run = self.start(c, clock_mode="realtime", step_seconds=60, duration_s=3600, config={"speed": 600})  # one step in 0.1 s
        t0 = time.monotonic()
        self.until(c, run, lambda r: r["step_index"] >= 5)
        self.assertGreater(time.monotonic() - t0, 0.3)
        slow = self.start(c, clock_mode="realtime", step_seconds=60)
        self.until(c, slow, lambda r: r["status"] in ("ready", "running"))
        time.sleep(0.3)
        self.assertLessEqual(c.get(f"/api/runs/{slow}").json()["step_index"], 1)

    def test_inputs_need_a_key_repeat_safely_and_can_be_released(self):
        c = self.client()
        run = self.start(c, clock_mode="external")
        self.until(c, run, lambda r: r["status"] == "ready")
        url = f"/api/runs/{run}/inputs"
        self.assertEqual(c.post(url, json={"inputs": {"u": 5}}).status_code, 422)
        first = c.post(url, json={"inputs": {"u": 5}}, headers={"Idempotency-Key": "a"})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(c.post(url, json={"inputs": {"u": 5}}, headers={"Idempotency-Key": "a"}).json(), first.json())
        self.assertEqual(c.post(url, json={"inputs": {"u": 6}}, headers={"Idempotency-Key": "a"}).status_code, 409)
        self.assertEqual(c.post(url, json={"inputs": {"y": 6}}, headers={"Idempotency-Key": "b"}).status_code, 422)
        self.assertEqual(c.post(url, json={"inputs": {"u": 6}}, headers={"Idempotency-Key": "c", "If-Match-Version": "999"}).status_code, 412)
        c.post(f"/api/runs/{run}/advance", json={"steps": 200, "wait": True})
        c.post(url, json={"inputs": {"u": None}}, headers={"Idempotency-Key": "d"})
        back = c.post(f"/api/runs/{run}/advance", json={"steps": 200, "wait": True}).json()["result"]["points"]
        self.assertLess(back["y"], 0.01)

    def test_values_latest_and_as_a_series(self):
        c = self.client()
        run = self.start(c, clock_mode="external")
        self.until(c, run, lambda r: r["status"] == "ready")
        c.post(f"/api/runs/{run}/advance", json={"steps": 5, "inputs": {"u": 1}, "wait": True})
        latest = c.get(f"/api/runs/{run}/values?source=engine&point=y").json()
        self.assertEqual([(v["point_name"], v["step_index"]) for v in latest], [("y", 5)])
        series = c.get(f"/api/runs/{run}/values?source=engine&point=y&from=2000&limit=3").json()
        self.assertEqual([v["step_index"] for v in series], [3, 4, 5])
        self.assertEqual({p["name"] for p in c.get(f"/api/runs/{run}/points").json()}, {"u", "y", "time_s"})

    def test_stop_is_safe_to_repeat_and_frees_the_place(self):
        c = self.client(max_runs=1)
        run = self.start(c, clock_mode="external")
        self.assertEqual(c.post("/api/runs", json={"clock_mode": "external"}).status_code, 409)
        for _ in range(2):
            self.assertEqual(c.post(f"/api/runs/{run}/stop").status_code, 202)
        self.until(c, run, lambda r: r["status"] == "stopped")
        self.start(c, clock_mode="external")

    def test_a_forgotten_run_stops_by_itself(self):
        c = self.client(idle_stop_s=0.2)
        run = self.start(c, clock_mode="external")
        time.sleep(1.5)
        self.assertEqual(c.app.state.repo.run(run)["status"], "stopped")

    def test_a_lost_engine_is_reported_and_does_not_stop_the_server(self):
        c = self.client(BrokenAdapter())
        run = self.start(c, clock_mode="batch")
        self.assertIn("engine ended", self.until(c, run, lambda r: r["status"] == "failed")["error_text"])
        self.assertTrue(c.get("/health").json()["ok"])

    def test_bad_requests_are_refused_with_a_reason(self):
        c = self.client()
        for body in ({"clock_mode": "sometimes"}, {"step_seconds": 30}, {"config": {"speed": 0}}, {"config": {"start_at": "soon"}}, {"inputs": {"y": 1}}):
            answer = c.post("/api/runs", json=body)
            self.assertEqual(answer.status_code, 422, body)
            self.assertTrue(answer.json()["detail"])
        self.assertEqual(c.get("/api/runs/0b9e6d1c-5f0a-4c57-8f8e-6a1d2c3b4a59").status_code, 404)

    def test_history_survives_a_restart_and_marks_lost_runs(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "t.db")
            repo = SqliteRepository(path)
            repo.add_run({"run_id": "r1", "created_at": "2026-01-01T00:00:00Z", "status": "running", "version": 1})
            repo.db.close()
            again = SqliteRepository(path)
            self.assertEqual(again.run("r1")["status"], "lost")
            again.db.close()

    def test_the_spec_lists_what_the_server_does(self):
        text = (LAB / "openapi.yaml").read_text(encoding="utf-8")
        listed = {p for p in re.findall(r"^  (/\S*):\s*$", text, flags=re.M) if not p.startswith("/api/workers")}
        served = {r for r in self.client().get("/openapi.json").json()["paths"]}
        self.assertEqual(listed - served, set())
        self.assertEqual({p for p in served if p.startswith("/api/") or p == "/health"} - listed, set())


class ModelTests(unittest.TestCase):
    def test_guideline_14_result(self):
        with TestClient(create_app(LagAdapter())) as client:
            doc = client.get("/api/calibration/guideline14").json()
        self.assertTrue(doc["same_model_as_live_twin"])
        self.assertEqual((doc["simulated_days"], len(doc["months"])), (365, 12))
        limits = (doc["monthly"]["limits"], doc["hourly"]["limits"])
        self.assertEqual(limits, ({"nmbe_pct": 5.0, "cvrmse_pct": 15.0}, {"nmbe_pct": 10.0, "cvrmse_pct": 30.0}))
        bill = [m["bill_kwh"] for m in doc["months"]]
        gap = [m["bill_kwh"] - m["model_kwh"] for m in doc["months"]]
        mean = sum(bill) / 12
        self.assertAlmostEqual(abs(sum(gap) / 11 / mean * 100), abs(doc["monthly"]["nmbe_pct"]), delta=0.03)
        self.assertAlmostEqual((sum(g * g for g in gap) / 11) ** 0.5 / mean * 100, doc["monthly"]["cvrmse_pct"], delta=0.03)
        self.assertTrue(doc["monthly"]["pass"])
        self.assertFalse(doc["baseline"]["pass"])
        self.assertFalse(doc["hourly"]["scored"])  # there are no hourly bills, so no claim
        self.assertTrue(doc["holdout"]["scored"] and doc["holdout"]["pass"])
        self.assertFalse(doc["holdout"]["independent"])
        self.assertIn("used in fitting", doc["holdout"]["label"])

    def test_there_is_one_idf_and_it_is_the_scored_lesson_0_house(self):
        found = [p for p in (LAB / "model").rglob("*") if p.suffix.lower() in (".idf", ".epjson", ".osm")]
        self.assertEqual(found, [model.IDF])
        self.assertEqual(model.sha256(model.calibrated_idf()), model.calibration()["model"]["idf_sha256"])
        sys.path.insert(0, str(LABS / "tutorial00"))
        from make_idf import write_idf
        import tempfile
        inputs = model.calibration()["model"]["inputs"]
        site = [float(x) for x in re.search(r"Site:Location,[^,]*,([^;]*);", model.calibrated_idf()).group(1).split(",")]
        with tempfile.TemporaryDirectory() as tmp:
            again = write_idf(Path(tmp) / "house.idf", inputs["infiltration_ach"], inputs["lighting_w_per_m2"], "26.1", *site).read_text(encoding="utf-8")
        self.assertEqual(again, model.calibrated_idf())

    def test_a_live_copy_changes_only_run_control(self):
        import datetime as dt
        objects = lambda text: {" ".join(o.split()) for o in text.split(";")}
        before, live = objects(model.calibrated_idf()), objects(model.live_idf(model.calibrated_idf(), dt.date(2026, 1, 15)))
        self.assertEqual({o.split(",")[0] for o in live - before}, {"Timestep", "RunPeriod"})
        self.assertLessEqual({o.split(",")[0] for o in before - live}, {"Timestep", "RunPeriod", "Output:Meter", "Output:Variable"})

    def test_an_edited_idf_is_refused(self):
        from unittest import mock
        nowhere = mock.patch.dict(os.environ, TWIN_MODEL_DB=str(LAB / "no-such-store.db"))  # no second copy of the original either
        with nowhere, mock.patch.object(model, "sha256", return_value="0" * 64), self.assertRaisesRegex(RuntimeError, "Guideline 14"):
            model.calibrated_idf()

    def test_start_times(self):
        self.assertEqual((model.parse_start("07-15T13:30", -6).month, model.parse_start("07-15T13:30", -6).minute), (7, 30))
        self.assertEqual(model.parse_start("now", -6).year, model.MODEL_YEAR)
        with self.assertRaises(ValueError):
            model.parse_start("tomorrow", -6)

    def test_the_server_names_no_building_platform(self):
        words = re.compile(r"normal[ _-]?framework|\bnf[_-]|boptest|niagara|haystack|bacnet", re.I)
        course_dir = "demystifying-modelica-boptest-cdl"
        for path in [*(LAB / "twin_server").rglob("*"), LAB / "Dockerfile", LAB / "docker-compose.yml"]:
            if path.is_file() and path.suffix != ".pyc":
                text = path.read_text(encoding="utf-8")
                for match in words.finditer(text):
                    window = text[max(0, match.start() - 40) : match.end() + 40]
                    if match.group().lower() == "boptest" and course_dir in window:  # the name of the folder of the course
                        continue
                    self.fail(f"{path.name}: forbidden phrase {match.group()!r}")


@unittest.skipUnless(EnergyPlusAdapter().health().ok, "EnergyPlus 26.1 not found; set ENERGYPLUS_DIR")
class EnergyPlusTests(unittest.TestCase):
    def test_contract_and_physics(self):
        adapter = EnergyPlusAdapter()
        self.assertIsInstance(adapter, EngineAdapter)
        state = adapter.start(RunConfig("r1", "builtin://little-house", adapter.engine, adapter.engine_version, 60, config={"start_at": "01-15"}))
        try:
            cold = adapter.advance(state, 7200, {"heating_setpoint_c": 18, "cooling_setpoint_c": 26}).points
            warm = adapter.advance(state, 7200, {"heating_setpoint_c": 22}).points
            self.assertGreater(warm["zone_temp_c"], cold["zone_temp_c"] + 2)
            off = adapter.advance(state, 3600, {"unit_enable": 0}).points
            self.assertLess(off["zone_temp_c"], warm["zone_temp_c"] - 0.5)
            self.assertLess(off["fan_power_w"], 1)
            adapter.write_points(state, {"fan_override": 1})
            self.assertGreater(adapter.advance(state, 120, {}).points["fan_power_w"], 1)
            with self.assertRaises(ValueError):
                adapter.write_points(state, {"heating_setpoint_c": 27})
            with self.assertRaises(KeyError):
                adapter.write_points(state, {"zone_temp_c": 20})
        finally:
            adapter.stop(state)
            adapter.stop(state)
        self.assertFalse(state.data["process"].is_alive())

    def test_a_day_through_the_api(self):
        with TestClient(create_app()) as c:
            run = c.post("/api/runs", json={"clock_mode": "batch", "step_seconds": 60, "config": {"start_at": "07-15"}}).json()["run_id"]
            end = time.monotonic() + 60
            while not (doc := c.get(f"/api/runs/{run}").json())["finished"] and time.monotonic() < end:
                time.sleep(0.05)
            self.assertEqual((doc["step_index"], doc["error_text"]), (1440, None))
            rows = c.get(f"/api/runs/{run}/values?source=engine&point=zone_temp_c&from=2000&limit=1500").json()
            self.assertGreaterEqual(len(rows), 1440)
            self.assertTrue(all(15 < r["value"] < 32 for r in rows))


if __name__ == "__main__":
    unittest.main()
