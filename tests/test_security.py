"""Permissions, other web sites, request size and left over folders. A refusal must leave every run as it was."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))

from adapter_contract import FirstOrderLagAdapter  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from twin_server import auth, model, workdir  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.cli import main as cli  # noqa: E402
from twin_server.store import SqliteRepository  # noqa: E402

EDIT = model.IDF.read_text(encoding="utf-8") + "\n! edit\n"


class Case(unittest.TestCase):
    def server(self, **env) -> TestClient:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.dict(os.environ, TWIN_MODEL_DB=str(Path(folder.name) / "models.db"), **env)
        patch.start()
        self.addCleanup(patch.stop)
        client = TestClient(create_app(FirstOrderLagAdapter(), SqliteRepository()))
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return client


class RoleTests(Case):
    def setUp(self):
        self.tokens = {}
        rows = []
        for role in auth.ROLES:
            self.tokens[role], entry = auth.new_token(f"a {role}", role)
            rows.append(entry)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "tokens.json"
        self.file.write_text(json.dumps({"tokens": rows}), encoding="utf-8")
        self.client = self.server(TWIN_TOKENS_FILE=str(self.file))

    def ask(self, role, method, path, body=None, **headers):
        if role:
            headers["Authorization"] = f"Bearer {self.tokens[role]}"
        return self.client.request(method, path, json=body, headers=headers)

    def test_every_change_needs_its_permission(self):
        """The table is complete: a route that changes something and is not in it fails the test below."""
        run = self.ask("operator", "POST", "/api/runs", {"clock_mode": "external"}).json()["run_id"]
        nobody = "0b9e6d1c-5f0a-4c57-8f8e-6a1d2c3b4a59"
        calls = {
            "run": [("POST", "/api/runs", {"clock_mode": "sometimes"}), ("POST", f"/api/runs/{run}/advance", {"steps": 0}), ("POST", f"/api/runs/{nobody}/stop", None)],
            "control": [("POST", f"/api/runs/{run}/inputs", {"inputs": {"u": 1}})],
            "propose": [("POST", "/api/model/candidates", {"idf": ""}), ("DELETE", f"/api/model/candidates/{nobody}", None), ("POST", "/api/models", {})],
            "publish": [("POST", "/api/model/apply", {"idf": ""}), ("POST", "/api/model/revert", {"version_id": ""}), ("POST", f"/api/model/candidates/{nobody}/publish", None)],
        }
        for scope, rows in calls.items():
            for role in (None, *auth.ROLES):
                for method, path, body in rows:
                    with self.subTest(role=role, path=path):
                        code = self.ask(role, method, path, body).status_code
                        if role is None:
                            self.assertEqual(code, 401)
                        elif scope in auth.ROLES[role]:
                            self.assertIn(code, (404, 422))  # allowed, and then refused for its content
                        else:
                            self.assertEqual(code, 403)
        self.assertEqual(self.ask(None, "GET", f"/api/runs/{run}").json()["status"], "ready")

    def test_no_changing_route_is_without_a_permission(self):
        paths = self.client.get("/openapi.json").json()["paths"]
        for path, methods in paths.items():
            for method in methods:
                if method == "get":
                    continue
                url = path
                for name in ("run_id", "candidate_id", "import_id", "experiment_id"):
                    url = url.replace("{" + name + "}", "0b9e6d1c-5f0a-4c57-8f8e-6a1d2c3b4a59")
                with self.subTest(path=path, method=method):
                    self.assertEqual(self.client.request(method.upper(), url).status_code, 401)

    def test_refusals_do_not_touch_a_run_or_the_model(self):
        run = self.ask("operator", "POST", "/api/runs", {"clock_mode": "external"}).json()["run_id"]
        self.client.app.state.runner.threads[run].started.wait(10)
        before = (self.ask(None, "GET", f"/api/runs/{run}").json(), self.client.get("/api/model/history").json())
        for role, path, body in (("engineer", "/api/model/apply", {"idf": EDIT}), ("operator", "/api/runs/reset", {}), ("viewer", f"/api/runs/{run}/stop", None),
                                 (None, "/api/model/apply", {"idf": EDIT}), ("publisher", "/api/model/apply", {"idf": "broken"})):
            self.assertIn(self.ask(role, "POST", path, body).status_code, (401, 403, 422))
        self.assertEqual((self.ask(None, "GET", f"/api/runs/{run}").json(), self.client.get("/api/model/history").json()), before)
        self.assertEqual(self.ask("operator", "POST", f"/api/runs/{run}/advance", {"wait": True}).status_code, 200)

    def test_tokens_are_not_kept_or_shown(self):
        self.assertFalse(any(token in self.file.read_text(encoding="utf-8") for token in self.tokens.values()))
        refused = self.ask(None, "POST", "/api/runs", {}, Authorization="Bearer wrong-secret")
        self.assertEqual((refused.status_code, refused.headers["www-authenticate"], "wrong-secret" in refused.text), (401, "Bearer", False))
        for path in ("/health", "/api/agent", "/api/demo", "/api/config"):
            self.assertNotIn(auth.token_hash(self.tokens["admin"]), self.client.get(path).text)

    def test_a_damaged_or_empty_file_does_not_open_the_server(self):
        for text in ("{", "{}", '{"tokens": []}', '{"tokens": [{"name": "x", "role": "root", "sha256": "' + "0" * 64 + '"}]}', '{"tokens": [{"name": "x", "role": "admin", "sha256": "plain"}]}'):
            self.file.write_text(text, encoding="utf-8")
            with self.subTest(text), self.assertRaisesRegex(ValueError, "does not start"):
                create_app(FirstOrderLagAdapter(), SqliteRepository())

    def test_the_command_line_makes_a_token(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli(["make-token", "agent", "--role", "engineer"]), 0)
        doc = json.loads(out.getvalue())
        self.assertEqual(auth.token_hash(doc["token"]), doc["tokens_file_entry"]["sha256"])


class ReadTests(Case):
    def test_reading_can_need_a_token_and_probes_still_work(self):
        c = self.server(TWIN_API_KEY="k", TWIN_PROTECT_READS="1")
        self.assertEqual((c.get("/health").status_code, c.get("/api/model/idf").status_code, c.get("/api/runs").status_code), (200, 401, 401))
        self.assertEqual(c.get("/api/model/idf", headers={"Authorization": "Bearer k"}).status_code, 200)
        self.assertEqual(c.get("/health").json()["auth"], "token")

    def test_protected_reads_without_a_token_are_a_mistake(self):
        with mock.patch.dict(os.environ, TWIN_PROTECT_READS="1"), self.assertRaisesRegex(ValueError, "needs"):
            create_app(FirstOrderLagAdapter(), SqliteRepository())


class OriginTests(Case):
    def post(self, c, origin):
        return c.post("/api/runs/reset", headers={"Origin": origin})

    def test_another_site_can_not_change_an_open_server(self):
        """A request without a body needs no preflight, so CORS alone does not stop it."""
        c = self.server()
        run = c.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
        for origin in ("http://elsewhere", "null", "http://localhost.elsewhere", "http://testserver.elsewhere", "https://localhost@elsewhere"):
            with self.subTest(origin):
                self.assertEqual(self.post(c, origin).status_code, 403)
        self.assertIn(run, c.app.state.runner.threads)
        for origin in ("http://testserver", "http://localhost:5173", "http://127.0.0.1:8080"):
            self.assertEqual(self.post(c, origin).status_code, 200, origin)

    def test_a_gateway_is_allowed_by_name(self):
        c = self.server(TWIN_CORS="http://gateway:8080, https://twin.example/")
        self.assertEqual([self.post(c, o).status_code for o in ("http://gateway:8080", "https://twin.example", "http://gateway:9090")], [200, 200, 403])
        self.assertEqual(c.get("/health", headers={"Origin": "http://gateway:8080"}).headers["access-control-allow-origin"], "http://gateway:8080")
        self.assertEqual(self.post(self.server(TWIN_CORS="*"), "http://anywhere").status_code, 200)
        asked = c.options("/api/storage/policy", headers={"Origin": "http://gateway:8080", "Access-Control-Request-Method": "PUT"})
        self.assertEqual(asked.status_code, 200)


class RebindingTests(Case):
    def test_a_public_name_that_points_here_is_not_trusted_without_a_token(self):
        def same(c, host, **headers):
            return c.post("/api/runs/reset", headers={"Origin": f"http://{host}", "Host": host, **headers}).status_code

        c = self.server()
        for host in ("evil.example:5010", "evil.example", "127.0.0.1.evil.example:5010"):
            self.assertEqual(same(c, host), 403, host)
        for host in ("192.168.1.20:5010", "[fd00::1]:5010", "twin:5010", "edge-box.local:5010"):
            self.assertEqual(same(c, host), 200, host)
        self.assertEqual(same(self.server(TWIN_CORS="http://twin.example"), "twin.example"), 200)
        self.assertEqual(same(self.server(TWIN_API_KEY="k"), "twin.example", Authorization="Bearer k"), 200)


class NumberTests(Case):
    def test_numbers_that_json_does_not_know_are_refused_and_lists_stay_readable(self):
        c = self.server()
        head = {"Content-Type": "application/json"}
        for path, text in (("/api/runs", '{"clock_mode": "external", "config": {"note": NaN}}'), ("/api/runs", '{"clock_mode": "external", "config": {"speed": Infinity}}'),
                           ("/api/model/imports", '{"kind": "fresh", "model": {"name": "a.idf", "text": "x"}, "calibration": {"nmbe_pct": NaN}}'),
                           ("/api/runs", '{"clock_mode": "external", "config": {"speed": 1' + "0" * 400 + "}}"), ("/api/runs", '{"clock_mode": "external", "config": {"input_stale_s": "abc"}}'),
                           ("/api/runs", '{"clock_mode": "external", "config": {"a": %s1%s}}' % ("[" * 300, "]" * 300)), ("/api/runs", '{"clock_mode": "external", "inputs": {"u": 1' + "0" * 400 + "}}")):
            with self.subTest(text[:80]):
                self.assertEqual(c.post(path, content=text, headers=head).status_code, 422)
        self.assertEqual(c.app.state.runner.threads, {})
        self.assertEqual((c.get("/api/runs").status_code, c.get("/api/model/imports").status_code), (200, 200))

    def test_an_epjson_of_another_shape_is_kept_and_named(self):
        from twin_server import imports
        for text in ('{"Version": {"a": "b"}}', '{"Version": []}', '{"a": ' * 2000 + "1" + "}" * 2000):
            with self.subTest(text[:30]), mock.patch.object(imports.idf, "schema"), self.assertRaises(ValueError):
                imports.to_idf("m.epJSON", text.encode(), Path("."))


class SizeTests(Case):
    def test_a_large_request_is_refused_with_and_without_its_length(self):
        c = self.server(TWIN_MAX_BODY_MB="0.01")
        self.assertEqual(c.post("/api/model/validate", json={"idf": "x" * 20000}).status_code, 413)

        def parts():
            yield b'{"idf": "'
            for _ in range(20):
                yield b"x" * 1000
            yield b'"}'

        self.assertEqual(c.post("/api/model/validate", content=parts(), headers={"Content-Type": "application/json"}).status_code, 413)
        self.assertEqual(c.post("/api/model/validate", json={"idf": "x" * 100}).status_code, 422)


class WorkDirTests(unittest.TestCase):
    def test_only_folders_without_an_owner_are_removed(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(tempfile, "tempdir", tmp):
            left = Path(subprocess.run([sys.executable, "-c", "import sys, os; sys.path.insert(0, sys.argv[1]); from twin_server.workdir import WorkDir; "
                                        "w = WorkDir('run'); print(w.path, flush=True); os._exit(9)", str(APP)],
                                       env={**os.environ, "TMP": tmp, "TEMP": tmp, "TMPDIR": tmp}, capture_output=True, text=True, check=False).stdout.strip())
            self.assertTrue(left.is_dir())
            foreign = Path(tmp) / "twin-work-not-ours"
            foreign.mkdir()
            with workdir.WorkDir("run") as used:
                self.assertEqual(workdir.sweep(), [left.name])
                self.assertEqual((left.exists(), used.exists(), foreign.exists()), (False, True, True))
            self.assertFalse(used.exists())


if __name__ == "__main__":
    unittest.main()
