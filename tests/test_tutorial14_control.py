"""Lesson 14 control policy: comfort vs actuator inputs, owner header, optional API key."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "labs" / "tutorial14"
sys.path.insert(0, str(LAB))

from adapter_contract import FirstOrderLagAdapter  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from twin_server import control_run  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.store import SqliteRepository  # noqa: E402


class ControlRunTests(unittest.TestCase):
    def test_cdl_python_splits_comfort_from_actuators(self):
        comfort, actuator = control_run.split_inputs("cdl_python", {"heating_setpoint_c": 20, "cooling_setpoint_c": 24, "fan_override": 1})
        self.assertEqual(comfort, {"heating_setpoint_c": 20, "cooling_setpoint_c": 24})
        self.assertEqual(actuator, {"fan_override": 1})

    def test_builtin_keeps_setpoints_as_actuators(self):
        comfort, actuator = control_run.split_inputs("energyplus_builtin", {"heating_setpoint_c": 20, "heat_call": 1})
        self.assertEqual(comfort, {})
        self.assertEqual(actuator, {"heating_setpoint_c": 20, "heat_call": 1})

    def test_expand_heat_call(self):
        out = control_run.expand_equipment_calls({"heat_call": 1}, {"heating_setpoint_c": 21, "cooling_setpoint_c": 24})
        self.assertEqual(out["heating_setpoint_c"], 23.0)
        self.assertEqual(out["unit_enable"], 1)


class ControlApiTests(unittest.TestCase):
    def setUp(self):
        self._key = os.environ.pop("TWIN_API_KEY", None)

    def tearDown(self):
        if self._key is not None:
            os.environ["TWIN_API_KEY"] = self._key
        else:
            os.environ.pop("TWIN_API_KEY", None)

    def client(self):
        c = TestClient(create_app(FirstOrderLagAdapter(), SqliteRepository()))
        c.__enter__()
        self.addCleanup(c.__exit__, None, None, None)
        return c

    def test_control_owner_blocks_a_second_client(self):
        c = self.client()
        run = c.post("/api/runs", json={"clock_mode": "external", "control_owner": "alice", "controller_id": "cdl_edge_hook"},
                       headers={"X-Control-Owner": "alice"}).json()
        rid = run["run_id"]
        bad = c.post(f"/api/runs/{rid}/advance", json={"steps": 1, "wait": True}, headers={"X-Control-Owner": "bob"})
        self.assertEqual(bad.status_code, 409)
        ok = c.post(f"/api/runs/{rid}/advance", json={"steps": 1, "wait": True}, headers={"X-Control-Owner": "alice"})
        self.assertIn(ok.status_code, (200, 202))

    def test_optional_api_key(self):
        os.environ["TWIN_API_KEY"] = "secret"
        c = self.client()
        self.assertEqual(c.post("/api/runs", json={"clock_mode": "external"}).status_code, 401)
        self.assertEqual(c.post("/api/runs", json={"clock_mode": "external"}, headers={"Authorization": "Bearer secret"}).status_code, 202)


if __name__ == "__main__":
    unittest.main()