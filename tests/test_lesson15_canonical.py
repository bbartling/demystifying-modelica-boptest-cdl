"""Lesson 15 canonical IDF writer and validation limits (no EnergyPlus / OMC required)."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LESSON = ROOT / "demystifying-modelica-boptest-cdl" / "labs" / "tutorial15"
sys.path.insert(0, str(LESSON))


class Lesson15CanonicalTests(unittest.TestCase):
    def test_canonical_idf_has_single_zone_and_hourly_outputs(self) -> None:
        from canonical_house_idf import write_annual_idf, write_freefloat_idf, ZONE  # noqa: WPS433

        out = LESSON / "build" / "test_house.idf"
        out.parent.mkdir(parents=True, exist_ok=True)
        write_annual_idf(ach=0.4, lights_w_m2=8.0, path=out)
        text = out.read_text(encoding="utf-8")
        self.assertIn(f"Zone, {ZONE},", text)
        self.assertIn("FenestrationSurface:Detailed", text)
        self.assertIn("SouthWindow", text)
        self.assertIn("NorthDoor", text)
        self.assertIn("Electricity:Facility,Hourly", text)
        self.assertIn("Zone Mean Air Temperature,Hourly", text)
        self.assertNotIn("Attic", text)

        ff = LESSON / "build" / "test_freefloat.idf"
        write_freefloat_idf(days=3, path=ff)
        fft = ff.read_text(encoding="utf-8")
        self.assertNotIn("ZoneHVAC:PackagedTerminalHeatPump", fft)
        self.assertNotIn("Lights,", fft)
        house = json.loads((LESSON.parent / "house.json").read_text(encoding="utf-8"))
        self.assertEqual(float(house.get("freefloat_initial_zone_c", 20.0)), 20.0)

    def test_ep_csv_time_parses_hour_ending_24(self) -> None:
        import pandas as pd

        from ep_csv_time import hour_ending_elapsed_seconds, parse_eplus_datetime  # noqa: WPS433

        stamps = pd.Series(["01/01 01:00:00", "12/31 24:00:00"])
        parsed = parse_eplus_datetime(stamps, year=2020)
        self.assertFalse(parsed.isna().any())
        self.assertEqual(parsed.iloc[1].month, 1)
        self.assertEqual(parsed.iloc[1].day, 1)
        self.assertEqual(parsed.iloc[1].hour, 0)
        elapsed = hour_ending_elapsed_seconds(stamps, year=2020)
        self.assertAlmostEqual(float(elapsed.iloc[0]), 3600.0)

    def test_validation_thresholds_documented(self) -> None:
        import validation  # noqa: WPS433

        self.assertLessEqual(validation.FREEFLOAT_RMSE_LIMIT_C, 6.0)
        self.assertLessEqual(validation.CDL_RMSE_LIMIT_C, 8.0)


if __name__ == "__main__":
    unittest.main()