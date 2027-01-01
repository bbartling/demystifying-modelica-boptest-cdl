"""A fresh year: what it says about itself, and that it is a simulation and not the stored score. Needs EnergyPlus 26.1 for the last class."""
from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))

from fastapi.testclient import TestClient  # noqa: E402
from twin_server import annual, experiments, idf, model, study  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402

HOUSE = model.calibrated_idf()
TWO_ZONE = (APP / "examples" / "two_zone" / "two_zone.idf").read_text(encoding="utf-8")
ADAPTER = EnergyPlusAdapter()
READY = ADAPTER.health().ok


class PlanTests(unittest.TestCase):
    def test_the_native_year_keeps_the_steps_of_the_model_and_needs_nothing_else(self):
        (one,) = annual.plan(HOUSE, ["native"], None)
        self.assertEqual((one["controller"], one["steps_per_hour"], one["control"]), ("native", 4, None))

    def test_the_cdl_thermostat_takes_the_setpoint_schedules_of_every_zone(self):
        native, cdl = annual.plan(TWO_ZONE, ["native", "cdl_thermostat"], None)
        self.assertEqual(cdl["steps_per_hour"], 60)
        self.assertEqual([z["zone"] for z in cdl["control"]["zones"]], ["Zone A", "Zone B"])
        self.assertEqual({(z["heating_schedule"], z["cooling_schedule"]) for z in cdl["control"]["zones"]}, {("HVACTemplate-Always 21", "HVACTemplate-Always 24")})
        self.assertIsNone(cdl["control"]["enable"])  # only the house has that switch
        self.assertIsNone(native["control"])

    def test_the_cdl_thermostat_can_not_decide_every_quarter_of_an_hour(self):
        with self.assertRaisesRegex(ValueError, "once a minute"):
            annual.plan(HOUSE, ["cdl_thermostat"], 4)

    def test_a_thermostat_that_it_can_not_replace_is_refused_by_name(self):
        single = HOUSE.replace("ThermostatSetpoint:DualSetpoint, DualSetpoints;", "ThermostatSetpoint:SingleHeating, DualSetpoints;")
        self.assertNotEqual(single, HOUSE)
        with self.assertRaisesRegex(ValueError, "ZoneThermostat has ThermostatSetpoint:SingleHeating. Use the native controller"):
            annual.plan(single, ["cdl_thermostat"], None)
        self.assertEqual(len(annual.plan(single, ["native"], None)), 1)
        self.assertIsNone(annual._schedules(idf.Model(single))["setpoints"])


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed here")
class YearTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.context = TestClient(create_app(adapter=ADAPTER))
        cls.api = cls.context.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.context.__exit__(None, None, None)

    def year(self, **body):
        made = self.api.post("/api/annual", json=body)
        self.assertEqual(made.status_code, 202, made.text)
        end = time.time() + 600
        while time.time() < end:
            doc = self.api.get(f"/api/experiments/{made.json()['id']}").json()
            if doc["state"] not in ("queued", "running"):
                self.assertEqual(doc["state"], "done", doc["error"])
                return doc
            time.sleep(0.5)
        self.fail("the year did not end")

    def test_both_controllers_with_everything_that_decides_the_result(self):
        before = self.api.get("/api/model/identity").json()
        with mock.patch.object(study, "_memory", {"anything": {}}):  # an earlier answer is never used
            doc = self.year(controllers=["native", "cdl_thermostat"])
        native, cdl = doc["result"]["runs"]
        stored = model.calibration()
        self.assertTrue(native["reference"]["repeats_stored_score"])
        for month, was in zip(native["monthly_kwh"]["electricity"], stored["months"]):
            self.assertAlmostEqual(month, was["model_kwh"], delta=0.02)
        self.assertAlmostEqual(native["reference"]["score"]["cvrmse_pct"], stored["monthly"]["cvrmse_pct"], delta=0.01)
        self.assertIsNone(native["decisions"])
        self.assertEqual((cdl["decisions"], cdl["steps_per_hour"]), (365 * 24 * 60, 60))
        self.assertIsNone(cdl["reference"]["repeats_stored_score"])  # another controller can not repeat it
        self.assertNotEqual(cdl["annual_kwh"], native["annual_kwh"])
        # The same schedules, so the loads agree within a few percent and the zone stays within the band of the thermostat.
        for load in ("heating_load", "cooling_load"):
            self.assertLess(abs(cdl["annual_kwh"][load] / native["annual_kwh"][load] - 1), 0.05)
        self.assertLess(doc["result"]["difference"]["zone_temperature_k"]["ZONE ONE"]["rmse"], 0.5)
        r = doc["result"]
        self.assertEqual(r["model"]["sha256"], model.sha256(HOUSE))
        self.assertEqual(r["weather"]["station"], "Chicago O'Hare, IL")
        self.assertEqual(r["schedules"]["setpoints"], [{"zone": "ZONE ONE", "heating_schedule": "HeatSetpoint", "cooling_schedule": "CoolSetpoint"}])
        self.assertEqual(r["physics"]["conduction"], "ConductionTransferFunction")
        self.assertEqual(r["engine"]["version"], ADAPTER.build()["version"])
        self.assertEqual(self.api.get("/api/model/identity").json(), before)
        self.assertEqual(json.dumps(model.calibration()), json.dumps(stored))

    def test_another_model_gets_a_year_and_no_score(self):
        staged = self.api.post("/api/model/candidates", json={"idf": HOUSE.replace("Schedule:Constant, HeatSetpoint, Temperature, 21;", "Schedule:Constant, HeatSetpoint, Temperature, 19;"), "note": "a colder house"})
        self.assertEqual(staged.status_code, 201, staged.text)
        doc = self.year(version=f"candidate:{staged.json()['id']}")
        (one,) = doc["result"]["runs"]
        self.assertIsNone(one["reference"])
        self.assertLess(one["annual_kwh"]["heating_load"], 3600)

    def test_an_hourly_year_is_near_the_fine_one_and_outlives_a_restart(self):
        doc = self.year(steps_per_hour=1)
        (one,) = doc["result"]["runs"]
        self.assertEqual((one["steps_per_hour"], doc["done"], doc["total"]), (1, 365, 365))
        stored = sum(m["model_kwh"] for m in model.calibration()["months"])
        self.assertLess(abs(one["annual_kwh"]["electricity"] / stored - 1), 0.01)
        self.assertIsNone(one["reference"]["repeats_stored_score"])  # with other steps it is another calculation
        with tempfile.TemporaryDirectory() as tmp:
            first = experiments.Lab(None, Path(tmp) / "years")
            for n in range(experiments.KEEP_YEARS + 2):
                first._keep({**doc, "id": f"made-{n}"})
            (Path(tmp) / "years" / "year-broken.json").write_text("{", encoding="utf-8")
            again = experiments.Lab(None, Path(tmp) / "years")
            self.assertEqual(again.get(f"made-{experiments.KEEP_YEARS + 1}")["result"]["runs"][0]["annual_kwh"], one["annual_kwh"])
            self.assertEqual(len(again.list()), experiments.KEEP_YEARS)

    def test_bad_requests_start_nothing(self):
        for body in ({"controllers": ["pid"]}, {"controllers": []}, {"steps_per_hour": 7}, {"controllers": ["cdl_thermostat"], "steps_per_hour": 4}):
            with self.subTest(body):
                self.assertEqual(self.api.post("/api/annual", json=body).status_code, 422)


if __name__ == "__main__":
    unittest.main()
