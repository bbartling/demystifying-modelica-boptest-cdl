"""Lesson 14 demo API: controllers, demo bundle, reset and controller_id on runs."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "labs" / "tutorial14"
sys.path.insert(0, str(LAB))

from adapter_contract import FirstOrderLagAdapter  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from twin_server.api import create_app  # noqa: E402
from twin_server.store import SqliteRepository  # noqa: E402


class DemoApiTests(unittest.TestCase):
    def client(self):
        c = TestClient(create_app(FirstOrderLagAdapter(), SqliteRepository()))
        c.__enter__()
        self.addCleanup(c.__exit__, None, None, None)
        return c

    def test_controllers_and_demo_list_models_and_weather(self):
        c = self.client()
        controllers = c.get("/api/controllers").json()
        self.assertEqual(controllers["default"], "energyplus_builtin")
        self.assertEqual({x["id"] for x in controllers["controllers"]},
                         {"energyplus_builtin", "cdl_edge_hook", "cdl_python", "cdl_compose", "fmu_native", "fmu_compose"})
        demo = c.get("/api/demo").json()
        self.assertIn("O'Hare", demo["weather"]["location"])
        self.assertTrue(demo["models"])
        health = c.get("/health").json()
        self.assertEqual(health["weather"]["file"], demo["weather"]["file"])
        self.assertIn("viewer_controllers", health)

    def test_run_carries_controller_metadata(self):
        c = self.client()
        run = c.post("/api/runs", json={"clock_mode": "batch", "controller_id": "cdl_python",
                                       "inputs": {"heating_setpoint_c": 21, "cooling_setpoint_c": 24}}).json()
        self.assertEqual(run["controller_id"], "cdl_python")
        self.assertEqual(run["controller"]["runs_on"], "twin_host")
        native = c.post("/api/runs", json={"clock_mode": "external", "controller_id": "fmu_native"}).json()
        self.assertEqual(native["controller"]["runs_on"], "client_host")
        composed = c.post("/api/runs", json={"clock_mode": "external", "controller_id": "fmu_compose"}).json()
        self.assertEqual(composed["controller"]["runs_on"], "controller_fmu_container")
        status = c.get(f"/api/runs/{run['run_id']}").json()
        self.assertEqual(status["controller"]["label"], run["controller"]["label"])

    def test_client_controllers_need_external_clock(self):
        c = self.client()
        bad = c.post("/api/runs", json={"clock_mode": "batch", "controller_id": "cdl_compose"})
        self.assertEqual(bad.status_code, 422)
        bad2 = c.post("/api/runs", json={"clock_mode": "batch", "controller_id": "fmu_compose"})
        self.assertEqual(bad2.status_code, 422)
        bad3 = c.post("/api/runs", json={"clock_mode": "batch", "controller_id": "fmu_native"})
        self.assertEqual(bad3.status_code, 422)

    def test_reset_stops_active_runs(self):
        c = self.client()
        run = c.post("/api/runs", json={"clock_mode": "external", "controller_id": "energyplus_builtin"}).json()
        rid = run["run_id"]
        self.assertEqual(c.post("/api/runs/reset").json()["stopped"], [rid])


if __name__ == "__main__":
    unittest.main()