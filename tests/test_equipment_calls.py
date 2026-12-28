"""Equipment calls, release and precedence without requiring EnergyPlus."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "energyplus-twin"))
from twin_server.eplus_adapter import EnergyPlusAdapter
from twin_server.runner import RunThread


class EquipmentCallTests(unittest.TestCase):
    def setUp(self):
        self.calibration = patch("twin_server.eplus_adapter.model.calibration", return_value={
            "model": {"heating_setpoint_c": 21, "cooling_setpoint_c": 24}})
        self.calibration.start()
        self.addCleanup(self.calibration.stop)
        self.adapter = EnergyPlusAdapter(Path("unused"))
        self.state = type("State", (), {})()
        self.state.data = {"commands": {}, "overrides": {}, "sample": {}, "conn": self}
        self.state.stopped = False
        self.state.time_s = self.state.step_index = 0
        self.sent = []
        self.adapter._receive = lambda state, timeout: {}

    def send(self, message):
        self.sent.append(message)

    def advance(self, values):
        self.adapter.advance(self.state, 60, values)
        return self.sent[-1][1]

    def write(self, values):
        self.adapter.write_points(self.state, values)
        return self.adapter.read_points(self.state)

    def test_advance_transitions_and_release(self):
        self.assertEqual(self.advance({"heating_setpoint_c": 21, "heat_call": 1})["heating_setpoint_c"], 23)
        self.assertEqual(self.advance({"heat_call": 0})["heating_setpoint_c"], 5)
        self.assertEqual(self.advance({"heat_call": None})["heating_setpoint_c"], 21)
        self.assertEqual(self.advance({"cool_call": 1})["cooling_setpoint_c"], 22)
        self.assertEqual(self.advance({"cool_call": 0})["cooling_setpoint_c"], 45)
        self.assertNotIn("cooling_setpoint_c", self.advance({"cool_call": None}))

    def test_write_override_precedence_and_release(self):
        self.advance({"heat_call": 1})
        self.assertEqual(self.write({"heat_call": 0})["heating_setpoint_c"], 5)
        self.assertEqual(self.write({"heat_call": None})["heating_setpoint_c"], 23)
        self.advance({"heat_call": None})
        self.assertIsNone(self.adapter.read_points(self.state)["heating_setpoint_c"])
        self.assertEqual(self.write({"cool_call": 1})["cooling_setpoint_c"], 22)
        self.assertEqual(self.write({"cool_call": 0})["cooling_setpoint_c"], 45)
        self.assertIsNone(self.write({"cool_call": None})["cooling_setpoint_c"])

    def test_conflicts_are_atomic_on_both_paths(self):
        self.advance({"heat_call": 1})
        for method in (self.advance, self.write):
            with self.assertRaisesRegex(ValueError, "cannot both"):
                method({"cool_call": 1})
            self.assertEqual(self.adapter.read_points(self.state)["heat_call"], 1)
            self.assertIsNone(self.adapter.read_points(self.state)["cool_call"])
        self.assertEqual(self.advance({"heat_call": 0, "cool_call": 1})["cooling_setpoint_c"], 22)

    def test_stale_clear_and_enable_precedence(self):
        self.write({"heat_call": 1, "unit_enable": 0})
        self.assertEqual(self.adapter.read_points(self.state)["unit_enable"], 0)
        points = self.write({"heat_call": None, "unit_enable": None})
        self.assertIsNone(points["heating_setpoint_c"])
        self.assertIsNone(points["unit_enable"])

    def test_stale_override_reveals_underlying_command(self):
        self.advance({"heat_call": 1})
        self.write({"heat_call": 0})
        repo = Mock()
        repo.update_run.return_value = {"last_input_at": None}
        thread = RunThread(SimpleNamespace(adapter=self.adapter, repo=repo), {"run_id": "test-run", "step_seconds": 20, "last_input_at": 10}, "")
        thread.state, thread.last_input = self.state, 10.0
        with patch("twin_server.runner.time.monotonic", return_value=69), patch("twin_server.runner.time.time", return_value=1e12):
            thread.relinquish_if_stale()  # 59 s old; a wall clock that jumps does not release it
            self.assertEqual(self.adapter.read_points(self.state)["heating_setpoint_c"], 5)
        with patch("twin_server.runner.time.monotonic", return_value=71):
            thread.relinquish_if_stale()
        repo.add_command.assert_called_once()  # the release is part of the record of the run
        self.assertEqual(self.adapter.read_points(self.state)["heating_setpoint_c"], 23)
        self.assertIsNone(thread.run_doc["last_input_at"])

    def test_payload_conflict_is_rejected_by_input_validation(self):
        with self.assertRaisesRegex(ValueError, "cannot both"):
            EnergyPlusAdapter.check_inputs({"heat_call": 1, "cool_call": 1})


if __name__ == "__main__":
    unittest.main()
