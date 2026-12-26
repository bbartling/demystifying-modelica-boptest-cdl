import math
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "demystifying-modelica-boptest-cdl"))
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

    def test_discovery_is_read_only_and_leaves_meter_zero_unresolved(self):
        rows = inv.discover(self.ex, 1)
        self.assertIn(("?", "OutputMeter", "", "", "Electricity:Facility", "J"), rows)
        self.assertEqual(sum(r[0] == "?" for r in rows), 1)
        self.ex.set_actuator_value.assert_not_called()

    def test_meter_zero_needs_a_checked_version_and_equal_readings(self):
        rows = inv.discover(self.ex, 1)
        readable = lambda *args: inv.confirm_meter_zero(rows, *args).count(
            ("R", "OutputMeter", "", "", "Electricity:Facility", "J")) == 1
        first, good = "Electricity:Facility", [627432.86, 70290.0]
        self.assertTrue(readable("26.1.0-abc", first, good, good))
        for args in (("24.2.0", first, good, good), ("26.1.0", "Electricity:HVAC", good, good),
                     ("26.1.0", first, good, [627432.86, 1.0]), ("26.1.0", first, good, good[:1]),
                     ("26.1.0", first, [], []), ("26.1.0", first, [math.nan], [math.nan])):
            with self.subTest(args=args):
                self.assertFalse(readable(*args))

    def test_only_the_facility_meter_can_be_confirmed(self):
        self.ex.get_meter_handle.side_effect = lambda state, name: -1
        rows = inv.confirm_meter_zero(inv.discover(self.ex, 1), "26.1.0", "Electricity:Facility", [1.0], [1.0])
        self.assertEqual([r[4] for r in rows if r[0] == "?"], ["Electricity:HVAC"])

    def test_meter_file_is_read_by_name_and_frequency(self):
        text = ("Program Version\n7,1,Electricity:Facility [J] !Hourly\n8,1,Electricity:Facility [J] !TimeStep\n"
                "9,1,Electricity:HVAC [J] !TimeStep\nEnd of Data Dictionary\n7,1.0\n8,2.0\n9,3.0\n8,4.0\nEnd of Data\n")
        self.assertEqual(inv.reported_meter(text), [2.0, 4.0])


SPEC = inv.Probe("test system", ("Pump", "Pump Mass Flow Rate", "P1"), 5.0, "kg/s", 1e-6, (7, 21), 12,
                 inv.Signal("Pump Electricity Rate", "P1", "W", 10.0), inv.Signal("Pump Mass Flow Rate", "P1", "kg/s", 0.05),
                 15, conditions=(inv.Condition("Chiller Electricity Rate", "C1", 1.0, 1e9, "the chiller must run"),))


def run(write, flow=5.0, after=0):
    """One 24 h run at 4 steps per hour. The override starts at interval 48 and is held for 4 intervals."""
    rows = []
    for i in range(96):
        held = write and 48 <= i < 52 + after
        rows.append({"id": [7, 21, i // 4, i % 4 + 1], "values": {
            "response": 300.0 if held else 60.0, "target": flow if held else 1.0, "condition0": 900.0}})
    return {"code": 0, "errors": [], "discovered": True, "handles": {"actuator": 3, "response": 1, "target": 2, "condition0": 4},
            "before": 0.0 if write else None, "echoes": [5.0] * 4 if write else [], "after": 5.0 if write else None,
            "steps_per_hour": 4, "intervals": rows}


class ProbeVerdictTest(unittest.TestCase):
    def judge(self, change=lambda base, test: None, **kwargs):
        base, test = run(False), run(True, **kwargs)
        change(base, test)
        return inv.evaluate(SPEC, base, test)

    def test_a_clean_probe_answers_every_question(self):
        got = self.judge()
        self.assertEqual((got["status"], got["reasons"]), ("valid", []))
        self.assertEqual(list(got["flags"].values()), [True] * 6)
        self.assertEqual(got["recovery_min"], 15)

    def test_an_effect_is_not_tracking(self):
        got = self.judge(flow=1.38)  # commanded 5 kg/s, delivered 1.38
        self.assertTrue(got["flags"]["command_echoed"] and got["flags"]["response_observed"])
        self.assertIs(got["flags"]["target_tracked"], False)

    def test_one_missed_interval_fails_tracking_even_if_the_mean_is_right(self):
        def swing(base, test):
            for i, x in zip((49, 50, 51), (4.5, 5.0, 5.5)):
                test["intervals"][i]["values"]["target"] = x
        self.assertIs(self.judge(swing)["flags"]["target_tracked"], False)

    def test_an_unmoved_sensor_is_valid_and_recovery_is_not_judged(self):
        got = self.judge(lambda base, test: test.update(intervals=run(False)["intervals"]))
        self.assertEqual(got["status"], "valid")
        self.assertIs(got["flags"]["response_observed"], False)
        self.assertIsNone(got["flags"]["recovery_observed"])

    def test_late_or_brief_return_to_baseline(self):
        self.assertEqual(self.judge(after=3)["recovery_min"], 60)
        self.assertIs(self.judge(after=7)["flags"]["recovery_observed"], False)  # back for one interval only

    def test_no_target_sensor_leaves_tracking_open(self):
        from dataclasses import replace
        base, test = run(False), run(True)
        self.assertIsNone(inv.evaluate(replace(SPEC, target=None), base, test)["flags"]["target_tracked"])

    def test_failed_preconditions_are_invalid_and_judge_nothing(self):
        cases = {
            "failed simulation": (lambda b, t: t.update(code=1), "exit code 1"),
            "failed baseline": (lambda b, t: b.update(code=1), "baseline run"),
            "callback error": (lambda b, t: t.update(errors=["ValueError: boom"]), "boom"),
            "API error": (lambda b, t: t.update(errors=["RuntimeError: EnergyPlus API error flag set by a read"]), "API error"),
            "truncated log": (lambda b, t: t.update(intervals=t["intervals"][:60]), "60 of 96"),
            "no design day": (lambda b, t: (b.update(intervals=[]), t.update(intervals=[])), "0 of 96"),
            "other intervals": (lambda b, t: b["intervals"][50].update(id=[7, 22, 0, 1]), "same intervals"),
            "invalid sensor": (lambda b, t: t["handles"].update(response=-1), "handle"),
            "unknown actuator": (lambda b, t: t.update(discovered=False), "API list"),
            "rejected write": (lambda b, t: t.update(echoes=[0.0] * 4), "not echoed"),
            "partly overwritten": (lambda b, t: t.update(echoes=[5.0, 5.0, 2.0, 5.0]), "not echoed"),
            "NaN echo": (lambda b, t: t.update(echoes=[5.0, 5.0, math.nan, 5.0]), "not echoed"),
            "NaN sensor": (lambda b, t: t["intervals"][50]["values"].update(response=math.nan), "finite"),
            "infinite sensor": (lambda b, t: b["intervals"][50]["values"].update(target=math.inf), "finite"),
            "different start": (lambda b, t: b["intervals"][47]["values"].update(target=2.0), "before the write"),
            "wrong conditions": (lambda b, t: [r["values"].update(condition0=0.0) for r in b["intervals"] + t["intervals"]],
                                 "chiller must run"),
        }
        for name, (change, reason) in cases.items():
            with self.subTest(name):
                got = self.judge(change)
                self.assertEqual(got["status"], "invalid")
                self.assertIn(reason, "; ".join(got["reasons"]))
                self.assertEqual([got["flags"][f] for f in inv.FLAGS[3:]], [None] * 3)


class RunModelTest(unittest.TestCase):
    """run_model against a stand-in for the EnergyPlus API."""

    def fake(self, run_energyplus):
        api = Mock()
        api.runtime.run_energyplus.side_effect = lambda state, args: run_energyplus(api)
        module = SimpleNamespace(EnergyPlusAPI=lambda: api)
        return api, patch.dict("sys.modules", {"pyenergyplus": SimpleNamespace(api=module), "pyenergyplus.api": module})

    def test_callback_error_stops_the_run_and_frees_the_state(self):
        def step(ex, state):
            raise ValueError("bad sensor")

        def energyplus(api):
            callback = api.runtime.callback_end_zone_timestep_after_zone_reporting.call_args[0][1]
            callback("s")
            callback("s")  # EnergyPlus may call once more before it stops
            return 0
        api, modules = self.fake(energyplus)
        with modules:
            code, errors = inv.run_model(Path("."), "x.idf", "out", end=step)
        self.assertEqual((code, errors), (0, ["ValueError: bad sensor"]))
        api.runtime.stop_simulation.assert_called_once()
        api.state_manager.delete_state.assert_called_once()

    def test_state_is_freed_when_energyplus_itself_raises(self):
        def crash(api):
            raise OSError("library lost")
        api, modules = self.fake(crash)
        with modules, self.assertRaises(OSError):
            inv.run_model(Path("."), "x.idf", "out")
        api.state_manager.delete_state.assert_called_once()


class RootTest(unittest.TestCase):
    def test_cli_beats_environment(self):
        with patch.dict(os.environ, {"ENERGYPLUS_DIR": "/from/env"}):
            self.assertEqual(inv.find_root("/from/cli"), Path("/from/cli").resolve())

    def test_environment_used_without_cli(self):
        with patch.dict(os.environ, {"ENERGYPLUS_DIR": "/from/env"}):
            self.assertEqual(inv.find_root(), Path("/from/env").resolve())


class ReportTest(unittest.TestCase):
    rows = [("W", "Actuator", "Fan", "Fan Pressure Rise", "SUPPLY FAN 1", "Pa"),
            ("W", "Actuator", "System Node Setpoint", "Temperature Setpoint", "NODE 1", "C"),
            ("R", "OutputMeter", "", "", "Electricity:Facility", "J")]
    probe = {"status": "valid", "reasons": [], "before": 0.0, "echo": 100.0, "after": 100.0, "recovery_min": 15,
             "flags": dict(zip(inv.FLAGS, (True, True, True, True, None, True))),
             "response": {"base": 375.8, "test": 62.6}}

    def text(self, **changes):
        return inv.points_list({"5ZoneAirCooled": self.rows}, {"5ZoneAirCooled": dict(self.probe, **changes)}, "26.1.0")

    def test_points_list_has_summary_and_probe(self):
        text = self.text()
        self.assertIn("EnergyPlus 26.1.0", text)
        self.assertIn("| Fan | Fan Pressure Rise | Pa | 1 | SUPPLY FAN 1 | W |", text)
        self.assertIn("| yes | yes | yes | yes | not reported | yes | valid |", text)
        self.assertIn("0 / 100 / 100", text)
        self.assertIn("375.8 / 62.6 (±10 W)", text)
        self.assertIn("| Electricity:Facility | Whole building | J | Meter | R |", text)

    def test_an_invalid_probe_gives_its_reason_and_no_verdict(self):
        text = self.text(status="invalid", reasons=["override run: EnergyPlus exit code 1"], response=None, recovery_min=None,
                         flags=dict(zip(inv.FLAGS, (True, True, False, None, None, None))))
        self.assertIn("| yes | yes | no | not judged | not judged | not judged | invalid |", text)
        self.assertIn("exit code 1", text)
        self.assertNotIn("unchanged", text)

    def test_committed_list_has_only_valid_probes(self):
        text = inv.POINTS_LIST.read_text(encoding="utf-8")
        self.assertIn("EnergyPlus 26.1", text)
        for name in inv.MODELS:
            row = next(line for line in text.splitlines() if line.startswith(f"| `{name}` | ") and line.endswith("valid |"))
            self.assertTrue(row.endswith("| valid |"), row)


if __name__ == "__main__":
    unittest.main()
