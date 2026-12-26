"""Lessons 1, 3 and 8: what a result proves, and what it does not."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

for lesson in ("tutorial01", "tutorial03", "tutorial08"):
    sys.path.insert(0, str(LABS / lesson))

import blast  # noqa: E402
import compare  # noqa: E402
import cosim_lib as cosim  # noqa: E402


class MonthlyResidualTests(unittest.TestCase):
    def test_cancelling_months_stay_visible_beside_a_perfect_year(self):
        bills = [1000.0] * 12
        model = [1100.0] * 6 + [900.0] * 6
        table = compare.monthly_residuals(bills, {"box": model})
        self.assertEqual(table["box_kwh"].sum(), 0)
        self.assertEqual(list(table["box_pct"]), [10.0] * 6 + [-10.0] * 6)
        self.assertEqual(compare.residual_note("box", table),
                         "box: annual +0.0%, months from -10.0% (month 7) to +10.0% (month 1)")

    def test_sign_is_model_minus_bill(self):
        table = compare.monthly_residuals([100.0] * 12, {"low": [90.0] * 12})
        self.assertTrue((table["low_kwh"] == -10).all())

    def test_incomplete_data_is_rejected(self):
        for bills, model in (([100.0] * 11, [1.0] * 11), ([100.0] * 12, [1.0] * 11), ([100.0] * 12, [1.0] * 11 + [None]),
                             ([0.0] * 12, [1.0] * 12)):
            with self.subTest(bills=len(bills), model=len(model)), self.assertRaises(ValueError):
                compare.monthly_residuals(bills, {"m": model})


def hour(call="", heat=0.0, cool=0.0, **equipment):
    values = dict.fromkeys(cosim.EQUIPMENT_REPORTS, 0.0) | equipment
    values.setdefault("unit_electric_W", 0.0)
    return {"time": "Jan 01 01:00", "t_start_s": 0, "t_end_s": 3600, "heating": int(call == "heat"),
            "cooling": int(call == "cool"), "heat_mean_W": heat, "cool_mean_W": cool, **values}


class EquipmentSummaryTests(unittest.TestCase):
    def test_heat_electricity_and_runtime_stay_apart(self):
        rows = [hour("heat", 3450.0, backup_heat_W=3500.0, fan_W=42.0, unit_electric_W=3542.0),
                hour("cool", cool=3600.0, cool_compressor_W=1200.0, cool_compressor_runtime=0.5, fan_W=42.0, unit_electric_W=1242.0)]
        got = cosim.equipment_summary(rows)
        self.assertAlmostEqual(got["heat_delivered_kWh"], 3.45)
        self.assertEqual((got["heat_compressor_electric_kWh"], got["heat_compressor_runtime_h"], got["heating_call_h"]), (0, 0, 1))
        self.assertAlmostEqual(got["backup_heat_electric_kWh"], 3.5)
        self.assertAlmostEqual(got["cool_delivered_kWh"], 3.6)
        self.assertAlmostEqual(got["cool_compressor_electric_kWh"], 1.2)
        self.assertEqual((got["cool_compressor_runtime_h"], got["cooling_call_h"]), (0.5, 1))

    def test_impossible_equipment_rows_fail(self):
        bad = {"runtime above one": hour("heat", heat_compressor_runtime=1.2),
               "negative power": hour("heat", heat_compressor_W=-5.0),
               "ran without a call": hour("", cool_compressor_runtime=0.4),
               "unit below its parts": hour("heat", backup_heat_W=3500.0, unit_electric_W=100.0),
               "missing": hour("heat", fan_W="")}
        for name, row in bad.items():
            with self.subTest(name), self.assertRaises(cosim.CosimCheckError):
                cosim.equipment_summary([row])


def request(room, compressor=1600.0, cooling=3600.0, runtime=1.0, before=30.0):
    rows = [{"t_start_s": 0, "requested_cooling": 0, "zone_C": before}]
    return rows + [{"t_start_s": 600 * i, "requested_cooling": 1, "command_cool_sp": 20.0, "zone_start_C": room,
                    "zone_C": room - 1, "cool_compressor_W": compressor, "cool_W": cooling, "cool_runtime": runtime}
                   for i in range(1, 7)]


class CoolingVerdictTests(unittest.TestCase):
    withheld = staticmethod(lambda: request(30.0, compressor=0.0, cooling=0.0, runtime=0.0))

    def verdict(self, rows, baseline=None):
        return blast.cooling_verdict(rows, baseline)

    def test_loaded_request_with_a_matched_run_is_proven(self):
        self.assertEqual(self.verdict(request(30.0), self.withheld())[0], "proven")

    def test_january_request_stays_inconclusive(self):
        verdict, reason = self.verdict(request(15.0, compressor=0.0, cooling=0.0, runtime=0.0))
        self.assertEqual(verdict, "inconclusive")
        self.assertIn("no load", reason)

    def test_weak_baselines_are_inconclusive(self):
        cases = {"no baseline": None, "compressor ran anyway": request(30.0), "other intervals": self.withheld()[:4],
                 "different start": request(30.0, 0.0, 0.0, 0.0, before=29.0)}
        for name, baseline in cases.items():
            with self.subTest(name):
                self.assertEqual(self.verdict(request(30.0), baseline)[0], "inconclusive")

    def test_loaded_request_without_compressor_or_cooling_fails(self):
        for rows in (request(30.0, compressor=0.0, runtime=0.0), request(30.0, cooling=100.0)):
            self.assertEqual(self.verdict(rows, self.withheld())[0], "failed")

    def test_heating_verdict_names_the_heat_source(self):
        row = {"requested_heating": 1, "heat_W": 3450.0, "heat_compressor_W": 0.0, "backup_heat_W": 3500.0, "outdoor_C": -11.9}
        self.assertIn("0 W compressor and 3500 W backup", blast.heating_verdict([row])[1])
        self.assertEqual(blast.heating_verdict([dict(row, heat_W=0.0)])[0], "inconclusive")


if __name__ == "__main__":
    unittest.main()
