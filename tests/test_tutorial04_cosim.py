"""Lesson 4 co-simulation interface, without EnergyPlus, OpenModelica, or FMPy."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "labs" / "tutorial04"))
sys.path.insert(0, str(ROOT / "labs" / "tutorial05"))

import export_fmu  # noqa: E402
import run_cosim  # noqa: E402
from live_stream import timestep_end  # noqa: E402


HOUSE_IDF = """
Timestep,4;
Schedule:Constant,
  Heating Setpoint,
  Temperature,
  21.0;
ThermostatSetpoint:DualSetpoint,
  Zone One Thermostat,          !- Name
  Heating Setpoint,             !- Heating Setpoint Temperature Schedule Name
  Cooling Setpoint;             !- Cooling Setpoint Temperature Schedule Name
RunPeriod,
  Annual, 1, 1, 2024, 12, 31, UseWeatherFile, Yes, Yes, No, Yes, Yes;
"""


class ExportScriptTests(unittest.TestCase):
    def test_mos_exports_a_cs_fmu_of_the_thermostat(self):
        script = export_fmu.mos_script()
        self.assertIn('loadModel(Buildings, {"13.0.1"})', script)
        self.assertIn("HeatingThermostat.mo", script)
        self.assertIn('buildModelFMU(HeatingThermostat, version="2.0", fmuType="cs"', script)

    def test_mos_script_prints_the_loaded_buildings_version(self):
        """omc does not echo the loadModel version; getVersion must print it.

        export_fmu checks the log for the quoted string "13.0.1". Without
        getVersion(Buildings) after loadModel, a successful FMU build exits 1.
        """
        script = export_fmu.mos_script()
        load = 'loadModel(Buildings, {"13.0.1"});\ngetErrorString();\n'
        self.assertIn(load + "getVersion(Buildings);\n", script)


class CosimInterfaceTests(unittest.TestCase):
    def test_on_command_uses_the_upper_deadband_and_off_disables_heating(self):
        self.assertEqual(run_cosim.command_setpoint(True), 21.5)
        self.assertEqual(run_cosim.command_setpoint(False), -50.0)
        self.assertEqual(run_cosim.hold_setpoint(), 21.0)
        self.assertAlmostEqual(run_cosim.kelvin(21.0), 294.15)

    def test_heating_schedule_and_run_period_come_from_the_house_idf(self):
        self.assertEqual(run_cosim.heating_schedule_name(HOUSE_IDF), "Heating Setpoint")
        shortened = run_cosim.set_run_period(HOUSE_IDF, 1, 7)
        self.assertIn("1", shortened)
        self.assertIn("7", shortened)
        self.assertNotIn("12, 31", shortened.replace(" ", ""))
        stepped = run_cosim._replace_object_number(HOUSE_IDF, "Timestep", "6")
        self.assertIn("Timestep,6", stepped.replace(" ", ""))

    def test_fmu_variables_match_the_cdl_connector_names(self):
        variables = [
            {"name": "HeatingThermostat.TSet", "causality": "input", "type": "Real", "valueReference": 1},
            {"name": "HeatingThermostat.TRoom", "causality": "input", "type": "Real", "valueReference": 2},
            {"name": "HeatingThermostat.heating", "causality": "output", "type": "Boolean", "valueReference": 3},
            {"name": "HeatingThermostat.hys.y", "causality": "local", "type": "Boolean", "valueReference": 4},
        ]
        refs = run_cosim.resolve_fmu_variables(variables)
        self.assertEqual(refs, {"tset": 1, "troom": 2, "heating": 3})

    def test_live_packet_matches_the_lesson05_datagram(self):
        hour, minute = timestep_end(0, 4, 4)
        packet = run_cosim.live_packet(
            month=1, day=7, hour=hour, minute=minute, steps_per_hour=4, outdoor=-22.6,
            zones=["ZONE ONE", "ATTIC"], zone_temps=[21.0, -23.4],
            surfaces=["SouthWall"], surface_temps=[4.6],
            hvac_names=["ZONE ONE"], heat_w=[1500.0], cool_w=[0.0],
        )
        self.assertEqual(list(packet), list(run_cosim.LIVE_KEYS))
        self.assertEqual(packet["time"], "Jan 07 01:00")
        self.assertEqual(packet["source"], "cdl-cosim")
        self.assertEqual(packet["names"][0], "ZONE ONE")
        self.assertEqual(hour, 1)
        self.assertEqual(minute, 0)

    def test_prepare_idf_keeps_the_heating_schedule_name(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "house.idf"
            source.write_text(HOUSE_IDF, encoding="utf-8")
            dest = Path(tmp) / "out" / "house_cdl.idf"
            schedule = run_cosim.prepare_idf(source, dest, end_day=7, steps_per_hour=6)
            text = dest.read_text(encoding="utf-8")
        self.assertEqual(schedule, "Heating Setpoint")
        self.assertIn("Timestep,6", text.replace(" ", ""))
        self.assertIn("Output:Variable,*,Zone Mean Air Temperature,Timestep;", text)
        self.assertIn("Zone Air System Sensible Heating Rate", text)


if __name__ == "__main__":
    unittest.main()
