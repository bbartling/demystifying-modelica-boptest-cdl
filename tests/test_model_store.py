"""Durable model revisions: publication, recovery, isolation and migration. No EnergyPlus and no container."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import warnings
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))

from adapter_contract import FirstOrderLagAdapter  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from twin_server import model, model_workspace as ws  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.cli import main as cli  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402
from twin_server.model_store import ModelStore, StaleRevision, StoreError, digest  # noqa: E402
from twin_server.store import SqliteRepository, bound_model_store  # noqa: E402

HOUSE = model.IDF.read_text(encoding="utf-8")
A, B, C = (HOUSE + f"\n! edit {name}\n" for name in "ABC")


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.use(self.root / "data")

    def use(self, volume: Path) -> None:
        """Stand in for a data volume."""
        volume.mkdir(exist_ok=True)
        self.path = volume / "models.db"
        env = mock.patch.dict(os.environ, TWIN_MODEL_DB=str(self.path), TWIN_DB=str(volume / "twin.db"))
        env.start()
        self.addCleanup(env.stop)
        self.restart_process()

    @staticmethod
    def restart_process() -> None:
        ws._verified.clear()

    @contextlib.contextmanager
    def server(self, **limits):
        """A new server process on the same volume, stopped at the end."""
        self.restart_process()
        with TestClient(create_app(FirstOrderLagAdapter(), **limits)) as client:
            yield client

    def cli(self, *args) -> tuple[int, dict]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli([str(a) for a in args])
        return code, json.loads(out.getvalue() or err.getvalue())


class DurabilityTests(Case):
    def test_revisions_survive_a_new_server_and_the_scored_model_is_untouched(self):
        with self.server() as c:
            first = c.get("/api/model/history").json()
            self.assertEqual((first["active_revision"], first["active_sha256"]), (1, digest(HOUSE)))
            for text in (A, B):
                self.assertEqual(c.post("/api/model/apply", json={"idf": text}).status_code, 200)
            before = c.get("/api/model/history").json()
        with self.server() as c:
            self.assertEqual(c.get("/api/model/history").json(), before)
            self.assertEqual([p["sha256"] for p in before["publications"]], [digest(t) for t in (HOUSE, A, B)])
            self.assertEqual(c.get("/api/model/idf").text, B)
            self.assertEqual(c.get("/health").json()["model_sha256"], digest(B))
            model_id = c.get("/api/models").json()[0]["model_id"]
            self.assertEqual(c.get(f"/api/models/{model_id}/artifact").text, HOUSE)
            answer = c.post("/api/model/revert", json={"version_id": "baseline"}).json()
            self.assertEqual((answer["sha256"], answer["revision"], answer["matches_calibrated_sha256"]), (digest(HOUSE), 4, True))
            self.assertEqual(len(c.get("/api/model/history").json()["publications"]), 4)
        self.assertEqual(model.IDF.read_text(encoding="utf-8"), HOUSE)

    def test_a_second_empty_volume_sees_nothing_of_the_first(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
        self.use(self.root / "other")
        with self.server() as c:
            self.assertEqual([v["sha256"] for v in c.get("/api/model/history").json()["versions"]], [digest(HOUSE)])

    def test_an_existing_volume_with_only_a_run_database_keeps_its_runs(self):
        old = sqlite3.connect(self.path.with_name("twin.db"))
        old.executescript("""CREATE TABLE models (model_id TEXT PRIMARY KEY, created_at TEXT, doc TEXT);
            CREATE TABLE runs (run_id TEXT PRIMARY KEY, created_at TEXT, status TEXT, doc TEXT);""")
        old.execute("INSERT INTO runs VALUES (?, ?, ?, ?)", ("0b9e6d1c-5f0a-4c57-8f8e-6a1d2c3b4a59", "2026-01-01", "stopped", json.dumps(
            {"run_id": "0b9e6d1c-5f0a-4c57-8f8e-6a1d2c3b4a59", "created_at": "2026-01-01", "status": "stopped", "version": 3})))
        old.commit()
        old.close()
        with self.server() as c:
            self.assertEqual(c.get("/api/runs").json()[0]["version"], 3)
            self.assertEqual(c.get("/api/model/idf").text, HOUSE)

    def test_content_and_log_cannot_be_rewritten(self):
        store = ws.ensure_baseline()
        with contextlib.closing(sqlite3.connect(store.path)) as db:
            for sql in ("UPDATE objects SET content = 'x'", "UPDATE versions SET note = 'x'", "UPDATE publications SET note = 'x'", "DELETE FROM publications"):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(sql)


class RefusalTests(Case):
    def active(self):
        return ModelStore(self.path).active()[0]["sha256"]

    def test_stale_and_invalid_edits_change_nothing_and_stop_no_run(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            run = c.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
            stale = {"If-Match-Version": "1"}
            self.assertEqual(c.post("/api/model/apply", json={"idf": B}, headers=stale).status_code, 412)
            self.assertEqual(c.post("/api/model/revert", json={"version_id": "baseline"}, headers=stale).status_code, 412)
            self.assertEqual(c.post("/api/model/candidates", json={"idf": B}, headers=stale).status_code, 412)
            self.assertEqual(c.post("/api/model/apply", json={"idf": "invalid"}).status_code, 422)
            self.assertEqual(c.post("/api/model/apply", content=json.dumps({"idf": HOUSE + "\ud800"})).status_code, 422)
            for bad in ("missing", "../baseline", "0" * 12, "A" * 12):
                self.assertEqual(c.post("/api/model/revert", json={"version_id": bad}).status_code, 404, bad)
            self.assertEqual(self.active(), digest(A))
            self.assertFalse(c.get(f"/api/runs/{run}").json()["finished"])
            self.assertEqual(c.post(f"/api/runs/{run}/advance", json={"wait": True}).status_code, 200)
            answer = c.post("/api/model/apply", json={"idf": B}, headers={"If-Match-Version": "2"}).json()
            self.assertEqual((answer["revision"], answer["stopped_runs"]), (3, [run]))

    def test_candidates_are_separate_until_published(self):
        with self.server() as c:
            one, two = (c.post("/api/model/candidates", json={"idf": t, "note": n}).json() for t, n in ((A, "a"), (B, "b")))
            self.assertEqual(self.active(), digest(HOUSE))
            self.assertEqual(len(c.get("/api/model/history").json()["versions"]), 1)
            self.assertEqual(c.get(f"/api/model/candidates/{two['id']}/idf").text, B)
            self.assertEqual(c.post(f"/api/model/candidates/{one['id']}/publish").json()["sha256"], digest(A))
            self.assertEqual(c.post(f"/api/model/candidates/{two['id']}/publish").status_code, 412)  # based on revision 1
            self.assertEqual([x["id"] for x in c.get("/api/model/candidates").json()["candidates"]], [two["id"]])
            self.assertEqual(c.delete(f"/api/model/candidates/{two['id']}").status_code, 200)
            self.assertEqual(c.post(f"/api/model/candidates/{two['id']}/publish").status_code, 404)
            self.assertEqual(self.active(), digest(A))
        with self.assertRaises(KeyError):
            ModelStore(self.path).content(digest(B))

    def test_writers_with_the_same_expected_revision_cannot_both_win(self):
        store = ws.ensure_baseline()
        gate, results = threading.Barrier(8), []

        def write(i):
            gate.wait()
            try:
                results.append(ModelStore(store.path).publish(HOUSE + f"\n! writer {i}\n", "", expected=1)["revision"])
            except StaleRevision:
                results.append("stale")

        threads = [threading.Thread(target=write, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(map(str, results)), ["2"] + ["stale"] * 7)
        self.assertEqual(store.verify()["publications"], 2)


class DamageTests(Case):
    def test_a_killed_writer_leaves_the_previous_revision(self):
        ws.ensure_baseline().publish(A, "a")
        size = self.path.stat().st_size
        big = "! filler\n" * 400_000  # larger than the page cache, so uncommitted pages reach the file before the kill
        code = f"""
import os, sqlite3, sys
sys.path.insert(0, {str(APP)!r})
from twin_server import model_store
real = sqlite3.connect
def connect(*args, **kwargs):
    db = real(*args, **kwargs)
    db.execute("PRAGMA cache_size=10")
    db.set_trace_callback(lambda sql: os._exit(9) if sql == "COMMIT" else None)
    return db
model_store.sqlite3.connect = connect
model_store.ModelStore({str(self.path)!r}).publish({HOUSE!r} + "! filler\\n" * {big.count(chr(10))}, "interrupted")
"""
        self.assertEqual(subprocess.run([sys.executable, "-c", code], timeout=60).returncode, 9)
        self.assertGreater(self.path.stat().st_size, size + 1_000_000, "the interrupted write never reached the file")
        self.assertTrue(Path(f"{self.path}-journal").exists())
        self.restart_process()
        self.assertEqual(ws.current_idf(), A)
        self.assertEqual(ws.ensure_baseline().verify()["publications"], 2)
        self.assertEqual(ws.apply_idf(B)["revision"], 3)

    def test_a_kill_during_the_first_run_is_still_a_first_run(self):
        code = f"""
import os, sys
sys.path.insert(0, {str(APP)!r})
from twin_server import model_store
model_store._place_new = lambda *a: os._exit(9)
from twin_server import model_workspace
model_workspace.ensure_baseline()
"""
        self.assertEqual(subprocess.run([sys.executable, "-c", code], timeout=60).returncode, 9)
        self.assertFalse(self.path.exists())
        self.assertEqual(ws.current_idf(), HOUSE)

    def test_a_full_disk_refuses_the_edit(self):
        store = ws.ensure_baseline()
        real = sqlite3.connect

        def small(*args, **kwargs):
            db = real(*args, **kwargs)
            db.execute(f"PRAGMA max_page_count={db.execute('PRAGMA page_count').fetchone()[0]}")
            return db

        with self.server() as c:
            with mock.patch("twin_server.model_store.sqlite3.connect", small):
                answer = c.post("/api/model/apply", json={"idf": A + "! more\n" * 20_000})
            self.assertEqual((answer.status_code, answer.json()["error"]), (503, "model store"))
            self.assertIn("full", answer.json()["detail"])
            self.assertEqual(c.get("/api/model/idf").text, HOUSE)
        self.assertEqual(store.verify()["versions"], 1)

    def test_damage_is_reported_and_never_replaced_by_the_bundled_house(self):
        ws.ensure_baseline().publish(A, "a")
        good = self.path.read_bytes()
        flipped = good.replace(b"! edit A", b"! edit Z")
        self.assertNotEqual(flipped, good)
        for name, data in {"flipped content": flipped, "truncated": good[: len(good) // 2], "empty": b"", "other file": b"not a database" * 100}.items():
            with self.subTest(name):
                self.path.write_bytes(data)
                self.restart_process()
                with self.assertRaises(StoreError):
                    create_app(FirstOrderLagAdapter())
                self.assertEqual(self.path.read_bytes(), data, "a damaged store must be left as it is")

    def test_damage_while_running_shows_in_health(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            self.path.write_bytes(self.path.read_bytes().replace(b"! edit A", b"! edit Z"))
            health = c.get("/health")
            self.assertEqual((health.status_code, health.json()["ok"]), (503, False))
            for path in ("/api/model/idf", "/api/config", "/api/calibration/guideline14"):
                self.assertEqual(c.get(path).status_code, 503, path)

    def test_a_lost_store_is_not_a_first_run(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
        self.assertIsNotNone(bound_model_store(os.environ["TWIN_DB"]))
        self.path.unlink()
        self.restart_process()
        with self.assertRaisesRegex(StoreError, "missing"):
            create_app(FirstOrderLagAdapter())
        self.assertFalse(self.path.exists())
        self.assertEqual(self.cli("model-init")[0], 1)
        self.assertEqual(self.cli("model-init", "--discard-missing")[0], 0)
        with self.server() as c:
            self.assertEqual(c.get("/api/model/idf").text, HOUSE)

    def test_a_store_that_vanishes_under_a_running_server_is_an_error(self):
        with self.server() as c:
            self.path.unlink()
            self.assertEqual(c.get("/health").status_code, 503)
            self.assertEqual(c.post("/api/model/apply", json={"idf": A}).status_code, 503)
            self.assertFalse(self.path.exists())

    def test_a_newer_format_is_refused(self):
        ws.ensure_baseline()
        with contextlib.closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA user_version=99")
        self.restart_process()
        with self.assertRaisesRegex(StoreError, "format 99"):
            ws.ensure_baseline()


class RunPinTests(Case):
    def test_a_run_keeps_its_model_and_pruning_protects_it(self):
        seen = []

        class Recorder(FirstOrderLagAdapter):
            def start(self, config):
                seen.append(ws.run_idf(config.model_uri))
                return super().start(config)

        self.restart_process()
        with TestClient(create_app(Recorder(), keep_runs=1)) as c:
            c.post("/api/model/apply", json={"idf": A})
            run = c.post("/api/runs", json={"clock_mode": "external"}).json()
            self.assertEqual((run["model_sha256"], run["model_version_id"]), (digest(A), digest(A)[:12]))
            c.post(f"/api/runs/{run['run_id']}/advance", json={"wait": True})
            for text in (B, C):
                self.assertEqual(c.post("/api/model/apply", json={"idf": text}, params={"reset_runs": False}).json()["stopped_runs"], [])
            self.assertEqual(seen, [A])
            self.assertEqual(ws.prune(1)["would_remove"], [digest(B)[:12]])
            self.assertEqual(ws.prune(1, dry_run=False)["removed"], [digest(B)[:12]])
            self.assertEqual(ws.version_text(digest(A)[:12]), A)
            self.assertEqual(c.post("/api/model/revert", json={"version_id": digest(B)[:12]}).status_code, 404)
            c.post(f"/api/runs/{run['run_id']}/stop")
            c.post("/api/runs", json={"clock_mode": "external"})  # the older run leaves the run database
            self.assertEqual(ws.prune(1)["would_remove"], [digest(A)[:12]])
            self.assertEqual(ws.ensure_baseline().verify()["publications"], 4)

    def test_a_refused_run_leaves_no_pin(self):
        with self.server(max_runs=0) as c:
            self.assertEqual(c.post("/api/runs", json={"clock_mode": "external"}).status_code, 409)
        self.assertEqual(ws.ensure_baseline().verify()["pinned_runs"], 0)

    def test_the_engine_adapter_reads_the_pinned_text(self):
        store = ws.ensure_baseline()
        store.publish(A, "a")
        store.publish(B, "b")
        self.assertEqual(ws.run_idf("sha256:" + digest(A)), A)
        self.assertEqual(ws.run_idf("builtin://little-house"), B)
        with self.assertRaises(KeyError):
            ws.run_idf("sha256:" + "0" * 64)

    def test_a_model_the_engine_can_not_start_leaves_no_folder(self):
        ws.ensure_baseline().publish(HOUSE.replace("Timestep,4;", "Timestep,6;"), "")
        epw = self.root / "station.epw"
        epw.write_text("LOCATION,a,b,c,d,e,41.98,-87.92,-6.0,201.0\n", encoding="utf-8")
        config = mock.Mock(step_seconds=60, config={"start_at": "01-15"}, model_uri="active")
        with mock.patch.object(model, "weather_file", return_value=epw), \
                mock.patch("twin_server.eplus_adapter.tempfile.mkdtemp") as mkdtemp, self.assertRaises(RuntimeError):
            EnergyPlusAdapter(self.root).start(config)
        mkdtemp.assert_not_called()


class BackupTests(Case):
    def test_backup_restore_and_rollback(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            code, made = self.cli("model-backup", self.root / "copy.db")
            self.assertEqual((code, made["backup"]["active"]["sha256"]), (0, digest(A)))
            c.post("/api/model/apply", json={"idf": B})
        self.assertEqual(self.cli("model-backup", self.root / "copy.db")[0], 1, "a backup must not be overwritten")
        self.assertEqual(self.cli("model-restore", self.root / "copy.db")[0], 1, "an existing store needs --replace")
        code, plan = self.cli("model-restore", self.root / "copy.db", "--dry-run")
        self.assertEqual((code, plan["replaces_existing"], ws.current_idf()), (0, True, B))
        code, done = self.cli("model-restore", self.root / "copy.db", "--replace")
        self.assertEqual((code, ModelStore(done["previous_kept_as"]).active()[1]), (0, B))
        with self.server() as c:
            self.assertEqual(c.get("/api/model/idf").text, A)
        self.path.unlink()
        self.restart_process()
        self.assertEqual(self.cli("model-restore", self.root / "copy.db")[0], 0)
        self.assertEqual(ws.current_idf(), A)
        self.assertEqual(self.cli("model-status")[1]["versions"], 2)

    def test_a_damaged_backup_is_refused_and_the_store_stays(self):
        ws.ensure_baseline().publish(A, "a")
        self.cli("model-backup", self.root / "copy.db")
        bad = self.root / "bad.db"
        bad.write_bytes((self.root / "copy.db").read_bytes().replace(b"! edit A", b"! edit Z"))
        code, answer = self.cli("model-restore", bad, "--replace")
        self.assertEqual((code, answer["error"]), (1, "StoreError"))
        self.assertEqual(ws.current_idf(), A)
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ["models.db"])


class LegacyTests(Case):
    """The file workspace of the versions before this store: manifest.json, baseline.idf, history/ and an edited house.idf."""

    def legacy(self, active=B, versions=(HOUSE, A, B)) -> tuple[Path, Path]:
        folder = self.root / "old" / "data" / "model_workspace"
        (folder / "history").mkdir(parents=True)
        (folder / "baseline.idf").write_text(HOUSE, encoding="utf-8", newline="\n")
        rows = []
        for i, text in enumerate(versions):
            (folder / "history" / f"{digest(text)[:12]}.idf").write_text(text, encoding="utf-8", newline="\n")
            rows.append({"id": digest(text)[:12], "sha256": digest(text), "created_at": f"2026-12-0{i + 1}T00:00:00+00:00", "note": f"n{i}", "source": "api"})
        (folder / "manifest.json").write_text(json.dumps({"versions": rows, "active_version_id": digest(active)[:12]}), encoding="utf-8")
        idf = self.root / "old" / "house.idf"
        idf.write_text(active, encoding="utf-8", newline="\n")
        return folder, idf

    def test_dry_run_import_and_repeat(self):
        folder, idf = self.legacy()
        code, plan = self.cli("model-import", folder, idf, "--dry-run")
        self.assertEqual((code, plan["imported"], self.path.exists()), (0, False, False))
        code, done = self.cli("model-import", folder, idf)
        self.assertEqual((code, done["imported"], done["active"]), (0, True, digest(B)[:12]))
        before = ws.history()
        self.assertEqual([(v["sha256"], v["created_at"][:10]) for v in before["versions"][1:]], [(digest(A), "2026-12-02"), (digest(B), "2026-12-03")])
        self.assertEqual(self.cli("model-import", folder, idf)[1]["message"], "already imported")
        self.assertEqual(ws.history(), before)
        with self.server() as c:
            self.assertEqual(c.get("/api/model/idf").text, B)
        self.assertEqual(idf.read_text(encoding="utf-8"), B)

    def test_import_into_a_volume_the_new_server_already_started_on(self):
        with self.server():
            pass
        self.assertEqual(self.cli("model-import", *self.legacy())[1]["imported"], True)
        self.assertEqual(ws.current_idf(), B)

    def test_import_never_replaces_newer_revisions(self):
        ws.ensure_baseline().publish(C, "newer")
        self.assertEqual(self.cli("model-import", *self.legacy())[0], 1)
        self.assertEqual(ws.current_idf(), C)

    def test_an_interrupted_older_apply_keeps_the_text_that_ran(self):
        folder, idf = self.legacy(active=C, versions=(HOUSE, A))
        self.assertEqual(self.cli("model-import", folder, idf)[0], 0)
        self.assertEqual(ws.current_idf(), C)

    def test_an_incomplete_older_workspace_is_refused_with_reasons(self):
        folder, idf = self.legacy()
        (folder / "history" / f"{digest(A)[:12]}.idf").write_text("changed", encoding="utf-8")
        (folder / "history" / f"{digest(B)[:12]}.idf").unlink()
        code, answer = self.cli("model-import", folder, idf)
        self.assertEqual(code, 1)
        self.assertIn("does not match", answer["detail"])
        self.assertIn("is missing", answer["detail"])
        self.assertFalse(self.path.exists())
        (folder / "manifest.json").write_text("{", encoding="utf-8")
        self.assertIn("not readable", self.cli("model-import", folder, idf)[1]["detail"])

    def test_a_checkout_with_older_edits_imports_them_on_the_first_run(self):
        folder, idf = self.legacy()
        shutil.copytree(APP / "data", self.root / "old" / "data", dirs_exist_ok=True, ignore=shutil.ignore_patterns("model_workspace"))
        with mock.patch.object(model, "LAB", self.root / "old"), mock.patch.object(model, "IDF", idf):
            self.assertEqual(ws.current_idf(), B)
            self.assertEqual(model.calibrated_idf(), HOUSE)

    def test_windows_line_ends_do_not_look_like_an_edit(self):
        idf = self.root / "house.idf"
        idf.write_bytes(HOUSE.replace("\n", "\r\n").encode("utf-8"))
        self.assertFalse(ws.read_legacy(self.root / "none", idf)["edited"])


class ConnectionTests(Case):
    def test_every_connection_is_closed(self):
        """Counts real connections, because Python before 3.13 does not warn about an open one."""
        real, opened = sqlite3.connect, []

        class Counted(sqlite3.Connection):
            open = True

            def close(self):
                self.open = False
                super().close()

        def connect(*args, **kwargs):
            opened.append(real(*args, factory=Counted, **kwargs))
            return opened[-1]

        with mock.patch("sqlite3.connect", connect), warnings.catch_warnings():
            warnings.simplefilter("error", ResourceWarning)
            with self.server() as c:
                c.post("/api/model/apply", json={"idf": A})
                c.post("/api/model/apply", json={"idf": "invalid"})
                c.post("/api/runs", json={"clock_mode": "external"})  # still active at shutdown
            self.path.write_bytes(b"damaged")
            self.restart_process()
            with self.assertRaises(StoreError):
                create_app(FirstOrderLagAdapter())
            (self.root / "bad.db").write_bytes(b"not a database" * 100)
            with self.assertRaises(sqlite3.DatabaseError):
                SqliteRepository(str(self.root / "bad.db"))
        self.assertGreater(len(opened), 5)
        self.assertEqual([c for c in opened if c.open], [])


class IsolationTests(unittest.TestCase):
    def test_every_test_that_uses_the_server_is_isolated_first(self):
        for path in TESTS.glob("test_*.py"):
            text = path.read_text(encoding="utf-8")
            used = re.search(r"^\s*(from|import) twin_server", text, re.M)
            if used:
                guard = text.find("import isolated_twin")
                self.assertTrue(0 <= guard < used.start(), f"{path.name} must import isolated_twin before twin_server")

    def test_tests_use_a_temporary_store_and_leave_the_scored_file_alone(self):
        self.assertTrue(Path(os.environ["TWIN_MODEL_DB"]).is_relative_to(tempfile.gettempdir()))
        self.assertNotIn("TWIN_DB", os.environ)
        self.assertEqual(hashlib.sha256(model.IDF.read_text(encoding="utf-8").encode()).hexdigest(), model.calibration()["model"]["idf_sha256"])


if __name__ == "__main__":
    unittest.main()
