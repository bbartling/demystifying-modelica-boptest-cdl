import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from labs.tutorial11 import inventory as inv


def point(what, name, kind, key, unit=""):
    return SimpleNamespace(what=what, name=name, type=kind, key=key, unit=unit)


class CategoryTest(unittest.TestCase):
    def test_buckets(self):
        cases = {
            ("Fan", "Fan Pressure Rise"): inv.HVAC,
            ("Pump", "Pump Mass Flow Rate"): inv.HVAC,
            ("Coil Speed Control", "Unitary System DX Coil Speed Value"): inv.HVAC,
            ("Plant Component Boiler:HotWater", "On/Off Supervisory"): inv.HVAC,
            ("Zone Temperature Control", "Heating Setpoint"): inv.HVAC,
            ("Schedule:Compact", "Schedule Value"): inv.SCHEDULES,
            ("System Node Setpoint", "Temperature Setpoint"): inv.NODES,
            ("Fan", "Fan Autosized Air Flow Rate"): inv.OTHER,
            ("Sizing:Zone", "Zone Design Cooling Load"): inv.OTHER,
            ("Surface", "Construction State"): inv.OTHER,
            ("Weather Data", "Outdoor Dry Bulb"): inv.OTHER,
        }
        for (component, control), expected in cases.items():
            with self.subTest(component=component, control=control):
                self.assertEqual(inv.category(component, control), expected)


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.ex = Mock()
        self.ex.get_api_data.return_value = [
            point("Actuator", "Fan", "Fan Pressure Rise", "F1", "Pa"),
            point("OutputVariable", "Zone Mean Air Temperature", "", "ZONE 1", "C"),
            point("OutputMeter", "", "", "Electricity:Facility", "J"),
            point("OutputMeter", "", "", "Electricity:HVAC", "J"),
        ]
        self.ex.get_actuator_handle.return_value = 3
        self.ex.get_variable_handle.return_value = 4
        # EnergyPlus returns -1 for meter index 0 (Electricity:Facility).
        self.ex.get_meter_handle.side_effect = lambda state, name: -1 if name == "Electricity:Facility" else 7

    def test_discovery_is_read_only_and_resolves_facility_meter(self):
        rows = inv.discover(self.ex, 1)
        self.assertEqual({r[0] for r in rows}, {"R", "W"})
        self.assertIn(("R", "OutputMeter", "", "", "Electricity:Facility", "J"), rows)
        self.ex.set_actuator_value.assert_not_called()

    def test_other_missing_meter_stays_unresolved(self):
        self.ex.get_meter_handle.side_effect = lambda state, name: -1
        rows = inv.discover(self.ex, 1)
        self.assertEqual(sum(r[0] == "?" for r in rows), 1)  # Electricity:HVAC only


class RootTest(unittest.TestCase):
    def test_cli_beats_environment(self):
        with patch.dict(os.environ, {"ENERGYPLUS_DIR": "/from/env"}):
            self.assertEqual(inv.find_root("/from/cli"), Path("/from/cli").resolve())

    def test_environment_used_without_cli(self):
        with patch.dict(os.environ, {"ENERGYPLUS_DIR": "/from/env"}):
            self.assertEqual(inv.find_root(), Path("/from/env").resolve())


class ReportTest(unittest.TestCase):
    probe = {"actuator": ["Fan", "Fan Pressure Rise", "SUPPLY FAN 1"], "sensor": ["Fan Electricity Rate", "SUPPLY FAN 1"],
             "day": [1, 21], "value": 100.0, "before": 0.0, "readback": 100.0, "after": 100.0,
             "sensor_hold": 62.6, "sensor_hold_base": 375.8, "sensor_after": 375.8, "sensor_after_base": 375.8}

    def test_response_text(self):
        self.assertEqual(inv.response(self.probe), "Sensor moved vs baseline; returned to baseline after reset")
        stuck = dict(self.probe, sensor_after=100.0)
        self.assertEqual(inv.response(stuck), "Sensor moved vs baseline; still off baseline after reset")
        same = dict(self.probe, sensor_hold=375.8)
        self.assertEqual(inv.response(same), "Readback OK; sensor unchanged vs baseline")

    def test_points_list_has_summary_and_probe(self):
        rows = [("W", "Actuator", "Fan", "Fan Pressure Rise", "SUPPLY FAN 1", "Pa"),
                ("W", "Actuator", "System Node Setpoint", "Temperature Setpoint", "NODE 1", "C"),
                ("R", "OutputMeter", "", "", "Electricity:Facility", "J")]
        text = inv.points_list({"5ZoneAirCooled": rows}, {"5ZoneAirCooled": self.probe}, "24.2.0")
        self.assertIn("EnergyPlus 24.2.0", text)
        self.assertIn("| Fan | Fan Pressure Rise | Pa | 1 | SUPPLY FAN 1 | W |", text)
        self.assertIn("0 -> 100 -> 100 -> 100", text)
        self.assertIn("| Electricity:Facility | Whole building | J | Meter | R |", text)


if __name__ == "__main__":
    unittest.main()
