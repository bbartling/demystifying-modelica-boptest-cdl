"""The questions about the HVAC of a model: each fault is found with its evidence, each healthy counterexample is not, and what is missing stays unknown."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path[:0] = [str(APP), str(APP / "examples" / "buildings")]
import make  # noqa: E402
from twin_server import graph, idf, plausibility, schedules  # noqa: E402

ROOT = Path(os.environ.get("ENERGYPLUS_DIR") or r"C:\EnergyPlusV26-1-0")
HAS_EP = (ROOT / ("energyplus.exe" if os.name == "nt" else "energyplus")).is_file() and (ROOT / "Energy+.schema.epJSON").is_file()
DAY = ["Through: 12/31", "For: Weekdays", "Until: 7:00", 0, "Until: 18:00", 1, "Until: 24:00", 0, "For: AllOtherDays", "Until: 24:00", 0]


@unittest.skipUnless(HAS_EP, "EnergyPlus is not installed")
class DesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = idf.Model(make.office(ROOT, floors=2), idf.schema(ROOT))
        cls.loops = [i.get(0) for i in cls.m.all("AirLoopHVAC")]
        cls.day = next(l for l in cls.loops if cls.fan(cls.m, l).get(1) == "Office hours")
        cls.always = next(l for l in cls.loops if l != cls.day)

    @staticmethod
    def fan(m, loop):
        return next(i for i in m.all("Fan:VariableVolume") if i.get(0).startswith(loop))

    def set(self, m, item, key, value):
        return m.set(item, m.sch.index_of(item.kind, key), value)

    def look(self, m, check, name=None):
        rows = [f for f in plausibility.design(m)["findings"] if f["check"] == check and (name is None or f["name"] == name)]
        self.assertTrue(rows, (check, name))
        return rows[0]

    def with_people(self, m, hours=DAY):
        zones = [z.get(0) for z in m.all("Zone")]
        m = m.append("ZoneList", ["Everyone", *zones]).append("Schedule:Compact", ["Present", "Any", *hours])
        return m.append("People", ["Staff", "Everyone", "Present", "People", 2, "", "", 0.3, "", "Met"])

    # --- cold supply ---
    def test_zones_without_heat_are_named_and_the_others_are_not(self):
        bare = {i.get(0) for i in self.m.all("AirTerminal:SingleDuct:VAV:NoReheat")}
        found = [f for f in plausibility.design(self.m)["findings"] if f["check"] == "cold_supply"]
        zones = {z["id"]: z["name"] for z in graph.build(self.m, [])["zones"]}
        self.assertEqual({f"{zones[z]} VAV" for f in found if f["state"] == "attention" for z in f["zones"]}, bare)
        self.assertTrue(all(e["line"] for f in found for e in f["evidence"]))

    def test_warm_enough_supply_is_fine(self):
        m = self.m
        for item in list(m.all("SetpointManager:Scheduled")):
            m = self.set(m, next(i for i in m.all("SetpointManager:Scheduled") if i.get(0) == item.get(0)), "schedule_name", "Warm")
        m = m.append("Schedule:Compact", ["Warm", "Any", "Through: 4/30", "For: AllDays", "Until: 24:00", 24, "Through: 12/31", "For: AllDays", "Until: 24:00", 13])
        for loop in self.loops:
            self.assertEqual(self.look(m, "cold_supply", loop)["state"], "fine")

    def test_an_unreadable_schedule_is_unknown(self):
        m = self.m
        for item in list(m.all("SetpointManager:Scheduled")):
            m = self.set(m, next(i for i in m.all("SetpointManager:Scheduled") if i.get(0) == item.get(0)), "schedule_name", "From a file")
        self.assertEqual({self.look(m, "cold_supply", l)["state"] for l in self.loops}, {"unknown"})

    # --- hours ---
    def test_a_small_value_of_a_schedule_is_on(self):
        got = self.look(self.m, "operating_hours", self.day)
        self.assertEqual(got["state"], "attention")
        self.assertIn("every value above zero as on", got["claim"])

    def test_with_people_the_empty_hours_are_counted(self):
        m = self.with_people(self.m)
        self.assertEqual(self.look(m, "operating_hours", self.always)["state"], "attention")
        m = self.set(m, self.fan(m, self.always), "availability_schedule_name", "Present")
        self.assertEqual((self.look(m, "operating_hours", self.always)["state"], self.look(m, "occupied_without_air", self.always)["state"]), ("fine", "fine"))
        late = [*DAY[:4], "Until: 22:00", *DAY[5:]]
        m = self.with_people(self.set(self.m, self.fan(self.m, self.always), "availability_schedule_name", "Short").append("Schedule:Compact", ["Short", "Any", *DAY]), late)
        self.assertEqual(self.look(m, "occupied_without_air", self.always)["state"], "attention")

    def test_a_building_that_is_never_empty_may_run_always(self):
        m = self.with_people(self.m, ["Through: 12/31", "For: AllDays", "Until: 24:00", 1])
        self.assertEqual(self.look(m, "operating_hours", self.always)["state"], "fine")

    # --- the rest ---
    def test_a_terminal_without_a_limit_for_its_coil(self):
        self.assertEqual(self.look(self.m, "reheat_limit")["state"], "fine")
        item = next(iter(self.m.all("AirTerminal:SingleDuct:VAV:Reheat")))
        got = self.look(self.set(self.m, item, "maximum_reheat_air_temperature", ""), "reheat_limit")
        self.assertEqual((got["state"], got["evidence"][0]["name"]), ("attention", item.get(0)))

    def test_free_cooling(self):
        self.assertEqual((self.look(self.m, "free_cooling", self.day)["state"], self.look(self.m, "free_cooling", self.always)["state"]), ("fine", "attention"))

    def test_a_shared_schedule_is_named(self):
        got = self.look(self.m, "enable_schedule", self.day)
        self.assertEqual(got["state"], "attention")
        self.assertIn("ElectricEquipment", got["claim"])
        self.assertEqual(self.look(self.m, "enable_schedule", self.always)["state"], "fine")
        both = self.set(self.m, self.fan(self.m, self.day), "availability_schedule_name", "Always")
        self.assertIn(self.day, self.look(both, "enable_schedule", self.always)["claim"])

    def test_sized_values_are_unknown_and_never_fine(self):
        for check in ("air_flow_balance", "plant_flow"):
            self.assertEqual({f["state"] for f in plausibility.design(self.m)["findings"] if f["check"] == check}, {"unknown"})

    def fixed(self, fan, each, outside=0.1):
        m = self.m
        for kind in ("AirTerminal:SingleDuct:VAV:Reheat", "AirTerminal:SingleDuct:VAV:NoReheat"):
            for name in [i.get(0) for i in m.all(kind)]:
                m = self.set(m, m.one(kind, name), "maximum_air_flow_rate", each)
        for loop in self.loops:
            m = self.set(m, self.fan(m, loop), "maximum_flow_rate", fan)
            m = self.set(m, next(i for i in m.all("Controller:OutdoorAir") if i.get(0).startswith(loop)), "minimum_outdoor_air_flow_rate", outside)
        return m

    def test_flows(self):
        got = self.look(self.fixed(2.0, 0.2), "air_flow_balance", self.day)
        self.assertEqual((got["state"], got["sums"]["terminals_largest_not_coincident_m3_s"]), ("fine", 3.2))
        self.assertIn("do not all peak", got["claim"])
        self.assertNotRegex(got["claim"], "(?i)code|violat")
        self.assertEqual(self.look(self.fixed(0.5, 0.2), "air_flow_balance", self.day)["state"], "attention")
        self.assertEqual(self.look(self.fixed(2.0, 0.2, outside=2.5), "air_flow_balance", self.day)["state"], "attention")

    def test_a_coil_that_asks_for_more_than_its_loop(self):
        loop = next(iter(self.m.all("PlantLoop")))
        m = self.set(self.m, loop, "maximum_loop_flow_rate", 0.001)
        coils = "Coil:Cooling:Water" if "Chilled" in loop.get(0) else "Coil:Heating:Water"
        for name in [i.get(0) for i in m.all(coils)]:
            item = m.one(coils, name)
            m = self.set(m, item, "design_water_flow_rate" if "Cooling" in coils else "maximum_water_flow_rate", 0.002)
        self.assertEqual(self.look(m, "plant_flow")["state"], "attention")

    def test_a_curve_that_is_not_one_at_its_rating(self):
        chiller = next(iter(self.m.all("Chiller:Electric:EIR")))
        self.assertEqual(self.look(self.m, "curve_at_rating", None)["state"], "fine")
        curve = self.m.one("Curve:Biquadratic", self.m.value(chiller, "cooling_capacity_function_of_temperature_curve_name"))
        m = self.set(self.m, curve, "coefficient1_constant", float(self.m.value(curve, "coefficient1_constant")) + 0.4)
        got = self.look(m, "curve_at_rating")
        self.assertEqual((got["state"], len(got["evidence"])), ("attention", 1))

    def test_every_question_says_what_it_rests_on(self):
        for f in plausibility.design(self.m)["findings"]:
            with self.subTest(f["id"]):
                self.assertIn(f["state"], ("attention", "unknown", "fine"))
                if f["state"] == "attention":
                    self.assertTrue(f["evidence"] and f["next_measurement"])


class ScheduleTests(unittest.TestCase):
    def week(self, *fields):
        return schedules.week(idf.Model(idf.render("Schedule:Compact", ["S", "", *fields]), None), "s")

    def test_days_and_hours(self):
        got = self.week(*DAY)
        self.assertEqual(round(sum(got) / len(got), 4), round(5 * 11 / 168, 4))

    def test_what_is_not_whole_is_unknown(self):
        self.assertIsNone(self.week("Through: 6/30", "For: AllDays", "Until: 24:00", 1))
        self.assertIsNone(self.week("Through: 12/31", "For: Weekdays", "Until: 24:00", 1))
        self.assertIsNone(self.week("Through: 12/31", "For: AllDays", "Interpolate: Average", "Until: 24:00", 1))


class RunTests(unittest.TestCase):
    """What a run did, with made values. The same comparison with EnergyPlus is in the evidence of the review."""

    def setUp(self):
        e = lambda i, category, **more: {"id": i, "category": category, "type": category, "name": i, "serves": ["zone:z"], **more}
        self.doc = {"zones": [{"id": "zone:z", "name": "Z"}], "equipment": [e("loop:a", "air loop"), e("coil:c", "cooling coil", parent="loop:a"), e("fan:f", "fan", parent="loop:a"), e("box:b", "air terminal"), e("coil:r", "heating coil", parent="box:b")], "points": []}
        for owner, leaf in (("zone:z", "temp_c"), ("zone:z", "heating_setpoint_sensed_c"), ("zone:z", "cooling_rate_w"), ("coil:c", "total_cooling_w"), ("coil:r", "heating_w"), ("fan:f", "flow_kg_s"), ("box:b", "outlet_temp_c"), ("box:b", "outlet_flow_kg_s")):
            self.doc["points"].append({"object": owner, "name": f"{owner[-1]}.{leaf}", "direction": "output"})

    def sample(self, room=20.0, set_=21.0, supply=13.0, cool=0.0, heat=0.0, flow=0.2):
        return {"z.temp_c": room, "z.heating_setpoint_sensed_c": set_, "z.cooling_rate_w": 100.0, "c.total_cooling_w": cool, "r.heating_w": heat, "f.flow_kg_s": 1.0, "b.outlet_temp_c": supply, "b.outlet_flow_kg_s": flow}

    def states(self, *samples):
        return {f["check"]: f for f in plausibility.observed(self.doc, samples)}

    def test_values_of_different_minutes_are_not_joined(self):
        got = self.states(*[self.sample(cool=5000), self.sample(heat=5000)] * 40)
        self.assertEqual(got["heating_and_cooling"]["state"], "fine")
        got = self.states(*[self.sample(cool=5000, heat=2000)] * 60)
        self.assertEqual((got["heating_and_cooling"]["state"], got["heating_and_cooling"]["overlap_kwh"]), ("attention", 2.0))

    def test_cold_air_into_a_cold_room(self):
        self.assertEqual(self.states(*[self.sample(room=18)] * 60)["cold_supply"]["state"], "attention")
        for healthy in (dict(room=18, supply=35), dict(room=18, flow=0.0), dict(room=20.5)):
            self.assertEqual(self.states(*[self.sample(**healthy)] * 60)["cold_supply"]["state"], "fine", healthy)

    def test_missing_values_and_short_runs_are_unknown(self):
        self.assertEqual(self.states(*[{**self.sample(room=18), "b.outlet_temp_c": None}] * 60)["cold_supply"]["state"], "unknown")
        self.assertEqual({f["state"] for f in self.states(*[self.sample(room=18)] * 10).values()}, {"unknown"})


if __name__ == "__main__":
    unittest.main()
