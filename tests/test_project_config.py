"""Project config, bundled sources, and Guideline 14 hold-out months."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP as EPLUS_APP

sys.path.insert(0, str(EPLUS_APP))

from adapter_contract import FirstOrderLagAdapter  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from twin_server import model, model_workspace  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server import calibration_metrics, project_config, sources  # noqa: E402
from twin_server.project_config import BuildingSite, WeatherRef  # noqa: E402
from twin_server.store import SqliteRepository  # noqa: E402


class ProjectConfigTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        idf = Path(self._tmp.name) / "house.idf"
        shutil.copy2(model.IDF, idf)
        self._orig_idf = model.IDF
        self._orig_lab = model.LAB
        self._orig_cfg = project_config.CONFIG_PATH
        model.IDF = idf
        model.LAB = Path(self._tmp.name)
        project_config.CONFIG_PATH = model.LAB / "data" / "project_config.json"
        project_config.SOURCES_DIR = model.LAB / "data" / "sources"
        sources.SOURCES_DIR = project_config.SOURCES_DIR
        (model.LAB / "data" / "sources").mkdir(parents=True)
        shutil.copy2(EPLUS_APP / "data" / "sources" / "HeatingThermostat.mo", project_config.SOURCES_DIR)
        shutil.copy2(EPLUS_APP / "data" / "sources" / "HeatingThermostat.cdl.json", project_config.SOURCES_DIR)
        env = mock.patch.dict(os.environ, TWIN_MODEL_DB=str(model.LAB / "models.db"))
        env.start()
        self.addCleanup(env.stop)
        shutil.copytree(EPLUS_APP / "data", model.LAB / "data", dirs_exist_ok=True, ignore=shutil.ignore_patterns("model_workspace"))
        project_config.load_file_config_clear()
        model.calibration.cache_clear()
        model_workspace.ensure_baseline()

    def tearDown(self):
        model.IDF = self._orig_idf
        model.LAB = self._orig_lab
        project_config.CONFIG_PATH = self._orig_cfg
        project_config.load_file_config_clear()
        model.calibration.cache_clear()

    def client(self):
        c = TestClient(create_app(FirstOrderLagAdapter(), SqliteRepository()))
        c.__enter__()
        self.addCleanup(c.__exit__, None, None, None)
        return c

    def test_config_api_and_schema(self):
        c = self.client()
        bundle = c.get("/api/config").json()
        self.assertEqual(bundle["schema"], "energyplus-twin-config/v1")
        self.assertEqual(bundle["config"]["simulation_mode"], "energyplus_only")
        self.assertIsNone(bundle["site_weather_mismatch"])
        schema = c.get("/api/config/schema").json()
        self.assertEqual(schema["title"], "TwinProjectConfig")

    def test_publication_without_site_uses_its_own_weather_for_config_and_health(self):
        c = self.client()
        store = model_workspace.ensure_baseline()
        made = "Version,26.1; ! Site:Location, Ignored, 0,0,0,0;\nBuilding, Example, 0;"
        weather = b"LOCATION,Example City,XY,USA,Made,000000,42.5,-83,-5,117\r\n"
        candidate = store.stage(made, "weather-only site", weather=weather)
        store.publish_candidate(candidate["id"])
        bundle = c.get("/api/config").json()
        self.assertEqual(bundle["model_revision"], candidate["sha256"])
        self.assertEqual(bundle["building"]["idf_building_name"], "Example")
        self.assertEqual(bundle["location"]["site_source"], "epw")
        self.assertEqual(bundle["location"]["latitude"], 42.5)
        self.assertEqual(bundle["location"]["site_label"], "Example City, XY")
        self.assertEqual(c.get("/health").json()["weather"]["location"], "Example City, XY")

    def test_site_with_field_comments_is_still_explicit(self):
        site = project_config._parse_idf_site("Building, Office; Site:Location, Here, ! name\n 35, -90, -6, 123;")
        self.assertEqual((site.idf_site_name, site.latitude), ("Here", 35))

    def test_sources_and_holdout(self):
        hold = calibration_metrics.holdout_months()
        self.assertTrue(hold["scored"])
        self.assertTrue(hold["pass"])
        c = self.client()
        gl = c.get("/api/calibration/guideline14").json()
        self.assertIn("holdout", gl)
        self.assertFalse(gl["holdout"]["independent"])
        self.assertIn("used in fitting", gl["holdout"]["label"])
        listed = c.get("/api/sources").json()
        self.assertTrue(any(s["id"] == "cdl" for s in listed["sources"]))
        mo = c.get("/api/sources/modelica")
        self.assertEqual(mo.status_code, 200)
        self.assertIn("Stage06_Plant", mo.text)
        self.assertIn("MixedAir", mo.text)
        svg = c.get("/api/sources/cdl_diagram")
        self.assertIn("<svg", svg.text)
        self.assertGreaterEqual(svg.text.count("diagram-wire"), 8)
        bundle = c.get("/api/config", params={"active_controller": "energyplus_builtin"}).json()
        self.assertTrue(any(r["role"] == "active_controller" for r in bundle["algorithms"]))
        thermostat = next(r for r in bundle["algorithms"] if r["role"] == "zone_thermostat")
        self.assertEqual(thermostat["runs_on"], "energyplus")
        self.assertIn("display_name", bundle["config"]["building"])

    def test_modelica_only_thermostat_on_edge(self):
        project_config.CONFIG_PATH.write_text(
            json.dumps({"simulation_mode": "modelica_only", "handoff": {"mode": "monitor_readonly", "writes_equipment": False}}),
            encoding="utf-8",
        )
        c = self.client()
        bundle = c.get("/api/config", params={"active_controller": "energyplus_builtin"}).json()
        th = next(r for r in bundle["algorithms"] if r["role"] == "zone_thermostat")
        self.assertEqual(th["runs_on"], "iot_edge")
        self.assertEqual(th["runtime_status"], "not_implemented")
        self.assertIn("uHeat", th["implementation"])
        self.assertIn("uCool", th["implementation"])
        self.assertIn("not runnable", th["implementation"].lower())
        session = next(r for r in bundle["algorithms"] if r["role"] == "active_controller")
        self.assertIn("EnergyPlus", session["label"])
        self.assertIn("Modelica-only", session["implementation"])
        self.assertIn("site_display", bundle["building"])

    def test_mixed_mode_thermostat_on_edge(self):
        project_config.CONFIG_PATH.write_text(
            json.dumps({"simulation_mode": "mixed", "handoff": {"mode": "monitor_readonly", "writes_equipment": False}}),
            encoding="utf-8",
        )
        c = self.client()
        bundle = c.get("/api/config", params={"active_controller": "energyplus_builtin"}).json()
        th = next(r for r in bundle["algorithms"] if r["role"] == "zone_thermostat")
        self.assertEqual(th["runs_on"], "iot_edge")
        self.assertEqual(th["runtime_status"], "not_implemented")

    def test_denver_idf_with_chicago_epw_pairs_site_coords_and_lists_weather_station(self):
        site = BuildingSite(
            idf_site_name="Denver Intl Ap CO USA TMY3 WMO#=725650",
            idf_building_name="SmallOfficeBox",
            latitude=39.77,
            longitude=-104.87,
            time_zone_hours=-7.0,
        )
        weather = WeatherRef(
            epw_file="USA_IL_Chicago-OHare.epw",
            station_label="Chicago O'Hare, IL",
            latitude=41.98,
            longitude=-87.92,
            time_zone_hours=-6.0,
        )
        loc = project_config._location_presentation(site, weather)
        self.assertEqual(loc["site_source"], "idf")
        self.assertFalse(loc["idf_site_placeholder"])
        self.assertIn("Denver", loc["site_label"])
        self.assertAlmostEqual(loc["latitude"], 39.77)
        self.assertAlmostEqual(loc["longitude"], -104.87)
        self.assertIn("Chicago", loc["weather_station"]["label"])
        self.assertAlmostEqual(loc["weather_station"]["latitude"], 41.98)

        idf = model.IDF.read_text(encoding="utf-8")
        idf = idf.replace(
            "Site:Location,\n  WeatherFileLocation,\n  41.98, -87.92, -6.0, 201.0;",
            "Site:Location,\n  Denver Intl Ap CO USA TMY3 WMO#=725650,\n  39.77, -104.87, -7.0, 1610.0;",
        )
        model_workspace.apply_idf(idf)  # the bundled file is the scored original; edits are published
        model.calibration.cache_clear()
        bundle = project_config.public_bundle()
        loc = bundle["location"]
        self.assertEqual(loc["site_source"], "idf")
        self.assertIn("Denver", loc["site_label"])
        self.assertAlmostEqual(loc["latitude"], 39.77)
        self.assertIsNotNone(loc["weather_station"])
        self.assertIn("Chicago", loc["weather_station"]["label"])

    def test_mixed_mode_reports_fmu_issue(self):
        project_config.CONFIG_PATH.write_text(
            json.dumps({"simulation_mode": "mixed", "handoff": {"mode": "monitor_readonly", "writes_equipment": False}}),
            encoding="utf-8",
        )
        project_config.load_file_config_clear()
        issues = project_config.validate_runtime(project_config.resolved_config())
        self.assertTrue(any(i["code"] == "fmu_required" for i in issues))


if __name__ == "__main__":
    unittest.main()
