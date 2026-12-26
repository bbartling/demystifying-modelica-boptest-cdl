"""Project config, bundled sources, and Guideline 14 hold-out months."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from repo_paths import APP as EPLUS_APP

sys.path.insert(0, str(EPLUS_APP))

from adapter_contract import FirstOrderLagAdapter  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from twin_server import model, model_workspace  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server import calibration_metrics, project_config, sources  # noqa: E402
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
        model_workspace.WORKSPACE = model.LAB / "data" / "model_workspace"
        model_workspace.HISTORY = model_workspace.WORKSPACE / "history"
        model_workspace.MANIFEST = model_workspace.WORKSPACE / "manifest.json"
        model_workspace.BASELINE = model_workspace.WORKSPACE / "baseline.idf"
        shutil.copytree(EPLUS_APP / "data", model.LAB / "data", dirs_exist_ok=True)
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

    def test_sources_and_holdout(self):
        hold = calibration_metrics.holdout_months()
        self.assertTrue(hold["scored"])
        self.assertTrue(hold["pass"])
        c = self.client()
        gl = c.get("/api/calibration/guideline14").json()
        self.assertIn("holdout", gl)
        listed = c.get("/api/sources").json()
        self.assertTrue(any(s["id"] == "cdl" for s in listed["sources"]))
        mo = c.get("/api/sources/modelica")
        self.assertEqual(mo.status_code, 200)
        self.assertIn("Stage06_Plant", mo.text)
        self.assertIn("FourElements", mo.text)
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