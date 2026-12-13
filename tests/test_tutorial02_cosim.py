"""Lesson 2 co-simulation interface, without EnergyPlus, OpenModelica, or FMPy."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "labs" / "tutorial02"))
sys.path.insert(0, str(ROOT / "labs" / "tutorial04"))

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
        self.assertEqual(packet["cdlHeating"], "")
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
        self.assertIn("Zone Air System Sensible Heating Energy", text)


class FakeSlave:
    """FMI slave that records doStep and applies the CDL hysteresis on setReal."""

    def __init__(self):
        self.steps = []
        self.exits = 0
        self.previous = False
        self.heating = False

    def setReal(self, refs, values):
        tset_c = values[0] - 273.15
        room_c = values[1] - 273.15
        self.heating = run_cosim.heating_command(tset_c, room_c, self.previous)
        self.previous = self.heating

    def getBoolean(self, refs):
        return [self.heating]

    def exitInitializationMode(self):
        self.exits += 1

    def doStep(self, currentCommunicationPoint, communicationStepSize):
        self.steps.append((currentCommunicationPoint, communicationStepSize))


class StepOnlySlave(FakeSlave):
    """Like OpenModelica CS FMUs: setReal stores inputs, only doStep updates the output."""

    def setReal(self, refs, values):
        self.inputs = (values[0] - 273.15, values[1] - 273.15)

    def doStep(self, currentCommunicationPoint, communicationStepSize):
        tset_c, room_c = self.inputs
        self.heating = run_cosim.heating_command(tset_c, room_c, self.previous)
        self.previous = self.heating
        super().doStep(currentCommunicationPoint, communicationStepSize)


class ClockAndSequenceTests(unittest.TestCase):
    def test_command_reflects_the_t_k_sensor_when_outputs_update_in_dostep(self):
        slave = StepOnlySlave()
        clock = run_cosim.FmuIntervalClock(slave, {"tset": 1, "troom": 2, "heating": 3}, dt=600)
        run_cosim.check_heating_sequence(lambda room: clock.advance(21.0, room))
        self.assertEqual([t for t, _dt in slave.steps], [i * 600.0 for i in range(9)])

    def test_clock_steps_from_zero_once_per_interval(self):
        slave = FakeSlave()
        refs = {"tset": 1, "troom": 2, "heating": 3}
        clock = run_cosim.FmuIntervalClock(slave, refs, dt=600)
        for _ in range(4):
            clock.advance(21.0, 18.0)
        self.assertEqual(slave.exits, 1)
        self.assertEqual(slave.steps, [(0.0, 600.0), (600.0, 600.0), (1200.0, 600.0), (1800.0, 600.0)])
        self.assertNotIn((0.0, 1200.0), slave.steps)
        self.assertEqual(len(slave.steps), 4)

    def test_hysteresis_memory_and_both_equality_edges(self):
        self.assertFalse(run_cosim.heating_command(21.0, 20.5, False))
        self.assertTrue(run_cosim.heating_command(21.0, 21.5, True))
        self.assertFalse(run_cosim.heating_command(21.0, 21.0, False))
        self.assertTrue(run_cosim.heating_command(21.0, 21.0, True))
        slave = FakeSlave()
        clock = run_cosim.FmuIntervalClock(slave, {"tset": 1, "troom": 2, "heating": 3}, dt=60)
        run_cosim.check_heating_sequence(lambda room: clock.advance(21.0, room))
        self.assertEqual([t for t, _dt in slave.steps], [i * 60.0 for i in range(9)])

    def test_exported_fmu_matches_the_plateau_sequence_when_present(self):
        fmu = ROOT / "labs" / "tutorial02" / "build" / "HeatingThermostat.fmu"
        if not fmu.is_file():
            self.skipTest("exported FMU is not on this machine")
        try:
            import fmpy  # noqa: F401
        except ImportError:
            self.skipTest("FMPy is not installed")
        ctrl = run_cosim.CdlFmu(fmu, dt=60.0)
        try:
            run_cosim.check_heating_sequence(lambda room: ctrl.advance(run_cosim.TSET_C, room))
            self.assertEqual([step[0] for step in ctrl.clock.steps], [i * 60.0 for i in range(9)])
        finally:
            ctrl.close()

    def test_command_step_starts_at_zero_so_the_first_interval_is_drawn(self):
        rows = [
            {"t_start_s": "0", "t_end_s": "600", "heating": "1"},
            {"t_start_s": "600", "t_end_s": "1200", "heating": "0"},
        ]
        xs, ys = run_cosim.command_step_series(rows)
        self.assertEqual(xs, [0.0, 600 / 3600, 1200 / 3600])
        self.assertEqual(ys, [1.0, 0.0, 0.0])


def _weather_sql(path, *, heat_rates, intervals_min, heat_energy=None, include_traps=True):
    """Minimal eplusout.sql: weather zone-timestep heating, plus rows a reader must ignore."""
    import sqlite3
    if heat_energy is None:
        heat_energy = [rate * minutes * 60.0 for rate, minutes in zip(heat_rates, intervals_min)]
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE EnvironmentPeriods (
            EnvironmentPeriodIndex INTEGER PRIMARY KEY,
            EnvironmentName TEXT,
            EnvironmentType INTEGER
        );
        CREATE TABLE Time (
            TimeIndex INTEGER PRIMARY KEY,
            Month INTEGER, Day INTEGER, Hour INTEGER, Minute INTEGER,
            Dst INTEGER, Interval INTEGER, IntervalType INTEGER,
            SimulationDays INTEGER, DayType TEXT,
            EnvironmentPeriodIndex INTEGER, WarmupFlag INTEGER
        );
        CREATE TABLE ReportDataDictionary (
            ReportDataDictionaryIndex INTEGER PRIMARY KEY,
            IsMeter INTEGER, Type TEXT, IndexGroup TEXT, TimestepType TEXT,
            KeyValue TEXT, Name TEXT, ReportingFrequency TEXT,
            ScheduleName TEXT, Units TEXT
        );
        CREATE TABLE ReportData (
            ReportDataIndex INTEGER PRIMARY KEY,
            TimeIndex INTEGER,
            ReportDataDictionaryIndex INTEGER,
            Value REAL
        );
    """)
    con.execute("INSERT INTO EnvironmentPeriods VALUES (1, 'WinterDesignDay', 1)")
    con.execute("INSERT INTO EnvironmentPeriods VALUES (2, 'Run Period 1', 3)")
    con.executemany(
        "INSERT INTO ReportDataDictionary VALUES (?, 0, ?, 'Zone', ?, ?, ?, ?, '', ?)",
        [
            # Real EnergyPlus files these HVAC variables as TimestepType 'HVAC System'
            # even at the Zone Timestep frequency.
            (1, "Avg", "HVAC System", "ZONE ONE", "Zone Air System Sensible Heating Rate", "Zone Timestep", "W"),
            (2, "Sum", "HVAC System", "ZONE ONE", "Zone Air System Sensible Heating Energy", "Zone Timestep", "J"),
            (3, "Avg", "HVAC System", "ZONE ONE", "Zone Air System Sensible Cooling Rate", "Zone Timestep", "W"),
            (4, "Sum", "HVAC System", "ZONE ONE", "Zone Air System Sensible Cooling Energy", "Zone Timestep", "J"),
            (5, "Avg", "HVAC System", "ZONE ONE", "Zone Air System Sensible Heating Rate", "Zone Timestep", "kW"),
            (6, "Avg", "HVAC System", "ZONE ONE", "Zone Air System Sensible Heating Rate", "HVAC System Timestep", "W"),
        ],
    )
    # Dictionary 6 is the detailed HVAC-substep report of the same variable, so a
    # sloppy name filter would see it. Units on 5 are kW.
    # The reader must keep only dictionary 1 (Avg, W, Zone Timestep).
    report_id = 1
    time_id = 1
    end_min = 0
    for index, (rate, minutes, energy) in enumerate(zip(heat_rates, intervals_min, heat_energy)):
        end_min += minutes
        hour, minute = divmod(end_min, 60)
        con.execute(
            "INSERT INTO Time VALUES (?, 1, 1, ?, ?, 0, ?, -1, 1, 'Monday', 2, 0)",
            (time_id, hour, minute, minutes),
        )
        cool_rate = 250.0 if index == 0 else 0.0
        cool_energy = cool_rate * minutes * 60.0
        for dict_id, value in (
            (1, rate), (2, energy), (3, cool_rate), (4, cool_energy), (5, rate / 1000.0),
        ):
            con.execute("INSERT INTO ReportData VALUES (?, ?, ?, ?)", (report_id, time_id, dict_id, value))
            report_id += 1
        time_id += 1
    if include_traps:
        # Design-day environment, huge rate, must be ignored.
        con.execute("INSERT INTO Time VALUES (?, 1, 1, 1, 0, 0, 60, 0, 1, 'WinterDesignDay', 1, 0)", (time_id,))
        con.execute("INSERT INTO ReportData VALUES (?, ?, 1, 9e6)", (report_id, time_id))
        report_id += 1
        time_id += 1
        # Warmup row on the weather environment.
        con.execute("INSERT INTO Time VALUES (?, 1, 1, 1, 0, 0, 10, 0, 1, 'Monday', 2, 1)", (time_id,))
        con.execute("INSERT INTO ReportData VALUES (?, ?, 1, 8e6)", (report_id, time_id))
        report_id += 1
        time_id += 1
        # Variable HVAC system substep with a huge rate, filed under the detailed
        # dictionary 6 as EnergyPlus does.
        con.execute("INSERT INTO Time VALUES (?, 1, 1, 0, 4, 0, 4, -1, 1, 'Monday', 2, 0)", (time_id,))
        con.execute("INSERT INTO ReportData VALUES (?, ?, 6, 7e6)", (report_id, time_id))
    con.commit()
    con.close()


class SqlEnergyTests(unittest.TestCase):
    def test_interval_mean_ignores_substeps_and_reconciles_energy(self):
        import tempfile
        rates = [1000.0, 0.0, 2000.0]
        minutes = [10, 10, 5]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "eplusout.sql"
            _weather_sql(path, heat_rates=rates, intervals_min=minutes)
            rows = run_cosim.read_zone_timestep_hvac(path)
        self.assertEqual([row["interval_s"] for row in rows], [600.0, 600.0, 300.0])
        self.assertEqual([row["heat_mean_W"] for row in rows], rates)
        self.assertEqual(rows[0]["cool_mean_W"], 250.0)
        self.assertEqual(rows[1]["cool_mean_W"], 0.0)
        self.assertEqual(rows[0]["hour"], 0)
        self.assertEqual(rows[0]["minute"], 10)
        kwh, kwh_sql, rel = run_cosim.reconcile_sensible_energy(
            rows, rate_key="heat_mean_W", energy_key="heat_energy_J",
        )
        expected_j = 1000 * 600 + 0 + 2000 * 300
        self.assertAlmostEqual(kwh, expected_j / 3.6e6)
        self.assertAlmostEqual(kwh_sql, kwh)
        self.assertAlmostEqual(rel, 0.0)
        cool_kwh, cool_sql, _rel = run_cosim.reconcile_sensible_energy(
            rows, rate_key="cool_mean_W", energy_key="cool_energy_J",
        )
        self.assertAlmostEqual(cool_kwh, 250 * 600 / 3.6e6)
        self.assertAlmostEqual(cool_sql, cool_kwh)
        self.assertGreater(cool_kwh, 0.0)
        self.assertNotEqual(round(kwh, 6), round(cool_kwh, 6))

    def test_energy_mismatch_is_rejected(self):
        rows = [{
            "interval_s": 600.0, "heat_mean_W": 1000.0, "heat_energy_J": 1.0,
        }]
        with self.assertRaises(run_cosim.CosimCheckError):
            run_cosim.reconcile_sensible_energy(rows, rate_key="heat_mean_W", energy_key="heat_energy_J")


def _grid_row(i, dt, *, heating, heat, outdoor, room, heat_mean=None):
    on = bool(heating)
    mean = heat if heat_mean is None else heat_mean
    return {
        "t_start_s": f"{i * dt:.1f}",
        "t_end_s": f"{(i + 1) * dt:.1f}",
        "T_in_C": f"{room:.4f}",
        "zone_C": f"{room + 0.1:.4f}",
        "outdoor_C": f"{outdoor:.4f}",
        "heating": "1" if on else "0",
        "setpoint_C": f"{run_cosim.command_setpoint(on):.2f}",
        "heat_sample_W": f"{heat:.4f}",
        "heat_mean_W": f"{mean:.4f}",
        "cool_mean_W": "0.0000",
    }


class CosimValidationTests(unittest.TestCase):
    def _day(self, **overrides):
        dt = 3600.0
        rows = []
        for i in range(24):
            on = i % 2 == 0
            # Cold night, heating demand, ON delivers heat and OFF does not.
            outdoor = -5.0 if i < 12 else 18.0
            room = 18.0 if i < 12 else 21.2
            heat = 1800.0 if on and i < 12 else 0.0
            row = _grid_row(i, dt, heating=on, heat=heat, outdoor=outdoor, room=room)
            rows.append(row)
        for key, value in overrides.items():
            if key == "drop":
                rows = rows[:value]
            elif key == "mutate":
                value(rows)
        return rows

    def test_a_uniform_day_passes_without_an_rc_cycle_limit(self):
        summary = run_cosim.validate_cosim_rows(self._day(), end_day=1, steps_per_hour=1)
        self.assertEqual(summary["rows"], 24)
        self.assertGreater(summary["switches"], 0)
        self.assertIn("room_min_C", summary)
        self.assertIn("heat_kWh", summary)
        self.assertIn("command_on_fraction", summary)
        self.assertEqual(summary["actuator"], "changed")
        self.assertNotIn("cycle_h", summary)

    def test_missing_heating_output_fails(self):
        def blank(rows):
            rows[3]["heat_mean_W"] = ""
        with self.assertRaises(run_cosim.CosimCheckError):
            run_cosim.validate_cosim_rows(self._day(mutate=blank), end_day=1, steps_per_hour=1)

    def test_truncated_run_fails(self):
        with self.assertRaises(run_cosim.CosimCheckError) as caught:
            run_cosim.validate_cosim_rows(self._day(drop=10), end_day=1, steps_per_hour=1)
        self.assertIn("Expected 24", str(caught.exception))

    def test_bad_time_grid_fails(self):
        def gap(rows):
            rows[4]["t_start_s"] = "99999.0"
        with self.assertRaises(run_cosim.CosimCheckError) as caught:
            run_cosim.validate_cosim_rows(self._day(mutate=gap), end_day=1, steps_per_hour=1)
        self.assertIn("uniform grid", str(caught.exception))

    def test_ignored_actuator_under_demand_fails(self):
        def flat(rows):
            for row in rows:
                row["outdoor_C"] = "-8.0000"
                row["T_in_C"] = "18.0000"
                row["heat_mean_W"] = "0.0000"
                row["heat_sample_W"] = "0.0000"
        with self.assertRaises(run_cosim.CosimCheckError) as caught:
            run_cosim.validate_cosim_rows(self._day(mutate=flat), end_day=1, steps_per_hour=1)
        self.assertIn("Ignored actuator", str(caught.exception))

    def test_on_with_no_demand_and_zero_heat_passes(self):
        def warm(rows):
            for row in rows:
                row["outdoor_C"] = "20.0000"
                row["T_in_C"] = "21.4000"
                row["zone_C"] = "21.4000"
                row["heat_mean_W"] = "0.0000"
                row["heat_sample_W"] = "0.0000"
        summary = run_cosim.validate_cosim_rows(self._day(mutate=warm), end_day=1, steps_per_hour=1)
        self.assertEqual(summary["actuator"], "not exercised")
        self.assertAlmostEqual(summary["heat_kWh"], 0.0)

    def test_off_above_the_tolerance_fails(self):
        def leak(rows):
            for row in rows:
                if row["heating"] == "0":
                    row["heat_mean_W"] = "500.0000"
        with self.assertRaises(run_cosim.CosimCheckError) as caught:
            run_cosim.validate_cosim_rows(self._day(mutate=leak), end_day=1, steps_per_hour=1)
        self.assertIn("OFF delivered", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
