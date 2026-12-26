"""Lesson 0 Guideline 36–style control step (no EnergyPlus)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

T00 = LABS / "tutorial00"
sys.path.insert(0, str(T00))

from make_idf import write_idf  # noqa: E402
from run_energyplus import (  # noqa: E402
    COMFORT_HIGH_C,
    COMFORT_LOW_C,
    comfort_hours_from_csv,
    site_energy_kwh_eq,
    monthly_from_hourly,
)
import calibrate_g36  # noqa: E402


class WriteIdfControlKnobsTests(unittest.TestCase):
    def test_setpoints_and_heat_pump_land_in_the_idf(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "box.idf"
            write_idf(
                path,
                ach=0.4,
                lights_w_m2=8.0,
                version="26.1",
                latitude=41.98,
                longitude=-87.92,
                timezone=-6,
                elevation=201,
                heat_setpoint_c=20.5,
                cool_setpoint_c=24.5,
                heat_sat_c=48.0,
                cool_sat_c=14.0,
            )
            text = path.read_text(encoding="utf-8")
        self.assertIn("Schedule:Constant, HeatSetpoint, Temperature, 20.5;", text)
        self.assertIn("Schedule:Constant, CoolSetpoint, Temperature, 24.5;", text)
        self.assertIn("ZoneHVAC:PackagedTerminalHeatPump", text)
        self.assertIn("CDLHeatPumpAvail", text)
        self.assertIn("Zone Mean Air Temperature,Hourly;", text)

    def test_heat_above_cool_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "box.idf"
            with self.assertRaises(ValueError):
                write_idf(
                    path,
                    0.4,
                    8.0,
                    "26.1",
                    0,
                    0,
                    0,
                    0,
                    heat_setpoint_c=24.0,
                    cool_setpoint_c=22.0,
                )


class ComfortAndEnergyHelpersTests(unittest.TestCase):
    def test_twelve_months_with_missing_or_duplicate_hours_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "meters.csv"
            stamps = [f"{day:%m/%d}  {h:02d}:00:00"
                      for day in pd.date_range("2001-01-01", periods=365) for h in range(1, 25)]
            frame = pd.DataFrame({"Date/Time": stamps, "Electricity:Facility": 3.6e6,
                                  "NaturalGas:Facility": 0.0})
            frame.to_csv(path, index=False)
            self.assertEqual(monthly_from_hourly(path)["electricity_kwh"].sum(), 8760)
            frame.loc[1, "Date/Time"] = stamps[0]
            frame.to_csv(path, index=False)
            with self.assertRaisesRegex(RuntimeError, "8760"):
                monthly_from_hourly(path)

    def test_site_energy_is_electricity_only(self):
        self.assertEqual(site_energy_kwh_eq(100.0), 100.0)
        self.assertEqual(site_energy_kwh_eq(100.0, 1.0), 100.0)

    def test_comfort_hours_count_outside_band(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "eplusout.csv"
            # Two hours inside, two outside
            frame = pd.DataFrame(
                {
                    "Date/Time": ["01/01  01:00:00"] * 4,
                    "ZONE ONE:Zone Mean Air Temperature [C](Hourly)": [
                        21.0,
                        22.0,
                        COMFORT_LOW_C - 1.0,
                        COMFORT_HIGH_C + 1.0,
                    ],
                }
            )
            frame.to_csv(csv_path, index=False)
            hours = comfort_hours_from_csv(csv_path)
        self.assertEqual(hours, 2.0)

    def test_missing_temperature_data_is_not_reported_as_zero_discomfort(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "eplusout.csv"
            pd.DataFrame({"Date/Time": ["01/01  01:00:00"]}).to_csv(csv_path, index=False)
            with self.assertRaisesRegex(RuntimeError, "missing Zone Mean Air Temperature"):
                comfort_hours_from_csv(csv_path)


class G36ScoringWithoutEnergyPlusTests(unittest.TestCase):
    def test_infeasible_deadband_does_not_call_energyplus(self):
        row = calibrate_g36.score_controls(0.4, 8.0, 22.0, 22.5, "no_ep")
        self.assertFalse(row["feasible"])
        self.assertEqual(row["objective"], 1e9)

    def test_comfort_is_a_hardish_constraint(self):
        self.assertGreaterEqual(calibrate_g36.COMFORT_PENALTY_KWH, 100.0)
        self.assertLessEqual(calibrate_g36.MAX_COMFORT_HOURS, 48.0)
        source = (T00 / "calibrate_g36.py").read_text(encoding="utf-8")
        self.assertIn("comfort_hours=", source)

    def test_run_all_lists_g36_step(self):
        text = (T00 / "run_all.py").read_text(encoding="utf-8")
        self.assertIn("calibrate_g36.py", text)
        self.assertIn("g36_controls.json", text)
        readme = (T00 / "README.md").read_text(encoding="utf-8")
        self.assertIn("Guideline 14", readme)
        self.assertIn("Guideline 36", readme)
        self.assertIn("calibrate the model", readme.lower() + readme)


if __name__ == "__main__":
    unittest.main()
