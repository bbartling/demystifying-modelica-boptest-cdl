"""EnergyPlus twin demo API: controllers, demo bundle, reset."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP as EPLUS_APP, COURSE, LABS

sys.path.insert(0, str(EPLUS_APP))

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
        self.assertEqual({x["id"] for x in controllers["controllers"]}, {"energyplus_builtin"})
        demo = c.get("/api/demo").json()
        self.assertIn("O'Hare", demo["weather"]["location"])
        self.assertTrue(demo["models"])
        self.assertIn("external_control_examples", demo)
        health = c.get("/health").json()
        self.assertEqual(health["weather"]["file"], demo["weather"]["file"])

    def test_run_carries_controller_metadata(self):
        c = self.client()
        run = c.post("/api/runs", json={"clock_mode": "batch", "step_seconds": 60,
                                       "inputs": {"heating_setpoint_c": 21, "cooling_setpoint_c": 24}}).json()
        self.assertEqual(run["controller_id"], "energyplus_builtin")
        status = c.get(f"/api/runs/{run['run_id']}").json()
        self.assertIn("controller", status)

    def test_reset_stops_active_runs(self):
        c = self.client()
        run = c.post("/api/runs", json={"clock_mode": "external", "step_seconds": 60}).json()
        rid = run["run_id"]
        self.assertEqual(c.post("/api/runs/reset").json()["stopped"], [rid])


if __name__ == "__main__":
    unittest.main()
