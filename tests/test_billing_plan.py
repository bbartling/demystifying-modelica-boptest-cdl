"""The calibration plan for bills: files and rules without EnergyPlus, and the changed model with it."""
from __future__ import annotations

import datetime as dt
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "energyplus-twin" / "examples" / "calibration"), str(ROOT / "energyplus-twin")]

import isolated_twin  # noqa: E402,F401
import billing_plan as plan  # noqa: E402
from calibration_fit import validate_bills  # noqa: E402
from twin_server import idf  # noqa: E402

ENERGYPLUS = os.environ.get("ENERGYPLUS_DIR")


class PlanTests(unittest.TestCase):
    def test_both_fuels_are_read_on_other_days_and_no_hour_is_lost_or_counted_twice(self):
        year = {"hourly": {"electricity": [1.0] * 8760, "gas": [2.0] * 8760}}
        bills = plan.bills_of(year, 2025, "train")
        for fuel, total in (("electricity", 8760), ("gas", 17520)):
            rows = [b for b in bills if b.fuel == fuel]
            self.assertEqual((len(rows), sum(b.kwh for b in rows)), (12, total))
            for b in rows:
                days = (dt.date.fromisoformat(b.end) - dt.date.fromisoformat(b.start)).days
                self.assertEqual(b.kwh, days * 24 * (1 if fuel == "electricity" else 2))
        validate_bills(bills + plan.bills_of(year, 2026, "validation"))

    def test_the_made_year_moves_temperature_only(self):
        head = "\n".join(["x"] * 8)
        row = ",".join(["2020", "1", "1", "1", "0", "?", "1.0", "-2.0", "80", *["0"] * 26])
        epw = (head + "\n" + "\n".join([row] * 48) + "\n").encode()
        a, b = plan.made_year(epw, 1, 0.0), plan.made_year(epw, 1, 1.2)
        self.assertEqual(a, plan.made_year(epw, 1, 0.0))
        for one, two in zip(a.decode().splitlines()[8:], b.decode().splitlines()[8:]):
            one, two = one.split(","), two.split(",")
            self.assertAlmostEqual(float(two[6]) - float(one[6]), 1.2, delta=0.11)
            self.assertAlmostEqual(float(one[6]) - float(one[7]), 3.0, delta=0.11)
            self.assertEqual(one[8:], row.split(",")[8:])

    def test_every_open_number_has_a_source_a_range_and_a_reason_to_be_open(self):
        for name, p in plan.OPEN.items():
            self.assertTrue(p["low"] < p["value"] < p["high"], name)
            self.assertTrue(p["source"] and p["unit"] and p["objects"] and p["sd"] > 0, name)
            self.assertTrue(p["low"] < plan.TRUTH[name] < p["high"], name)
        self.assertTrue(all(plan.FIXED.values()))

    def test_nothing_in_the_plan_talks_to_a_server(self):
        text = Path(plan.__file__).read_text(encoding="utf-8")
        for word in ("urllib", "requests", "http://", "publish("):
            self.assertNotIn(word, text)


@unittest.skipUnless(ENERGYPLUS, "ENERGYPLUS_DIR is not set")
class ModelTests(unittest.TestCase):
    def test_each_open_number_changes_exactly_its_objects(self):
        text = plan.with_gas(plan.MODEL.read_text(encoding="utf-8"))
        m = idf.Model(text)
        self.assertEqual((len(list(m.all("Coil:Heating:Electric"))), len(list(m.all("Coil:Heating:Fuel")))), (0, 3))
        self.assertEqual(len(list(m.all("Lights"))), 2)
        changed = {"infiltration_ach": 2, "plugs_factor": 2, "lights_w_m2": 2, "burner_efficiency": 3, "cooling_cop": 1}
        for name, count in changed.items():
            new = idf.Model(plan.apply(text, {name: plan.TRUTH[name]}))
            pairs = [(a, b) for a, b in zip(m.items, new.items) if a.fields != b.fields]
            self.assertEqual(len(pairs), count, name)
            for a, b in pairs:
                self.assertEqual(sum(x != y for x, y in zip(a.fields, b.fields)), 1, name)
        with self.assertRaises(ValueError):
            plan.apply(text, {"wall": 1})


if __name__ == "__main__":
    unittest.main()
