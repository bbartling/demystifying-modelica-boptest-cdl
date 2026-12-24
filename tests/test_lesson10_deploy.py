"""Lesson 10 deployer against a small Normal Framework stand-in: retries, stop first, size check, changed files only."""
from __future__ import annotations

import base64
import contextlib
import io
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "labs" / "tutorial10"))

import deploy_nf  # noqa: E402

APP = "/api/v1/apps/boptest-twin"
STATIC = "/api/v1/apps/static/boptest-twin/"


class FakeNF(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.installed, self.files, self.log, self.fail, self.cut = True, {}, [], [], None
        self.kept = {"name": "boptest-twin", "description": "old text", "auth": {"apiKey": {}}}
        self.url = f"http://127.0.0.1:{self.server_address[1]}"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, code, body=b"{}", head=False):
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def handle_any(self):
        nf, method, path = self.server, self.command, self.path.partition("?")[0]
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        nf.log.append((method, path))
        for rule in nf.fail:
            if rule["path"] in path and rule["times"] > 0:
                rule["times"] -= 1
                return self.answer(rule["code"])
        if path == "/api/v1/apps" and method == "GET":
            apps = [{"id": "boptest-twin", "status": "STATUS_INSTALLED"}] if nf.installed else []
            return self.answer(200, json.dumps({"applications": apps}).encode())
        if path == "/api/v1/apps" and method == "POST":
            nf.installed = True
            return self.answer(200)
        if path == APP + "/hooks/boptest-twin" and method == "POST":
            nf.stop = json.loads(raw)
            return self.answer(200, b'{"pid": "5"}')
        if path == APP + "/hooks/boptest-twin/runs":
            return self.answer(200, b'{"runs": [{"pid": "5", "state": "STATE_SUCCESS"}]}')
        if path == APP + "/files/app.json" and method == "GET":
            return self.answer(200, json.dumps({"data": base64.b64encode(json.dumps(nf.kept).encode()).decode()}).encode())
        if path == APP + "/files/app.json" and method == "POST":
            nf.kept = json.loads(base64.b64decode(json.loads(raw)))
            return self.answer(200)
        if path.startswith(APP + "/files/"):
            rel = path[len(APP + "/files/"):]
            if method == "DELETE":
                return self.answer(200 if nf.files.pop(rel, None) is not None else 404)
            nf.files[rel] = base64.b64decode(json.loads(raw))
            return self.answer(200)
        if path.startswith(STATIC):
            body = nf.files.get("static/" + path[len(STATIC):])
            if body is not None and path.endswith(nf.cut or "\0"):
                body = body[:-1]
            return self.answer(404) if body is None else self.answer(200, body, method == "HEAD")
        return self.answer(200)

    do_GET = do_POST = do_PATCH = do_DELETE = do_HEAD = handle_any


class DeployTests(unittest.TestCase):
    def setUp(self):
        self.nf = FakeNF()
        threading.Thread(target=self.nf.serve_forever, daemon=True).start()
        self.addCleanup(self.nf.server_close)
        self.addCleanup(self.nf.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name)
        self.files = {"hooks/boptest_twin.js": b"hook", "static/index.html": b"page", "static/twin_bar.js": b"bar"}

        def package():
            for rel, body in self.files.items():
                (out / rel).parent.mkdir(parents=True, exist_ok=True)
                (out / rel).write_bytes(body)
            (out / "app.json").write_bytes((deploy_nf.APP_DIR / "app.json").read_bytes())
            return [out / rel for rel in self.files] + [out / "app.json"]

        for name, value in (("OUT", out), ("package", package), ("RETRY_S", 0)):
            patch = mock.patch.object(deploy_nf, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def deploy(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return deploy_nf.deploy(self.nf.url)

    def test_stops_the_session_before_it_uploads_and_restarts(self):
        self.nf.files["static/unity_bridge_sw.js"] = b"old"
        out = self.deploy()
        steps = [(m, p) for m, p in self.nf.log if m != "GET" and m != "HEAD"]
        self.assertEqual(steps[0], ("POST", APP + "/hooks/boptest-twin"))
        self.assertEqual(self.nf.stop, {"action": "stop", "takeover": "true"})
        self.assertEqual(steps[-2:], [("POST", APP + "/hooks"), ("PATCH", APP + "/restart")])
        self.assertEqual((out["files_uploaded"], out["session_stop"]), (3, "STATE_SUCCESS"))
        self.assertEqual(out["old_files_removed"], ["static/unity_bridge_sw.js"])

    def test_a_redeploy_uploads_only_what_changed_and_drops_old_files(self):
        self.deploy()
        self.files["static/twin_bar.js"] = b"new bar"
        del self.files["static/index.html"]
        self.nf.log.clear()
        out = self.deploy()
        self.assertEqual((out["files_uploaded"], out["files_unchanged"], out["old_files_removed"]), (1, 1, ["static/index.html"]))
        self.assertEqual(self.nf.files["static/twin_bar.js"], b"new bar")
        self.assertEqual(self.deploy()["files_uploaded"], 0)

    def test_short_errors_are_retried_and_lasting_ones_are_not_hidden(self):
        self.nf.fail = [{"path": "twin_bar.js", "code": 403, "times": 2}, {"path": "/restart", "code": 503, "times": 1}]
        self.assertEqual(self.deploy()["files_uploaded"], 3)
        self.nf.fail = [{"path": "/files/hooks", "code": 403, "times": 99}]
        self.files["hooks/boptest_twin.js"] = b"hook 2"
        with self.assertRaises(deploy_nf.urllib.error.HTTPError):
            self.deploy()
        self.assertEqual(json.loads(self.nf.files[deploy_nf.MANIFEST]), {}, "the file list must not outlive a broken deploy")
        self.nf.fail = []
        self.assertEqual(self.deploy()["files_uploaded"], 3)

    def test_a_short_file_stops_the_deploy(self):
        self.nf.cut = "twin_bar.js"
        with self.assertRaisesRegex(SystemExit, "twin_bar.js with 2 bytes, expected 3"):
            self.deploy()
        self.assertNotIn(("PATCH", APP + "/restart"), self.nf.log)

    def test_a_first_install_and_a_hook_that_cannot_stop_do_not_block(self):
        self.nf.installed = False
        self.assertEqual(self.deploy()["session_stop"], "new app")
        self.nf.fail = [{"path": APP + "/hooks/boptest-twin", "code": 500, "times": 3}]
        self.assertIn("not stopped", self.deploy()["session_stop"])


    def test_the_description_is_brought_up_to_date_once(self):
        self.assertTrue(self.deploy()["description_updated"])
        self.assertIn("EnergyPlus", self.nf.kept["description"])
        self.assertNotRegex(self.nf.kept["description"], "(?i)boptest|unity")
        self.assertEqual(self.nf.kept["auth"], {"apiKey": {}})
        self.assertFalse(self.deploy()["description_updated"])


class PointSettingsTests(unittest.TestCase):
    def test_an_earlier_file_keeps_its_points_and_new_flags_add_to_them(self):
        old = {"twin": "http://x:5010", "zoneTemp": "ai.1", "heatRelay": "bo.1"}
        out = deploy_nf.point_settings(old, {"ductTemp": "av.2"})
        self.assertEqual(out["twin"], "http://x:5010")
        self.assertEqual({b["id"]: b["real_point"] for b in out["bindings"]},
                         {"zone_temp": "ai.1", "heat_call": "bo.1", "supply_air_temp": "av.2"})
        self.assertNotIn("zoneTemp", out)
        self.assertEqual(deploy_nf.point_settings(out, {}), out, "a plain redeploy changes nothing")

    def test_a_bindings_file_fills_in_and_flags_win(self):
        template = json.loads((ROOT / "labs/tutorial14/bindings/house_bindings.json").read_text(encoding="utf-8"))
        self.assertEqual(deploy_nf.point_settings({}, {}, template)["bindings"], [], "the example is not wired")
        template["bindings"][0].update(real_point="ZN-T", real_unit="degF")
        out = deploy_nf.point_settings({}, {}, template)
        self.assertEqual(out["bindings"], [{"id": "zone_temp", "real_point": "ZN-T", "real_unit": "degF"}])
        self.assertEqual(deploy_nf.point_settings({}, {"zoneTemp": "ai.9"}, template)["bindings"], [{"id": "zone_temp", "real_point": "ai.9"}])
        self.assertEqual(deploy_nf.point_settings(out, {"zoneTemp": ""})["bindings"], [])


if __name__ == "__main__":
    unittest.main()
