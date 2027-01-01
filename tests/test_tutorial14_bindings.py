"""The bindings file of Lesson 14: it fits its schema and the simulator, and names no platform."""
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

    def test_the_example_fits(self):
        self.assertEqual(check.problems(self.bindings, SIM), [])
        roles = {b["role"] for b in self.bindings["bindings"]}
        self.assertLessEqual({"zone_temp", "supply_air_temp", "outdoor_temp", "heat_call", "cool_call", "fan_cmd"}, roles)

    def test_mistakes_are_named(self):
        def broken(change):
            rows = copy.deepcopy(self.bindings)
            change(rows["bindings"])
            return " / ".join(check.problems(rows, SIM))
        self.assertIn("role is missing", broken(lambda b: b[0].pop("role")))
        self.assertIn("colour is unknown", broken(lambda b: b[0].update(colour="red")))
        self.assertIn("two bindings are called zone_temp", broken(lambda b: b.append(b[0])))
        self.assertIn("no point made_up", broken(lambda b: b[0].update(sim_point="made_up")))

    def test_the_lesson_code_names_no_platform(self):
        words = re.compile(r"normal[ _-]?framework|\bnf[_-]|import deploy_nf", re.I)
        files = [*(LAB / "bindings").glob("*"), *LAB.glob("*.py"), *(LAB / "twin_server").rglob("*.py")]
        self.assertGreater(len(files), 8)
        for path in files:
            if path.is_file():
                self.assertIsNone(words.search(path.read_text(encoding="utf-8")), path.name)


if __name__ == "__main__":
    unittest.main()
