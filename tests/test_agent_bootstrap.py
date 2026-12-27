"""Agent bootstrap, IDF workspace validate / apply / revert / compare."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP

sys.path.insert(0, str(EPLUS_APP))

from adapter_contract import FirstOrderLagAdapter  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from twin_server import model, model_workspace  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.cli import main as cli_main  # noqa: E402
from twin_server.store import SqliteRepository  # noqa: E402


class AgentBootstrapTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        idf = Path(self._tmp.name) / "house.idf"
        data = Path(self._tmp.name) / "data" / "model_workspace"
        shutil.copy2(model.IDF, idf)
        self._orig_idf = model.IDF
        self._orig_lab = model.LAB
        model.IDF = idf
        model.LAB = Path(self._tmp.name)
        model_workspace.WORKSPACE = model.LAB / "data" / "model_workspace"
        model_workspace.HISTORY = model_workspace.WORKSPACE / "history"
        model_workspace.MANIFEST = model_workspace.WORKSPACE / "manifest.json"
        model_workspace.BASELINE = model_workspace.WORKSPACE / "baseline.idf"
        model.calibration.cache_clear()
        model_workspace.ensure_baseline()

    def tearDown(self):
        model.IDF = self._orig_idf
        model.LAB = self._orig_lab
        model.calibration.cache_clear()

    def client(self):
        c = TestClient(create_app(FirstOrderLagAdapter(), SqliteRepository()))
        c.__enter__()
        self.addCleanup(c.__exit__, None, None, None)
        return c

    def test_agent_endpoint_and_cli_bootstrap(self):
        c = self.client()
        doc = c.get("/api/agent").json()
        self.assertEqual(doc["schema"], "energyplus-twin-agent/v1")
        self.assertIn("bootstrap", doc)
        policy = doc["calibration"]
        self.assertEqual(policy["mode"], "offline_proposal_only")
        self.assertTrue(all(p["locked"] and p["evidence"] for p in policy["parameters"]))
        self.assertEqual({p["id"] for p in policy["parameters"] if p["house_example"]},
                         {"ach", "lights_w_m2", "plugs_w_m2"})
        self.assertIn("validate-idf", doc["cli"]["commands"])
        out = cli_main(["bootstrap"])
        self.assertEqual(out, 0)

    def test_validate_reject_empty_idf(self):
        c = self.client()
        bad = c.post("/api/model/validate", json={"idf": " "})
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(bad.json()["error"], "invalid")

    def test_apply_compare_and_revert(self):
        c = self.client()
        base = model_workspace.current_idf()
        edited = base.replace("Timestep,4;", "Timestep,6;", 1)
        self.assertNotEqual(base, edited)
        applied = c.post("/api/model/apply", json={"idf": edited, "note": "test"}, params={"reset_runs": False})
        self.assertEqual(applied.status_code, 200)
        self.assertTrue(applied.json()["applied"])
        vid = applied.json()["version_id"]
        cmp = c.get("/api/model/compare", params={"a": "active", "b": "baseline"}).json()
        self.assertFalse(cmp["identical"])
        rev = c.post("/api/model/revert", json={"version_id": "baseline"}, params={"reset_runs": False})
        self.assertEqual(rev.status_code, 200)
        self.assertEqual(model_workspace.current_idf(), base)
        hist = c.get("/api/model/history").json()
        self.assertTrue(any(v["id"] == vid for v in hist["versions"]))

    def test_cli_validate_local(self):
        path = model.IDF
        self.assertEqual(cli_main(["validate-idf", str(path)]), 0)

    def test_cli_accepts_url_after_subcommand(self):
        from unittest import mock

        with mock.patch("twin_server.cli._http", return_value={"ok": True}) as http:
            self.assertEqual(cli_main(["bootstrap", "--url", "http://127.0.0.1:5010"]), 0)
            http.assert_any_call("http://127.0.0.1:5010", "GET", "/health")
        with mock.patch("twin_server.cli._http", return_value={"ok": True}):
            self.assertEqual(cli_main(["history", "--url", "http://127.0.0.1:5010"]), 0)
        with mock.patch("twin_server.cli._http", return_value={"ok": True}):
            self.assertEqual(
                cli_main(["compare", "active", "baseline", "--url", "http://127.0.0.1:5010"]),
                0,
            )

    def test_documented_cli_examples_parse(self):
        import re
        import shlex

        from twin_server import cli as cli_mod

        text = (EPLUS_APP / "AGENTS.md").read_text(encoding="utf-8")
        lines = [
            ln.strip()
            for ln in text.splitlines()
            if re.match(r"python -m twin_server\.cli ", ln.strip())
        ]
        self.assertGreaterEqual(len(lines), 5, "expected AGENTS.md CLI examples")
        parser = cli_mod.build_parser()
        for line in lines:
            argv = shlex.split(line.replace("python -m twin_server.cli ", ""))
            argv = [a if a != "<version_id>" else "baseline" for a in argv]
            argv = [str(model.IDF) if a == "model/house.idf" else a for a in argv]
            args = parser.parse_args(argv)
            self.assertTrue(callable(args.func), argv)


if __name__ == "__main__":
    unittest.main()
