import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from labs.tutorial10.inventory import handles, probe


class ScannerTest(unittest.TestCase):
    def setUp(self):
        self.ex = Mock()
        self.ex.api_error_flag.return_value = False
        self.ex.get_api_data.return_value = [
            SimpleNamespace(what="Actuator", name="Fan", type="Fan Pressure Rise", key="F1", unit="Pa"),
            SimpleNamespace(what="OutputVariable", name="Temperature", type="", key="N", unit="C"),
        ]
        self.ex.get_actuator_handle.return_value = 0
        self.ex.get_variable_handle.return_value = -1
        self.rows = handles(self.ex, 1)

    def test_discovery_is_read_only(self):
        self.ex.get_actuator_handle.assert_called_once_with(1, "Fan", "Fan Pressure Rise", "F1")
        self.assertEqual({r[0] for r in self.rows}, {"Unresolved", "Write candidate"})
        self.ex.set_actuator_value.assert_not_called()

    def test_bad_echo_releases(self):
        self.ex.get_actuator_value.return_value = 0
        with self.assertRaises(RuntimeError):
            probe(self.ex, 1, self.rows)
        self.ex.reset_actuator.assert_called_once_with(1, 0)

    def test_probe(self):
        self.ex.get_actuator_value.return_value = 321
        self.assertIn("321", probe(self.ex, 1, self.rows))
        self.ex.reset_actuator.assert_called_once_with(1, 0)
