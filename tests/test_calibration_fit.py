"""Offline calibration tests use a synthetic simulator and synthetic bills."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "energyplus-twin/examples/calibration"))
from calibration_fit import Bill, fit, metrics, read_bills, validate_bills
from house_monthly import monthly_keys, read_monthly, set_field


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.bills = [Bill("2024-01-01", "2024-02-01", "electricity", 200, "train"),
                      Bill("2024-02-01", "2024-03-01", "electricity", 200, "train"),
                      Bill("2024-03-01", "2024-04-01", "electricity", 200, "validation")]

    def test_fit_uses_training_only(self):
        bills = self.bills[:-1] + [Bill("2024-03-01", "2024-04-01", "electricity", 9000, "validation")]
        result = fit(bills, lambda p: {b.key: p["load"] for b in bills}, {"load": (100, 0, 400)})
        self.assertTrue(result["success"])
        self.assertAlmostEqual(result["parameters"]["load"], 200, places=2)
        self.assertEqual(result["metrics"]["electricity"]["validation"]["p"], 0)
        self.assertTrue(result["metrics"]["electricity"]["train"]["sparse"])

    def test_equal_fuel_weight_and_prior(self):
        bills = self.bills + [Bill(b.start, b.end, "gas", b.kwh * 100, b.split) for b in self.bills]
        def simulate(p):
            return {b.key: (p["x"] if b.fuel == "electricity" else 100 * (400 - p["x"])) for b in bills}
        result = fit(bills, simulate, {"x": (100, 0, 400)}, prior_weight=0)
        self.assertAlmostEqual(result["parameters"]["x"], 200, places=2)
        prior = fit(bills, simulate, {"x": (100, 0, 400)}, prior_weight=100)
        self.assertLess(prior["parameters"]["x"], result["parameters"]["x"])

    def test_overlap_and_leakage_rejected(self):
        with self.assertRaisesRegex(ValueError, "overlapping"):
            validate_bills(self.bills + [self.bills[0]])
        with self.assertRaisesRegex(ValueError, "leakage"):
            validate_bills([Bill("2024-01-01", "2024-02-01", "electricity", 1, "validation"),
                            Bill("2024-02-01", "2024-03-01", "electricity", 1, "train")])

    def test_csv_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "bills.csv"
            path.write_text("start,end,fuel,kwh,split\n2024-01-01,2024-02-01,electricity,10,train\n"
                            "2024-02-01,2024-03-01,electricity,nan,validation\n")
            with self.assertRaises(ValueError):
                read_bills(path)

    def test_missing_simulation_and_bounds(self):
        with self.assertRaisesRegex(ValueError, "simulator"):
            fit(self.bills, lambda p: {}, {"x": (1, 0, 2)})
        with self.assertRaisesRegex(ValueError, "bounds"):
            fit(self.bills, lambda p: {}, {"x": (3, 0, 2)})
        self.assertIsNone(metrics([1], [2], 1)["nmbe_pct"])

    def test_zero_bills_and_normalization(self):
        bills = [Bill("2024-01-01", "2024-02-01", "gas", 10, "train"),
                 Bill("2024-02-01", "2024-03-01", "gas", 0, "train"),
                 Bill("2024-03-01", "2024-04-01", "gas", 0, "validation")]
        result = fit(bills, lambda p: {b.key: 0 for b in bills}, {"x": (1, 0, 2)})
        self.assertIsNone(result["metrics"]["gas"]["validation"]["nmbe_pct"])
        self.assertIsNone(result["metrics"]["gas"]["validation"]["cvrmse_pct"])
        with self.assertRaisesRegex(ValueError, "positive mean"):
            fit([Bill(b.start, b.end, b.fuel, 0, b.split) for b in bills], lambda p: {}, {"x": (1, 0, 2)})
        with self.assertRaises(ValueError):
            validate_bills([Bill(b.start, b.end, b.fuel, -1, b.split) for b in bills])

    def test_house_months_and_field_updates(self):
        self.assertEqual(len(monthly_keys(self.bills)), 3)
        with self.assertRaisesRegex(ValueError, "calendar-month"):
            monthly_keys([Bill("2024-01-02", "2024-02-01", "electricity", 1, "train")])
        text = "ElectricEquipment, OfficeEquipment, ZONE ONE, AlwaysOn, Watts/Area, , 6, , 0, 0, 0;"
        self.assertIn(" , 9,", set_field(text, "ElectricEquipment", "OfficeEquipment", 6, 9))

    def test_monthly_facility_meter_ignores_hourly_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "eplusmtr.csv"
            rows = ["Date/Time,Electricity:Facility [J](Monthly),Heating:Electricity [J](Hourly)"]
            for month in range(1, 13):
                rows.extend([f" {month:02}/01  01:00:00,,999", f" {month:02}/28  24:00:00,3600000,999"])
            path.write_text("\n".join(rows), encoding="utf-8")
            self.assertEqual(read_monthly(path), {m: 1 for m in range(1, 13)})


if __name__ == "__main__":
    unittest.main()
