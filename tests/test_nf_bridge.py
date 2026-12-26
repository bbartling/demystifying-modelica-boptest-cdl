"""Unit tests for the Lesson 5 Normal Framework read/write bridge (offline mocked)."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

sys.path.insert(0, str(LABS / "tutorial05"))

from nf_bridge import NFBridge  # noqa: E402

try:
    import flask_app  # noqa: E402
except ModuleNotFoundError:
    flask_app = None


class NFBridgeCoreTests(unittest.TestCase):
    def test_unconfigured_bridge_status(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NF_URL", None)
            bridge = NFBridge()
            self.assertFalse(bridge.configured)
            st = bridge.status()
            self.assertFalse(st["configured"])
            self.assertFalse(st["connected"])

    def test_to_live_msg_maps_points_for_unity(self):
        pts = {
            "fpt_active": {"value": 1.0},
            "fpt_heating": {"value": 1.0},
            "fpt_cooling": {"value": 0.0},
            "fpt_heat_setpoint_c": {"value": 35.0},
            "fpt_cool_setpoint_c": {"value": 45.0},
            "fpt_zone_temp_c": {"value": 21.8},
            "fpt_supply_temp_c": {"value": 32.0},
        }
        msg = NFBridge.to_live_msg(pts)
        self.assertEqual(msg["source"], "nf")
        self.assertEqual(msg["names"], ["ZONE ONE"])
        self.assertEqual(msg["temps"], [21.8])
        self.assertTrue(msg["cdlHeating"])
        self.assertFalse(msg["cdlCooling"])
        self.assertEqual(msg["nfHeatSpC"], 35.0)

    def test_invalid_mode_raises(self):
        bridge = NFBridge(url="http://mock-nf")
        with self.assertRaises(ValueError):
            bridge.write_command({"mode": "bogus"})


@unittest.skipUnless(flask_app is not None, "flask is an optional Lesson 5 dependency")
class NFBridgeFlaskTests(unittest.TestCase):
    def test_unconfigured_status_and_write_409(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NF_URL", None)
            client = flask_app.app.test_client()
            st = client.get("/api/nf/status")
            self.assertEqual(st.status_code, 200)
            self.assertFalse(st.get_json()["configured"])
            wr = client.post("/api/nf/write", json={"mode": "heat"})
            self.assertEqual(wr.status_code, 409)

    def test_mocked_write_publishes_live_msg(self):
        fake_status = {
            "configured": True,
            "connected": True,
            "url": "http://mock-nf",
            "app_id": "cdl-fpt-demo",
            "hook_id": "fpt-blast",
            "points": {
                "fpt_active": {"value": 1.0},
                "fpt_heating": {"value": 0.0},
                "fpt_cooling": {"value": 1.0},
                "fpt_heat_setpoint_c": {"value": 12.0},
                "fpt_cool_setpoint_c": {"value": 20.0},
                "fpt_zone_temp_c": {"value": 22.5},
                "fpt_supply_temp_c": {"value": 14.5},
            },
            "last_run": {"pid": "7", "state": "STATE_SUCCESS"},
            "error": None,
        }
        fake_bridge = mock.Mock(spec=NFBridge)
        fake_bridge.configured = True
        fake_bridge.status.return_value = fake_status
        fake_bridge.write_command.return_value = {"ok": True, "trigger": {"pid": "7"}, "status": fake_status}

        with mock.patch.object(flask_app, "get_nf_bridge", return_value=fake_bridge):
            client = flask_app.app.test_client()
            resp = client.post("/api/nf/write", json={"mode": "cool", "elapsed": 10800})
            self.assertEqual(resp.status_code, 200)
            live = client.get("/api/live").get_json()
            self.assertEqual(live["msg"]["source"], "nf")
            self.assertTrue(live["msg"]["cdlCooling"])
            self.assertEqual(live["msg"]["temps"], [22.5])

    def test_nf_bar_script_served(self):
        client = flask_app.app.test_client()
        resp = client.get("/nf-bar.js")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"/api/nf/write", resp.data)


if __name__ == "__main__":
    unittest.main()
