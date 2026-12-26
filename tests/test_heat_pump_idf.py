"""Regression tests for the shared little-house heat pump IDF fragment."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

sys.path.insert(0, str(LABS))
T00 = LABS / "tutorial00"
sys.path.insert(0, str(T00))

from heat_pump_idf import (  # noqa: E402
    FAN_ONOFF_FIELDS_AFTER_NAME,
    IDS,
    _strip_ideal_loads_hvac_objects,
    assert_zone_hvac_wiring,
    fan_onoff_fields,
    heat_pump_objects,
    replace_ideal_loads_hvac,
    zone_hvac_wiring,
)
from make_idf import write_idf  # noqa: E402


class FanOnOffFieldOrderTests(unittest.TestCase):
    def test_fan_onoff_numeric_fields_precede_air_nodes(self):
        text = heat_pump_objects()
        fields = fan_onoff_fields(text)
        self.assertEqual(fields[0].lower(), "fan:onoff")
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


class ZoneHvacWiringTests(unittest.TestCase):
    def _assert_clean_wiring(self, text: str) -> None:
        assert_zone_hvac_wiring(text)
        wire = zone_hvac_wiring(text)
        self.assertEqual(wire["pthp_air_inlet"], IDS.return_node)
        self.assertEqual(wire["pthp_air_outlet"], IDS.supply_node)
        self.assertEqual(wire["zone_exhaust_node"], wire["pthp_air_inlet"])
        self.assertEqual(wire["zone_inlet_node"], wire["pthp_air_outlet"])
        self.assertFalse(wire["zone_return_node"])

    def test_lesson0_make_idf_wiring(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "box.idf"
            write_idf(path, 1.2, 14.0, "26.1", 41.98, -87.92, -6, 201)
            text = path.read_text(encoding="utf-8")
        self._assert_clean_wiring(text)
        fan_onoff_fields(text)

    def test_heat_pump_objects_template_wiring(self):
        self._assert_clean_wiring(heat_pump_objects())

    def test_strip_ideal_loads_preserves_output_meters_after_equipment_list(self):
        snippet = """
ZoneHVAC:IdealLoadsAirSystem, IL,
  Always On, ZONE ONE Supply, , 50, 13, 0.0156, 0.0075, , 21, 0.009, , ,
  NoLimit, , , NoLimit, , , , Continuous, , ;

ZoneHVAC:EquipmentList,
  ZONE ONE Equipment List,                !- Name
  SequentialLoad,                         !- Load Distribution Scheme
  ZoneHVAC:IdealLoadsAirSystem,           !- Zone Equipment Object Type 1
  IL,                                     !- Zone Equipment Name 1
  1,                                      !- Zone Equipment Cooling Sequence 1
  1;                                      !- Zone Equipment Heating Sequence 1

Output:Meter:MeterFileOnly,
  Cooling:Electricity,                    !- Key Name
  Monthly;                                !- Reporting Frequency
Output:Meter:MeterFileOnly,
  Heating:Electricity,                    !- Key Name
  Monthly;                                !- Reporting Frequency
"""
        stripped = _strip_ideal_loads_hvac_objects(snippet)
        self.assertNotIn("ZoneHVAC:EquipmentList", stripped)
        self.assertNotIn("ZONE ONE Equipment List", stripped)
        self.assertNotIn("ZoneHVAC:IdealLoadsAirSystem, IL", stripped)
        self.assertIn("Output:Meter:MeterFileOnly", stripped)
        self.assertIn("Cooling:Electricity", stripped)
        self.assertIn("Heating:Electricity", stripped)
        self.assertEqual(stripped.count("Output:Meter:MeterFileOnly"), 2)

    def test_replace_ideal_loads_openstudio_snippet_wiring(self):
        openstudio_snippet = """
ZoneHVAC:IdealLoadsAirSystem, IL,
  Always On, ZONE ONE Supply, , 50, 13, 0.0156, 0.0075, , 21, 0.009, , ,
  NoLimit, , , NoLimit, , , , Continuous, , ;

ZoneHVAC:EquipmentList, ZoneEquipment, SequentialLoad, ZoneHVAC:IdealLoadsAirSystem, IL, 1, 1;

ZoneHVAC:EquipmentConnections,
  ZONE ONE,                    !- Zone Name
  ZoneEquipment,               !- Zone Conditioning Equipment List Name
  ZONE ONE Inlet Node List,    !- Zone Air Inlet Node or NodeList Name
  ,                            !- Zone Air Exhaust Node or NodeList Name
  ZONE ONE Node,               !- Zone Air Node Name
  ZONE ONE Return Node;        !- Zone Return Air Node or NodeList Name

NodeList,
  ZONE ONE Inlet Node List,    !- Name
  ZONE ONE Inlet Node;         !- Node 1 Name

Output:Meter, Electricity:Facility, monthly;
"""
        patched = replace_ideal_loads_hvac(openstudio_snippet)
        self.assertIn("ZoneHVAC:PackagedTerminalHeatPump", patched)
        self.assertNotIn("ZoneHVAC:IdealLoadsAirSystem", patched)
        self.assertNotIn("ZONE ONE Inlet Node List", patched)
        wire = zone_hvac_wiring(patched)
        self.assertEqual(wire["zone_air_node"], "ZONE ONE Node")
        self._assert_clean_wiring(patched)

    def test_patch_heat_pump_file_helper(self):
        sys.path.insert(0, str(LABS / "tutorial01"))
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
        with tempfile.NamedTemporaryFile("w", suffix=".idf", delete=False, encoding="utf-8") as handle:
            handle.write(ideal_snippet)
            path = Path(handle.name)
        try:
            patch_idf_path(path)
            patched = path.read_text(encoding="utf-8")
        finally:
            path.unlink(missing_ok=True)
        self._assert_clean_wiring(patched)


if __name__ == "__main__":
    unittest.main()
