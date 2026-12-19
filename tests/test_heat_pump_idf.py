"""Regression tests for the shared little-house heat pump IDF fragment."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "labs"))

from heat_pump_idf import (  # noqa: E402
    FAN_ONOFF_FIELDS_AFTER_NAME,
    fan_onoff_fields,
    heat_pump_objects,
)


class FanOnOffFieldOrderTests(unittest.TestCase):
    def test_fan_onoff_numeric_fields_precede_air_nodes(self):
        text = heat_pump_objects()
        fields = fan_onoff_fields(text)
        self.assertEqual(fields[0].lower(), "fan:onoff")
        # IDD order after name: schedule, five numerics, inlet node, outlet node, ...
        schedule = fields[2]
        efficiency = fields[3]
        pressure = fields[4]
        flow = fields[5]
        motor_eff = fields[6]
        motor_frac = fields[7]
        inlet = fields[8]
        outlet = fields[9]
        self.assertTrue(schedule)
        for label, value in (
            ("fan_total_efficiency", efficiency),
            ("pressure_rise", pressure),
            ("maximum_flow_rate", flow),
            ("motor_efficiency", motor_eff),
            ("motor_in_air_stream_fraction", motor_frac),
        ):
            with self.subTest(label=label):
                float(value)
        self.assertIn("OAMixedNode", inlet)
        self.assertIn("FanOutletNode", outlet)
        self.assertLess(float(flow), float(pressure), msg="flow rate must not sit in the pressure-rise field")
        self.assertEqual(len(FAN_ONOFF_FIELDS_AFTER_NAME), 8)


class PatchHeatPumpTests(unittest.TestCase):
    def test_replace_ideal_loads_installs_single_pthp(self):
        sys.path.insert(0, str(ROOT / "labs" / "tutorial01"))
        from patch_heat_pump import patch_idf_path  # noqa: E402

        ideal_snippet = """
ZoneHVAC:IdealLoadsAirSystem, IL,
  Always On, ZONE ONE Supply, , 50, 13, 0.0156, 0.0075, , 21, 0.009, , ,
  NoLimit, , , NoLimit, , , , Continuous, , ;

ZoneHVAC:EquipmentList, ZoneEquipment, SequentialLoad, ZoneHVAC:IdealLoadsAirSystem, IL, 1, 1;

ZoneHVAC:EquipmentConnections,
  ZONE ONE, ZoneEquipment, ZoneInletNodes, , ZoneAirNode, ZoneReturnNode;

NodeList, ZoneInletNodes, Zone Supply Node;
Output:Meter, Electricity:Facility, monthly;
"""
        import tempfile

        with tempfile.NamedTemporaryFile("w", suffix=".idf", delete=False, encoding="utf-8") as handle:
            handle.write(ideal_snippet)
            path = Path(handle.name)
        try:
            patch_idf_path(path)
            patched = path.read_text(encoding="utf-8")
        finally:
            path.unlink(missing_ok=True)
        self.assertIn("ZoneHVAC:PackagedTerminalHeatPump", patched)
        self.assertNotIn("IdealLoadsAirSystem", patched)
        fan_onoff_fields(patched)


if __name__ == "__main__":
    unittest.main()