"""Global heat-transfer settings and source attribution."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
sys.path.insert(0, str(ROOT / "energyplus-twin"))

from fastapi.testclient import TestClient
from twin_server import heat_transfer, model
from twin_server.api import create_app


class HeatTransferTests(unittest.TestCase):
    def test_defaults_and_explicit_values(self):
        idf = """! HeatBalanceAlgorithm,ConductionFiniteDifference;
        bUiLdInG,Test,0,Suburbs,,0.3,FullInteriorAndExterior,30,;
        Timestep, 4;
        SurfaceConvectionAlgorithm:Inside, CeilingDiffuser;
        ZoneAirHeatBalanceAlgorithm, EulerMethod;
        """
        data = heat_transfer.describe(idf, "26.1")
        settings = {s["label"]: s for s in data["settings"]}
        self.assertEqual(data["sha256"], model.sha256(idf))
        self.assertEqual(data["live_step_seconds"], 60)
        self.assertEqual(settings["Surface heat balance"]["value"], "ConductionTransferFunction")
        self.assertEqual(settings["Surface heat balance"]["source"], "EnergyPlus 26.1 default")
        self.assertEqual(settings["Inside convection"]["value"], "CeilingDiffuser")
        self.assertEqual(settings["Inside convection"]["source"], "IDF")
        self.assertEqual(settings["Zone air heat balance"]["value"], "EulerMethod")
        self.assertEqual(settings["Solar distribution"]["value"], "FullInteriorAndExterior")
        self.assertEqual(settings["Maximum warmup"]["value"], "30")
        self.assertEqual(settings["Minimum warmup"]["value"], "1")
        self.assertEqual(settings["Load convergence tolerance"]["value"], "0.04")
        self.assertEqual(settings["Zone timesteps per hour"]["value"], "4")

    def test_endpoint(self):
        idf = "Building,Test,0,Suburbs,0.04,0.4,FullExterior,25,6; Timestep,4;"
        with patch("twin_server.api.model_workspace.current_idf", return_value=idf):
            with TestClient(create_app()) as client:
                response = client.get("/api/model/heat-transfer")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["engine_version"], "26.1")
                self.assertEqual(response.json()["sha256"], model.sha256(idf))
                self.assertEqual(client.get("/api/agent").json()["api"]["heat_transfer"],
                                 "/api/model/heat-transfer")


if __name__ == "__main__":
    unittest.main()
