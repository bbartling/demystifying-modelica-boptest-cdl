"""Lesson 2 co-simulation interface, without EnergyPlus, OpenModelica, or FMPy."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "labs" / "tutorial02"))
sys.path.insert(0, str(ROOT / "labs" / "tutorial03"))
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
Schedule:Constant,
  Cooling Setpoint,
  Temperature,
  24.0;
ThermostatSetpoint:DualSetpoint,
  Zone One Thermostat,          !- Name
  Heating Setpoint,             !- Heating Setpoint Temperature Schedule Name
  Cooling Setpoint;             !- Cooling Setpoint Temperature Schedule Name
ZoneHVAC:EquipmentList,
  ZONE ONE Equipment List,      !- Name
  ZoneHVAC:IdealLoadsAirSystem, !- Zone Equipment 1 Object Type
  ZONE ONE Ideal Loads Air System, !- Zone Equipment 1 Name
  1,                            !- Zone Equipment 1 Cooling Sequence
  1;                            !- Zone Equipment 1 Heating or No-Load Sequence
ZoneHVAC:IdealLoadsAirSystem,
  ZONE ONE Ideal Loads Air System, !- Name
  ,                                !- Availability Schedule Name
  NODE 1,                          !- Zone Supply Air Node Name
  ,                                !- Zone Exhaust Air Node Name
  ,                                !- Zone Return Air Node Name
  50,                              !- Maximum Heating Supply Air Temperature {C}
  13,                              !- Minimum Cooling Supply Air Temperature {C}
  0.0156,                          !- Maximum Heating Supply Air Humidity Ratio
  0.0077,                          !- Minimum Cooling Supply Air Humidity Ratio
  NoLimit,                         !- Heating Limit
  ,                                !- Maximum Heating Air Flow Rate
  ,                                !- Maximum Sensible Heating Capacity
  NoLimit,                         !- Cooling Limit
  ,                                !- Maximum Cooling Air Flow Rate
  ,                                !- Maximum Total Cooling Capacity
  ,                                !- Heating Availability Schedule Name
  ,                                !- Cooling Availability Schedule Name
  None;                            !- Dehumidification Control Type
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
        script = export_fmu.mos_script()
        load = 'loadModel(Buildings, {"13.0.1"});\ngetErrorString();\n'
        self.assertIn(load + "getVersion(Buildings);\n", script)


class CosimInterfaceTests(unittest.TestCase):
    def test_missing_or_broken_fmu_never_selects_shim(self):
        from unittest.mock import patch
        with self.assertRaisesRegex(SystemExit, "missing CDL FMU"):
            run_cosim.make_controller(Path("missing.fmu"), 600)
        with patch.object(run_cosim, "CdlFmu", side_effect=RuntimeError("broken")):
            with self.assertRaisesRegex(SystemExit, "broken"):
                run_cosim.make_controller(Path(__file__), 600)

    def test_heating_schedule_and_run_period_come_from_the_house_idf(self):
        self.assertEqual(run_cosim.heating_schedule_name(HOUSE_IDF), "Heating Setpoint")
        self.assertEqual(run_cosim.cooling_schedule_name(HOUSE_IDF), "Cooling Setpoint")
        shortened = run_cosim.set_run_period(HOUSE_IDF, 1, 7)
        self.assertIn("1", shortened)
        self.assertIn("7", shortened)
        stepped = run_cosim._replace_object_number(HOUSE_IDF, "Timestep", "6")
        self.assertIn("Timestep,6", stepped.replace(" ", ""))

    def test_fmu_variables_match_the_cdl_connector_names(self):
        variables = [
            {"name": "HeatingThermostat.TSetHeat", "causality": "input", "type": "Real", "unit": "K", "valueReference": 1},
            {"name": "HeatingThermostat.TSetCool", "causality": "input", "type": "Real", "unit": "K", "valueReference": 2},
            {"name": "HeatingThermostat.TRoom", "causality": "input", "type": "Real", "unit": "K", "valueReference": 3},
            {"name": "HeatingThermostat.heating", "causality": "output", "type": "Boolean", "valueReference": 4},
            {"name": "HeatingThermostat.cooling", "causality": "output", "type": "Boolean", "valueReference": 5},
            {"name": "HeatingThermostat.hysHea.y", "causality": "local", "type": "Boolean", "valueReference": 6},
        ]
        refs = run_cosim.resolve_fmu_variables(variables)
        self.assertEqual(refs, {"theat": 1, "tcool": 2, "troom": 3, "heating": 4, "cooling": 5})

        variables[2]["unit"] = "degC"
        with self.assertRaisesRegex(RuntimeError, "kelvin"):
            run_cosim.resolve_fmu_variables(variables)

    def test_live_packet_includes_heat_and_cool_cdl_keys(self):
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
        self.assertEqual(packet["cdlCooling"], "")
        self.assertEqual(packet["names"][0], "ZONE ONE")
        self.assertEqual(hour, 1)
        self.assertEqual(minute, 0)

    def test_prepare_idf_keeps_valid_dual_setpoint_and_names_ideal_loads(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "house.idf"
            source.write_text(HOUSE_IDF, encoding="utf-8")
            dest = Path(tmp) / "out" / "house_cdl.idf"
            schedules = run_cosim.prepare_idf(
                source,
                dest,
                periods=[(1, 1, 1, 4), (7, 1, 7, 3)],
                steps_per_hour=6,
                heat_setpoint_c=21.0,
                cool_setpoint_c=24.0,
            )
            text = dest.read_text(encoding="utf-8")
        self.assertEqual(schedules["ideal_loads_unit"], "ZONE ONE Ideal Loads Air System")
        self.assertEqual(schedules["supply_node"], "NODE 1")
        self.assertIn("Output:Variable,NODE 1,System Node Mass Flow Rate,Timestep;", text)
        self.assertEqual(schedules["heat_setpoint_c"], "21")
        self.assertEqual(schedules["cool_setpoint_c"], "24")
        self.assertIn("Timestep,6", text.replace(" ", ""))
        # Valid DualSetpoint only — never inverted 90/-40 pins.
        self.assertNotIn("90", text.split("Heating Setpoint", 1)[-1].split(";", 1)[0])
        self.assertIn("21", text)
        self.assertIn("24", text)
        self.assertNotIn("CDL Heating Availability", text)
        self.assertIn("Output:Variable,*,Zone Mean Air Temperature,Timestep;", text)
        self.assertIn("Zone Air System Sensible Heating Rate", text)
        self.assertIn("Zone Air System Sensible Cooling Rate", text)

    def test_setpoint_changes_do_not_resize_the_supply(self):
        from unittest.mock import patch

        for heat in (19, 21.125, 23):
            with patch.object(run_cosim, "TSET_HEAT_C", heat):
                self.assertEqual(run_cosim.supply_air_command(True, False), (0.26332, 40))
                self.assertEqual(run_cosim.supply_air_command(False, True), (0.26332, 12))

    def test_supply_air_command_stages_like_a_furnace_ac(self):
        flow, temp = run_cosim.supply_air_command(True, False, flow_kg_s=0.26)
        self.assertAlmostEqual(flow, 0.26)
        self.assertEqual(temp, run_cosim.HEAT_SUPPLY_AIR_C)
        flow, temp = run_cosim.supply_air_command(False, True, flow_kg_s=0.26)
        self.assertAlmostEqual(flow, 0.26)
        self.assertEqual(temp, run_cosim.COOL_SUPPLY_AIR_C)
        flow, temp = run_cosim.supply_air_command(False, False, flow_kg_s=0.26)
        self.assertEqual(flow, 0.0)
        with self.assertRaises(ValueError):
            run_cosim.supply_air_command(True, True)

    def test_default_plot_paths_are_under_results_not_tracked_images(self):
        """Running cosim must not dirty tracked images/ unless --update-images."""
        plot_dir = run_cosim.default_plot_dir()
        self.assertEqual(plot_dir, run_cosim.RESULTS)
        self.assertNotEqual(plot_dir.resolve(), run_cosim.IMAGES.resolve())
        for name in run_cosim.COSIM_PLOT_NAMES:
            self.assertEqual((plot_dir / name).parent, plot_dir)
        # open-loop figure helper follows the same rule
        import plot_figures  # noqa: E402

        self.assertEqual(plot_figures.default_plot_dir(), plot_figures.RESULTS)
        self.assertNotEqual(
            plot_figures.default_plot_dir().resolve(),
            plot_figures.IMAGES.resolve(),
        )

    def test_run_all_requires_fmu_controller(self):
        text = (ROOT / "labs" / "tutorial03" / "run_all.py").read_text(encoding="utf-8")
        self.assertIn('"--controller", "fmu"', text)

    def test_room_feedback_is_continuous_only_within_weather_windows(self):
        rows = [dict(month="1", zone_C="22.8"), dict(month="7", T_in_C="25.5", time="00:10")]
        run_cosim.verify_feedback(rows)
        rows[1]["month"] = "1"
        with self.assertRaisesRegex(run_cosim.CosimCheckError, "prior room result"):
            run_cosim.verify_feedback(rows)
        rows[1]["T_in_C"] = "22.8"
        run_cosim.verify_feedback(rows)

    def test_supply_node_readback_detects_ignored_commands(self):
        row = dict(time="12:00", heating=0, cooling=1, supply_flow_kg_s=0.263,
                   supply_temp_C=12, supply_humidity_kg_kg=0.007)
        run_cosim.verify_supply(row, 0.263)
        for key in run_cosim.SUPPLY_REPORTS:
            with self.subTest(key=key), self.assertRaisesRegex(run_cosim.CosimCheckError, key):
                run_cosim.verify_supply({**row, key: 0}, 0.263)
        with self.assertRaises(run_cosim.CosimCheckError):
            run_cosim.verify_supply(dict(row, cooling=0), 0.263)

    def test_multiple_units_require_an_explicit_mapping(self):
        with self.assertRaisesRegex(RuntimeError, "exactly one"):
            run_cosim.ideal_loads_unit_name(HOUSE_IDF + HOUSE_IDF)


class FakeSlave:
    """FMI slave that records doStep and applies heat+cool hysteresis on setReal."""

    def __init__(self):
        self.steps = []
        self.exits = 0
        self.prev_heat = False
        self.prev_cool = False
        self.heating = False
        self.cooling = False

    def setReal(self, refs, values):
        theat_c = values[0] - 273.15
        tcool_c = values[1] - 273.15
        room_c = values[2] - 273.15
        self.heating = run_cosim.heating_command(theat_c, room_c, self.prev_heat)
        self.cooling = run_cosim.cooling_command(tcool_c, room_c, self.prev_cool)
        self.prev_heat = self.heating
        self.prev_cool = self.cooling

    def getBoolean(self, refs):
        if refs == [4]:
            return [self.heating]
        if refs == [5]:
            return [self.cooling]
        # FmuIntervalClock reads heating then cooling separately.
        if len(refs) == 1 and refs[0] == 4:
            return [self.heating]
        return [self.cooling]

    def exitInitializationMode(self):
        self.exits += 1

    def doStep(self, currentCommunicationPoint, communicationStepSize):
        self.steps.append((currentCommunicationPoint, communicationStepSize))


class StepOnlySlave(FakeSlave):
    """Like OpenModelica CS FMUs: setReal stores inputs, only doStep updates outputs."""

    def setReal(self, refs, values):
        self.inputs = (values[0] - 273.15, values[1] - 273.15, values[2] - 273.15)

    def doStep(self, currentCommunicationPoint, communicationStepSize):
        theat_c, tcool_c, room_c = self.inputs
        self.heating = run_cosim.heating_command(theat_c, room_c, self.prev_heat)
        self.cooling = run_cosim.cooling_command(tcool_c, room_c, self.prev_cool)
        self.prev_heat = self.heating
        self.prev_cool = self.cooling
        super().doStep(currentCommunicationPoint, communicationStepSize)


class ClockAndSequenceTests(unittest.TestCase):
    def test_command_reflects_the_t_k_sensor_when_outputs_update_in_dostep(self):
        slave = StepOnlySlave()
        refs = {"theat": 1, "tcool": 2, "troom": 3, "heating": 4, "cooling": 5}
        clock = run_cosim.FmuIntervalClock(slave, refs, dt=600)
        run_cosim.check_heating_sequence(lambda room: clock.advance(21.0, 24.0, room))
        self.assertEqual([t for t, _dt in slave.steps], [i * 600.0 for i in range(9)])

    def test_clock_steps_from_zero_once_per_interval(self):
        slave = FakeSlave()
        refs = {"theat": 1, "tcool": 2, "troom": 3, "heating": 4, "cooling": 5}
        clock = run_cosim.FmuIntervalClock(slave, refs, dt=600)
        for _ in range(4):
            clock.advance(21.0, 24.0, 18.0)
        self.assertEqual(slave.exits, 1)
        self.assertEqual(slave.steps, [(0.0, 600.0), (600.0, 600.0), (1200.0, 600.0), (1800.0, 600.0)])
        self.assertNotIn((0.0, 1200.0), slave.steps)
        self.assertEqual(len(slave.steps), 4)

    def test_hysteresis_memory_and_both_equality_edges(self):
        self.assertFalse(run_cosim.heating_command(21.0, 20.5, False))
        self.assertTrue(run_cosim.heating_command(21.0, 21.5, True))
        self.assertFalse(run_cosim.heating_command(21.0, 21.0, False))
        self.assertTrue(run_cosim.heating_command(21.0, 21.0, True))
        self.assertFalse(run_cosim.cooling_command(24.0, 24.5, False))
        self.assertTrue(run_cosim.cooling_command(24.0, 23.5, True))
        slave = FakeSlave()
        refs = {"theat": 1, "tcool": 2, "troom": 3, "heating": 4, "cooling": 5}
        clock = run_cosim.FmuIntervalClock(slave, refs, dt=60)
        run_cosim.check_heating_sequence(lambda room: clock.advance(21.0, 24.0, room))
        clock2 = run_cosim.FmuIntervalClock(FakeSlave(), refs, dt=60)
        run_cosim.check_cooling_sequence(lambda room: clock2.advance(21.0, 24.0, room))

    def test_exported_fmu_matches_the_plateau_sequence_when_present(self):
        fmu = ROOT / "labs" / "tutorial02" / "build" / "HeatingThermostat.fmu"
        if not fmu.is_file():
            self.skipTest("exported FMU is not on this machine")
        try:
            import fmpy  # noqa: F401
        except ImportError:
            self.skipTest("FMPy is not installed")
        import sys

        mo = ROOT / "labs" / "tutorial02" / "models" / "HeatingThermostat.mo"
        sys.path.insert(0, str(ROOT / "labs" / "tutorial02"))
        from cdl_mo import hysteresis_band_k  # noqa: WPS433

        half_band = hysteresis_band_k(mo)
        ctrl = run_cosim.CdlFmu(fmu, dt=60.0)
        try:
            run_cosim.check_heating_sequence(
                lambda room: ctrl.advance(run_cosim.TSET_HEAT_C, run_cosim.TSET_COOL_C, room),
                half_band=half_band,
            )
        finally:
            ctrl.close()
        ctrl2 = run_cosim.CdlFmu(fmu, dt=60.0)
        try:
            run_cosim.check_cooling_sequence(
                lambda room: ctrl2.advance(run_cosim.TSET_HEAT_C, run_cosim.TSET_COOL_C, room),
                half_band=half_band,
            )
        finally:
            ctrl2.close()

    def test_command_step_starts_at_zero_so_the_first_interval_is_drawn(self):
        rows = [
            {"t_start_s": "0", "t_end_s": "600", "heating": "1", "cooling": "0"},
            {"t_start_s": "600", "t_end_s": "1200", "heating": "0", "cooling": "0"},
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
            (1, "Avg", "HVAC System", "ZONE ONE", "Zone Air System Sensible Heating Rate", "Zone Timestep", "W"),
            (2, "Sum", "HVAC System", "ZONE ONE", "Zone Air System Sensible Heating Energy", "Zone Timestep", "J"),
            (3, "Avg", "HVAC System", "ZONE ONE", "Zone Air System Sensible Cooling Rate", "Zone Timestep", "W"),
            (4, "Sum", "HVAC System", "ZONE ONE", "Zone Air System Sensible Cooling Energy", "Zone Timestep", "J"),
            (5, "Avg", "HVAC System", "ZONE ONE", "Zone Air System Sensible Heating Rate", "Zone Timestep", "kW"),
            (6, "Avg", "HVAC System", "ZONE ONE", "Zone Air System Sensible Heating Rate", "HVAC System Timestep", "W"),
        ],
    )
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
        con.execute("INSERT INTO Time VALUES (?, 1, 1, 1, 0, 0, 60, 0, 1, 'WinterDesignDay', 1, 0)", (time_id,))
        con.execute("INSERT INTO ReportData VALUES (?, ?, 1, 9e6)", (report_id, time_id))
        report_id += 1
        time_id += 1
        con.execute("INSERT INTO Time VALUES (?, 1, 1, 1, 0, 0, 10, 0, 1, 'Monday', 2, 1)", (time_id,))
        con.execute("INSERT INTO ReportData VALUES (?, ?, 1, 8e6)", (report_id, time_id))
        report_id += 1
        time_id += 1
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
        kwh, kwh_sql, rel = run_cosim.reconcile_sensible_energy(
            rows, rate_key="heat_mean_W", energy_key="heat_energy_J",
        )
        expected_j = 1000 * 600 + 0 + 2000 * 300
        self.assertAlmostEqual(kwh, expected_j / 3.6e6)
        self.assertAlmostEqual(kwh_sql, kwh)
        self.assertAlmostEqual(rel, 0.0)

    def test_interval_errors_cannot_cancel_in_total(self):
        rows = [dict(interval_s=600, W=10, J=energy) for energy in (5990, 6010)]
        with self.assertRaises(run_cosim.CosimCheckError):
            run_cosim.reconcile_sensible_energy(rows, rate_key="W", energy_key="J")

    def test_energy_mismatch_is_rejected(self):
        rows = [{
            "interval_s": 600.0, "heat_mean_W": 1000.0, "heat_energy_J": 1.0,
        }]
        with self.assertRaises(run_cosim.CosimCheckError):
            run_cosim.reconcile_sensible_energy(rows, rate_key="heat_mean_W", energy_key="heat_energy_J")


def _grid_row(i, dt, *, heating, cooling=False, heat, cool=0.0, outdoor, room):
    return {
        "t_start_s": f"{i * dt:.1f}",
        "t_end_s": f"{(i + 1) * dt:.1f}",
        "T_in_C": f"{room:.4f}",
        "zone_C": f"{room + 0.1:.4f}",
        "outdoor_C": f"{outdoor:.4f}",
        "heating": "1" if heating else "0",
        "cooling": "1" if cooling else "0",
        "heat_sample_W": f"{heat:.4f}",
        "heat_mean_W": f"{heat:.4f}",
        "cool_mean_W": f"{cool:.4f}",
    }


class CosimValidationTests(unittest.TestCase):
    def _day(self, **overrides):
        dt = 3600.0
        rows = []
        for i in range(24):
            on = i % 2 == 0
            outdoor = -5.0 if i < 12 else 18.0
            # Stay inside the comfort band for the band-fraction check, but keep
            # T_in below the heating setpoint so heating demand is still true.
            room = 20.2 if i < 12 else 22.0
            heat = 1800.0 if on and i < 12 else 0.0
            row = _grid_row(i, dt, heating=on and i < 12, heat=heat, outdoor=outdoor, room=room)
            rows.append(row)
        for key, value in overrides.items():
            if key == "drop":
                rows = rows[:value]
            elif key == "mutate":
                value(rows)
        return rows

    def _validate(self, rows, **kwargs):
        defaults = {
            "n_days": 1,
            "steps_per_hour": 1,
            "require_heating_actuator": True,
            "require_cooling_actuator": False,  # synthetic day is winter-only
            "heat_setpoint_c": 21.0,
            "cool_setpoint_c": 24.0,
        }
        defaults.update(kwargs)
        return run_cosim.validate_cosim_rows(rows, **defaults)

    def test_a_uniform_day_passes_without_an_rc_cycle_limit(self):
        summary = self._validate(self._day())
        self.assertEqual(summary["rows"], 24)
        self.assertGreater(summary["switches"], 0)
        self.assertEqual(summary["actuator"], "changed")
        self.assertEqual(summary["simultaneous_heat_cool"], 0)
        self.assertGreaterEqual(summary["band_fraction"], run_cosim.BAND_FRACTION_MIN)
        self.assertIn("comfort_fraction", summary)
        self.assertEqual(summary["comfort_low_C"], run_cosim.COMFORT_REPORT_LOW_C)
        self.assertEqual(summary["comfort_high_C"], run_cosim.COMFORT_REPORT_HIGH_C)

    def test_missing_cooling_actuator_fails_when_required(self):
        with self.assertRaises(run_cosim.CosimCheckError) as caught:
            self._validate(self._day(), require_cooling_actuator=True)
        self.assertIn("Cooling actuator was not exercised", str(caught.exception))

    def test_simultaneous_heat_and_cool_fails(self):
        def both(rows):
            rows[2]["heating"] = "1"
            rows[2]["cooling"] = "1"
        with self.assertRaises(run_cosim.CosimCheckError) as caught:
            self._validate(self._day(mutate=both))
        self.assertIn("both ON", str(caught.exception))

    def test_missing_heating_output_fails(self):
        def blank(rows):
            rows[3]["heat_mean_W"] = ""
        with self.assertRaises(run_cosim.CosimCheckError):
            self._validate(self._day(mutate=blank))

    def test_one_ignored_call_or_missing_cooling_fails(self):
        for key, value in (("heat_mean_W", "0"), ("cool_mean_W", ""), ("cool_mean_W", "-10")):
            rows = self._day()
            rows[2][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(run_cosim.CosimCheckError):
                self._validate(rows)

    def test_truncated_run_fails(self):
        with self.assertRaises(run_cosim.CosimCheckError) as caught:
            self._validate(self._day(drop=10))
        self.assertIn("Expected 24", str(caught.exception))

    def test_ignored_actuator_under_demand_fails(self):
        def flat(rows):
            for row in rows:
                row["outdoor_C"] = "-8.0000"
                row["T_in_C"] = "18.0000"
                row["heat_mean_W"] = "0.0000"
                row["heat_sample_W"] = "0.0000"
        with self.assertRaises(run_cosim.CosimCheckError) as caught:
            self._validate(self._day(mutate=flat))
        self.assertIn("Ignored heating actuator", str(caught.exception))

    def test_off_above_the_tolerance_fails(self):
        def leak(rows):
            for row in rows:
                if row["heating"] == "0":
                    row["heat_mean_W"] = "500.0000"
        with self.assertRaises(run_cosim.CosimCheckError) as caught:
            self._validate(self._day(mutate=leak))
        self.assertIn("heating OFF delivered", str(caught.exception))

    def test_energyplus_error_summary_prefers_severe_lines(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "eplusout.err"
            path.write_text(
                "Program Version\n** Severe ** bad object\n** Fatal ** Ends\n",
                encoding="utf-8",
            )
            text = run_cosim.energyplus_error_summary(path)
        self.assertIn("** Severe **", text)
        self.assertIn("** Fatal **", text)


if __name__ == "__main__":
    unittest.main()
