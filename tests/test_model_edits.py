"""Model edit history and API safety using an isolated working copy."""
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
sys.path.insert(0, str(ROOT / "energyplus-twin"))

from fastapi.testclient import TestClient
from twin_server import model
from twin_server.api import create_app


class ModelEditsTests(unittest.TestCase):
    def setUp(self):
        original = model.calibrated_idf()
        self.original = original
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        working = root / "house.idf"
        working.write_text(original, encoding="utf-8", newline="\n")
        self.stack.enter_context(patch.object(model, "IDF", working))
        self.stack.enter_context(patch.dict(os.environ, TWIN_MODEL_DB=str(root / "models.db")))
        self.client = self.stack.enter_context(TestClient(create_app()))

    def test_weather_of_the_active_model(self):
        with patch("twin_server.snapshot.Snapshot.weather_bytes", return_value=b"LOCATION,Montr\xe9al\n"):
            answer = self.client.get("/api/model/weather")
        self.assertEqual((answer.status_code, answer.text), (200, "LOCATION,Montr\u00e9al\n"))

    def test_apply_download_compare_revert(self):
        original = self.original
        edited = original + "\n! comment-only edit\n"
        model_id = self.client.get("/api/models").json()[0]["model_id"]
        response = self.client.post("/api/model/apply", json={"idf": edited})
        self.assertEqual(response.status_code, 200, response.text)
        version = response.json()["version_id"]
        self.assertEqual(self.client.get("/api/model/idf").text, edited)
        self.assertEqual(model.IDF.read_text(encoding="utf-8"), original, "an edit must not write the scored file")
        self.assertEqual(self.client.get(f"/api/models/{model_id}/artifact").text, original)
        comparison = self.client.get("/api/model/compare", params={"a": "active", "b": "calibrated"}).json()
        self.assertFalse(comparison["identical"])
        self.assertEqual(comparison["b"]["sha256"], model.sha256(original))
        response = self.client.post("/api/model/revert", json={"version_id": "baseline"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get("/api/model/idf").text, original)
        response = self.client.post("/api/model/revert", json={"version_id": version})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get("/api/model/idf").text, edited)

    def test_invalid_requests_do_not_stop_runs(self):
        with patch("twin_server.runner.Runner.stop") as stop:
            repo = self.client.app.state.repo
            with patch.object(repo, "runs", return_value=[{"run_id": "running"}]) as runs:
                self.assertEqual(self.client.post("/api/model/apply", json={"idf": "invalid"}).status_code, 422)
                self.assertEqual(self.client.post("/api/model/revert", json={"version_id": "missing"}).status_code, 404)
                self.assertEqual(self.client.post("/api/model/revert", json={"version_id": "../baseline"}).status_code, 404)
                runs.assert_not_called()
                stop.assert_not_called()


if __name__ == "__main__":
    unittest.main()
