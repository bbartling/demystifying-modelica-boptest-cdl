"""Bindings and schematic files of Lesson 14: they fit their schemas, each other and the simulator, and name no platform."""
from __future__ import annotations

import copy
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP as EPLUS_APP, COURSE, LABS

LAB = EPLUS_APP
sys.path.insert(0, str(LAB / "bindings"))
sys.path.insert(0, str(LAB))

import check  # noqa: E402
from twin_server.profiles import io_map  # noqa: E402

load = lambda p: json.loads(p.read_text(encoding="utf-8"))
SIM = {*io_map()["outputs"], "heating_power_w", "heating_setpoint_c", "cooling_setpoint_c", "unit_enable", "fan_override"}


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.bindings = load(LAB / "bindings" / "house_bindings.json")
        self.schematic = load(EPLUS_APP / "viewer" / "public" / "schematic.json")

    def test_the_example_and_the_deployed_schematic_fit(self):
        self.assertEqual(check.problems(self.bindings, self.schematic, SIM), [])
        roles = {b["role"] for b in self.bindings["bindings"]}
        self.assertLessEqual({"zone_temp", "supply_air_temp", "outdoor_temp", "heat_call", "cool_call", "fan_cmd"}, roles)

    def test_mistakes_are_named(self):
        def broken(change):
            b, s = copy.deepcopy(self.bindings), copy.deepcopy(self.schematic)
            change(b, s)
            return " / ".join(check.problems(b, s, SIM))
        self.assertIn("role is missing", broken(lambda b, s: b["bindings"][0].pop("role")))
        self.assertIn("colour is unknown", broken(lambda b, s: s["nodes"][0].update(colour="red")))
        self.assertIn("two bindings are called zone_temp", broken(lambda b, s: b["bindings"].append(b["bindings"][0])))
        self.assertIn("no node is called attic", broken(lambda b, s: s["edges"][0].update(to="attic")))
        self.assertIn("no binding is called supply_air_temp", broken(lambda b, s: b["bindings"].pop(1)))
        self.assertIn("no point made_up", broken(lambda b, s: s["nodes"][1]["bind"].update(sim="made_up")))
        self.assertIn("is not one of", broken(lambda b, s: s["edges"][0].update(medium="steam")))

    def test_water_and_new_equipment_need_no_new_schema(self):
        node = lambda i, t, x: {"id": i, "type": t, "x": x, "y": 0, "w": 90, "h": 80, "label": i}
        plant = {"version": 1, "title": "Plant", "size": [400, 200], "nodes": [node("boiler_1", "boiler", 0), node("pump_1", "pump", 200)],
                 "edges": [{"id": "hot", "from": "boiler_1", "to": "pump_1", "medium": "water_supply"}]}
        self.assertEqual(check.problems(self.bindings, plant), [])

    def test_the_lesson_code_names_no_platform(self):
        words = re.compile(r"normal[ _-]?framework|\bnf[_-]|import deploy_nf", re.I)
        files = [*(LAB / "bindings").glob("*"), *LAB.glob("*.py"), *(LAB / "twin_server").rglob("*.py")]
        self.assertGreater(len(files), 8)
        for path in files:
            if path.is_file():
                self.assertIsNone(words.search(path.read_text(encoding="utf-8")), path.name)


if __name__ == "__main__":
    unittest.main()
