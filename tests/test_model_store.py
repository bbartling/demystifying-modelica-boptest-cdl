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
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime, timezone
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
from twin_server import recovery  # noqa: E402
from twin_server.store import SqliteRepository, read_run_links  # noqa: E402

# Runs in its own process and ends it hard at the given file operation.
KILL_CODE = """
import os, pathlib, sys
sys.path.insert(0, sys.argv[1])
from twin_server import recovery
left = int(sys.argv[2])
def counted(real):
    def call(*args, **kwargs):
        global left
        left -= 1
        if left == 0:
            os._exit(9)
        return real(*args, **kwargs)
    return call
recovery.sync_file, recovery.sync_dir, recovery.copy_database = map(counted, (recovery.sync_file, recovery.sync_dir, recovery.copy_database))
os.replace, recovery.shutil.copy2 = counted(os.replace), counted(recovery.shutil.copy2)
pathlib.Path.unlink = counted(pathlib.Path.unlink)
"""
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
            history = c.get("/api/model/history").json()
            stale = {"If-Match-Version": history["active_token"].replace(".2", ".1")}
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
            answer = c.post("/api/model/apply", json={"idf": B}, headers={"If-Match-Version": history["active_token"]}).json()
            self.assertEqual((answer["revision"], answer["stopped_runs"]), (3, [run]))

    def test_candidates_are_separate_until_published(self):
        with self.server() as c:
            one, two = (c.post("/api/model/candidates", json={"idf": t, "note": n}).json() for t, n in ((A, "a"), (B, "b")))
            self.assertEqual(self.active(), digest(HOUSE))
            self.assertEqual(len(c.get("/api/model/history").json()["versions"]), 1)
            self.assertEqual(c.get(f"/api/model/candidates/{two['id']}/idf").text, B)
            self.assertEqual(c.post(f"/api/model/candidates/{one['id']}/publish").json()["sha256"], digest(A))
            self.assertEqual(c.post(f"/api/model/candidates/{two['id']}/publish").status_code, 412)  # based on the first model
            self.assertEqual([x["id"] for x in c.get("/api/model/candidates").json()["candidates"]], [two["id"]])
            self.assertEqual(c.delete(f"/api/model/candidates/{two['id']}").status_code, 200)
            self.assertEqual(c.post(f"/api/model/candidates/{two['id']}/publish").status_code, 404)
            self.assertEqual(self.active(), digest(A))
        with self.assertRaises(KeyError):
            ModelStore(self.path).content(digest(B))

    def test_writers_with_the_same_expected_revision_cannot_both_win(self):
        store = ws.ensure_baseline()
        gate, results, token = threading.Barrier(8), [], store.active()[0]["token"]

        def write(i):
            gate.wait()
            try:
                results.append(ModelStore(store.path).publish(HOUSE + f"\n! writer {i}\n", "", expected=token)["revision"])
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
        self.assertIsNotNone(read_run_links(os.environ["TWIN_DB"]).store_id)
        self.path.unlink()
        self.restart_process()
        with self.assertRaisesRegex(StoreError, "missing"):
            create_app(FirstOrderLagAdapter())
        self.assertFalse(self.path.exists())
        self.assertEqual(self.cli("model-init")[0], 1)
        self.assertEqual(self.cli("model-init", "--discard-missing")[0], 0)
        with self.server() as c:
            self.assertEqual(c.get("/api/model/idf").text, HOUSE)
            self.assertEqual(c.get("/api/runs").status_code, 200)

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
        ws.ensure_baseline().publish(HOUSE + "\nHVACTemplate:Thermostat, Comfort, , 21, , 24;\n", "")
        epw = self.root / "station.epw"
        epw.write_text("LOCATION,a,b,c,d,e,41.98,-87.92,-6.0,201.0\n", encoding="utf-8")
        config = mock.Mock(step_seconds=60, config={"start_at": "01-15"}, model_uri="active", artifacts={})
        with mock.patch.object(model, "weather_file", return_value=epw), \
                mock.patch("twin_server.workdir.tempfile.mkdtemp") as mkdtemp, self.assertRaisesRegex(ValueError, "HVACTemplate"):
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
        self.assertEqual((code, plan["replaces"], ws.current_idf()), (0, [str(self.path)], B))
        code, done = self.cli("model-restore", self.root / "copy.db", "--replace")
        self.assertEqual((code, ModelStore(done["previous_kept_as"][0]).active()[1]), (0, B))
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
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ["models.db", "models.db.lock", "twin.db.lock"])


class RecoveryCase(Case):
    """Two databases with a finished run, and helpers to damage or restore them."""

    def setUp(self):
        super().setUp()
        self.run_db = Path(os.environ["TWIN_DB"])

    def finished_run(self, c) -> str:
        run_id = c.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
        self.assertEqual(c.post(f"/api/runs/{run_id}/stop").json()["state"], "done")
        return run_id

    def files(self) -> dict:
        """Every file that matters, by content. Reading a run database can leave an empty -wal and a -shm index, which hold no data."""
        found = {p.name: p.read_bytes() for p in self.path.parent.iterdir() if p.is_file() and p.suffix != ".lock" and not p.name.endswith("-shm")}
        if "models.db.restoring" not in found:
            found.pop("twin.db.restoring", None)  # a mark without its record means nothing; a crash can leave it
        return {name: hashlib.sha256(data).hexdigest() for name, data in found.items() if data or not name.endswith("-wal")}

    @contextlib.contextmanager
    def unchanged(self):
        before = self.files()
        yield
        self.assertEqual(self.files(), before, "a refusal must leave every file as it was")

    def refuses_to_start(self, reason: str) -> None:
        self.restart_process()
        with self.unchanged(), self.assertRaisesRegex(StoreError, reason):
            create_app(FirstOrderLagAdapter())


class RestoreKeepsRunsTests(RecoveryCase):
    """Review finding 1: retained runs lost their model after a restore."""

    def test_a_backup_without_the_model_of_a_stored_run_is_refused(self):
        old, pair = self.root / "old.db", self.root / "pair"
        with self.server() as c:
            self.cli("model-backup", old)
            c.post("/api/model/apply", json={"idf": A})
            run = self.finished_run(c)
            code, made = self.cli("model-backup", pair, "--with-runs")
            self.assertEqual((code, made["backup"]["runs"]), (0, 1))
            c.post("/api/model/apply", json={"idf": B})
        with self.unchanged():
            code, plan = self.cli("model-restore", old, "--dry-run")
            self.assertEqual((code, plan["ok"]), (1, False))
            self.assertIn(run, plan["conflicts"][0])
            code, answer = self.cli("model-restore", old, "--replace")
            self.assertEqual(code, 1)
            self.assertIn("paired backup", answer["detail"])
        # The matching pair brings back both databases.
        code, done = self.cli("model-restore", pair, "--replace")
        self.assertEqual((code, len(done["previous_kept_as"]), done["store"]["pinned_runs"]), (0, 2, 1))
        with self.server() as c:
            self.assertEqual(c.get("/api/model/idf").text, A)
            self.assertEqual(ws.run_idf("sha256:" + c.get(f"/api/runs/{run}").json()["model_sha256"]), A)
        self.assertEqual(ModelStore(done["previous_kept_as"][0]).active()[1], B)

    def test_a_restore_can_be_undone_and_old_tokens_stay_dead(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            self.cli("model-backup", self.root / "pair", "--with-runs")
            token = c.post("/api/model/apply", json={"idf": B}).json()["token"]
            run = self.finished_run(c)
        models, runs = self.cli("model-restore", self.root / "pair", "--replace")[1]["previous_kept_as"]
        with self.unchanged():
            self.assertEqual(self.cli("model-restore", models, "--runs", self.root / "none", "--replace")[0], 1)
            self.assertEqual(self.cli("model-restore", self.root / "pair" / "models.db", "--runs", runs, "--replace")[0], 1)
        self.assertEqual(self.cli("model-restore", models, "--runs", runs, "--replace")[0], 0)
        with self.server() as c:
            self.assertEqual((c.get("/api/model/idf").text, c.get(f"/api/runs/{run}").json()["model_sha256"]), (B, digest(B)))
            self.assertEqual(c.post("/api/model/apply", json={"idf": C}, headers={"If-Match-Version": token}).status_code, 412)

    def test_a_backup_from_before_the_run_gets_its_pin_back(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            self.cli("model-backup", self.root / "copy.db")
            run = self.finished_run(c)
        code, done = self.cli("model-restore", self.root / "copy.db", "--replace")
        self.assertEqual((code, done["store"]["pinned_runs"]), (0, 1))
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": B})
            self.assertEqual(ws.prune(1, dry_run=False)["removed"], [])
            self.assertEqual(ws.run_idf("sha256:" + c.get(f"/api/runs/{run}").json()["model_sha256"]), A)

    def test_direct_pruning_and_a_start_both_rebuild_lost_pins(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            for _ in range(3):
                self.finished_run(c)
            c.post("/api/model/apply", json={"idf": B})

        def drop_pins():
            with contextlib.closing(sqlite3.connect(self.path)) as db:
                db.execute("DELETE FROM pins")
                db.commit()
            self.restart_process()

        drop_pins()
        self.assertEqual(self.cli("model-prune", "--keep", 1)[1]["would_remove"], [])
        self.assertEqual(self.cli("model-prune", "--keep", 1, "--yes")[1]["removed"], [])
        self.assertEqual(ModelStore(self.path).verify()["pinned_runs"], 3)
        drop_pins()
        with self.server():
            self.assertEqual(ModelStore(self.path).verify()["pinned_runs"], 3)

    def test_every_stored_run_is_checked_and_runs_without_a_record_are_counted(self):
        with self.server():
            pass
        repo = SqliteRepository(str(self.run_db))
        for i in range(150):
            repo.add_run({"run_id": f"old-{i}", "created_at": f"2026-01-01T00:00:{i:03}", "status": "stopped"})
        self.assertEqual(self.cli("model-status")[1]["runs_without_model_record"], 150)
        with self.server():
            pass
        repo.add_run({"run_id": "lost", "created_at": "2020", "status": "stopped", "model_sha256": digest(C)})
        repo.close()
        code, status = self.cli("model-status")
        self.assertEqual((code, status["ok"], len(status["conflicts"])), (1, False, 1))
        self.assertEqual(self.cli("model-prune")[0], 1)
        self.refuses_to_start("run lost used model")

    def test_accepted_loss_is_explicit_and_recorded(self):
        with self.server() as c:
            self.cli("model-backup", self.root / "old.db")
            c.post("/api/model/apply", json={"idf": A})
            run = self.finished_run(c)
        code, done = self.cli("model-restore", self.root / "old.db", "--replace", "--accept-loss")
        self.assertEqual((code, len(done["previous_kept_as"])), (0, 2))
        with self.server() as c:
            doc = c.get(f"/api/runs/{run}").json()
            self.assertEqual((doc["model_missing"], doc["model_sha256"]), (True, digest(A)))
        self.assertEqual(self.cli("model-status")[1]["runs_with_accepted_loss"], 1)

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, "needs a folder this user can not write")
    def test_a_backup_in_a_read_only_folder_restores_into_an_empty_place(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            run = self.finished_run(c)
            self.cli("model-backup", self.root / "pair", "--with-runs")
        (self.root / "pair").chmod(0o500)
        self.addCleanup((self.root / "pair").chmod, 0o700)
        self.use(self.root / "new computer")
        self.assertEqual(self.cli("model-restore", self.root / "pair")[0], 0)
        with self.server() as c:
            self.assertEqual((c.get("/api/model/idf").text, c.get(f"/api/runs/{run}").status_code), (A, 200))

    def test_a_paired_backup_must_be_complete_and_unchanged(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            self.finished_run(c)
            self.cli("model-backup", self.root / "pair", "--with-runs")
        self.assertEqual(self.cli("model-backup", self.root / "pair", "--with-runs")[0], 1)
        for i, damage in enumerate((lambda p: (p / "twin.db").unlink(), lambda p: (p / "manifest.json").write_text("{}"),
                                    lambda p: (p / "models.db").write_bytes((p / "models.db").read_bytes().replace(b"! edit A", b"! edit Z")))):
            bad = self.root / f"bad{i}"
            shutil.copytree(self.root / "pair", bad)
            damage(bad)
            with self.unchanged():
                self.assertEqual(self.cli("model-restore", bad, "--replace", "--accept-loss")[0], 1)

    def test_a_paired_backup_says_when_it_was_taken_not_when_the_model_was_published(self):
        """PR #77 follow-up: two backups around a new run, without an edit, had the same date."""
        clock = [datetime(2026, 3, 8, 6, 59, 59, 250000, tzinfo=timezone.utc), datetime(2026, 11, 1, 7, 0, tzinfo=timezone.utc)]
        with self.server() as c:
            for name, now in zip(("first", "second"), clock):
                self.finished_run(c)
                with mock.patch.object(recovery, "_now", return_value=now):
                    self.assertEqual(self.cli("model-backup", self.root / name, "--with-runs")[0], 0)
        first, second = (json.loads((self.root / name / "manifest.json").read_text(encoding="utf-8")) for name in ("first", "second"))
        self.assertEqual([m["created_at"] for m in (first, second)], ["2026-03-08T06:59:59.250000+00:00", "2026-11-01T07:00:00+00:00"])
        self.assertEqual((first["active"], second["runs"]), (second["active"], first["runs"] + 1))
        self.assertNotEqual(first["active"]["published_at"], first["created_at"])
        self.assertEqual(self.cli("model-restore", self.root / "first", "--replace")[0], 0)

    def test_a_pair_restores_over_damaged_databases(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            run = self.finished_run(c)
            self.cli("model-backup", self.root / "pair", "--with-runs")
        self.path.write_bytes(b"damaged")
        self.run_db.write_bytes(b"damaged" * 100)
        self.refuses_to_start("can not be read")
        self.assertEqual(self.cli("model-restore", self.root / "pair", "--replace")[0], 0)
        with self.server() as c:
            self.assertEqual((c.get("/api/model/idf").text, c.get(f"/api/runs/{run}").status_code), (A, 200))

    def test_recovery_needs_the_server_stopped(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            self.cli("model-backup", self.root / "copy.db")
            code, answer = self.cli("model-restore", self.root / "copy.db", "--replace")
            self.assertEqual(code, 1)
            self.assertIn("stop the server", answer["detail"])
            self.assertEqual(self.cli("model-restore", self.root / "copy.db", "--dry-run")[0], 0)
        with recovery.StoreLock(self.path, exclusive=True), self.assertRaisesRegex(StoreError, "being restored"):
            create_app(FirstOrderLagAdapter())
        self.assertEqual(self.cli("model-restore", self.root / "copy.db", "--replace")[0], 0)

    def test_a_restore_killed_at_any_file_operation_can_be_finished_or_never_happened(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            old_run = self.finished_run(c)
            self.cli("model-backup", self.root / "pair", "--with-runs")
            c.post("/api/model/apply", json={"idf": B})
            new_run = self.finished_run(c)
        folder = self.path.parent
        shutil.copytree(folder, self.root / "start")
        code = KILL_CODE + """
recovery.restore(*map(pathlib.Path, sys.argv[3:6]), replace=True)
"""
        outcomes = []
        for step in range(1, 200):
            shutil.rmtree(folder)
            shutil.copytree(self.root / "start", folder)
            done = subprocess.run([sys.executable, "-c", code, str(APP), str(step), str(self.root / "pair"), str(self.path), str(self.run_db)],
                                  capture_output=True, text=True, timeout=60)
            if done.returncode == 0:
                break
            self.assertEqual(done.returncode, 9, done.stderr)
            decided = Path(f"{self.path}.restoring").exists()
            if decided:
                self.refuses_to_start("interrupted")
                self.assertEqual(self.cli("model-status")[0], 1)
                self.assertEqual(self.cli("model-restore", "--resume")[0], 0)
            with self.server() as c:
                found = c.get("/api/model/idf").text
                runs = {r["run_id"] for r in c.get("/api/runs").json()}
            self.assertIn((found, runs), ((A, {old_run}), (B, {old_run, new_run})), f"mixed databases after step {step}")
            outcomes.append((decided, found == A))
        else:
            self.fail("the restore never finished")
        self.assertIn((False, False), outcomes)
        self.assertIn((True, True), outcomes)
        self.assertNotIn((True, False), outcomes)
        self.assertGreater(len(outcomes), 15)


class PendingRestoreCase(RecoveryCase):
    """A pair with model A and one run, live databases with model B and two runs, and a restore that stops on the way."""

    def setUp(self):
        super().setUp()
        self.pair = self.root / "pair"
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            self.first = self.finished_run(c)
            self.cli("model-backup", self.pair, "--with-runs")
            c.post("/api/model/apply", json={"idf": B})
            self.second = self.finished_run(c)
        self.original = self.files()
        self.record = Path(f"{self.path}.restoring")

    def interrupt(self, replaced: int = 0, source: Path | None = None) -> dict[str, Path]:
        """Stop after the decision and this many replacements. Returns the prepared file of each part."""
        real, left = os.replace, [replaced]

        def replace(a, b):
            if ".incoming-" in str(a):
                if not left[0]:
                    raise KeyboardInterrupt
                left[0] -= 1
            return real(a, b)

        with mock.patch.object(recovery.os, "replace", replace), self.assertRaises(KeyboardInterrupt):
            recovery.restore(source or self.pair, self.path, self.run_db, replace=True)
        self.restart_process()
        return {e["role"]: Path(e["incoming"]) for e in json.loads(self.record.read_text(encoding="utf-8"))["files"]}

    def assert_state(self, text: str, runs: set[str]) -> None:
        self.assertFalse(self.record.exists())
        self.assertEqual([p.name for p in self.path.parent.glob("*.incoming-*")], [])
        with self.server() as c:
            self.assertEqual(c.get("/api/model/idf").text, text)
            self.assertEqual({r["run_id"] for r in c.get("/api/runs").json()}, runs)
            self.assertEqual(c.get("/health").status_code, 200)

    def assert_original_files(self) -> None:
        self.assertEqual(self.files(), self.original)
        self.assert_state(B, {self.first, self.second})


class PendingRestoreTests(PendingRestoreCase):
    """Second review, findings 1 and 3: previews that wrote, and a resume that gave up its record too early."""

    def test_previews_and_wrong_options_change_nothing(self):
        for replaced in (0, 1):
            with self.subTest(replaced=replaced):
                self.interrupt(replaced)
                with self.unchanged():
                    for option in ("--resume", "--abort"):
                        code, plan = self.cli("model-restore", option, "--dry-run")
                        self.assertEqual((code, plan["ok"], plan["dry_run"]), (0, True, True))
                        self.assertEqual({f["state"] for f in plan["files"]} - {"done", "pending"}, set())
                        for wrong in (("--replace",), ("--accept-loss",), ("--runs", self.run_db), (self.pair,)):
                            self.assertEqual(self.cli("model-restore", *wrong, option)[0], 1, wrong)
                            self.assertEqual(self.cli("model-restore", *wrong, option, "--dry-run")[0], 1, wrong)
                    self.assertEqual(self.cli("model-restore")[0], 1)
                    self.assertEqual(self.cli("model-restore", self.pair, "--dry-run")[0], 1)
                    self.assertEqual(self.cli("model-restore", self.pair, "--replace")[0], 1)
                    with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                        cli(["model-restore", "--resume", "--abort"])
                    for command in (("history",), ("model-status",), ("model-prune", "--yes"), ("model-backup", self.root / "x"), ("model-init",)):
                        self.assertEqual(self.cli(*command)[0], 1, command)
                self.refuses_to_start("interrupted")
                if replaced:
                    self.assertEqual(self.cli("model-restore", "--resume")[0], 0)
                    self.assert_state(A, {self.first})
                else:
                    self.assertEqual(self.cli("model-restore", "--abort")[0], 0)
                    self.assert_original_files()

    def test_a_missing_damaged_or_exchanged_file_stops_resume_and_abort_goes_back(self):
        damage = {"missing": Path.unlink, "empty": lambda p: p.write_bytes(b""), "truncated": lambda p: p.write_bytes(p.read_bytes()[:5000]),
                  "one byte": lambda p: p.write_bytes(p.read_bytes()[:-1] + b"X"), "exchanged": lambda p: shutil.copy(self.pair / "twin.db", p)}
        for replaced, role in ((0, "models"), (0, "runs"), (1, "runs")):
            for name, harm in damage.items():
                with self.subTest(replaced=replaced, role=role, damage=name):
                    harm(self.interrupt(replaced)[role])
                    with self.unchanged():
                        code, answer = self.cli("model-restore", "--resume")
                        self.assertEqual(code, 1)
                        self.assertIn("--abort", answer["detail"])
                        self.assertEqual(self.cli("model-restore", "--resume", "--dry-run")[1]["ok"], False)
                    self.refuses_to_start("interrupted")
                    self.assertEqual(self.cli("model-restore", "--abort")[0], 0)
                    self.assertEqual(self.files(), self.original)
        self.assert_original_files()
        self.assertEqual(self.cli("model-restore", self.pair, "--replace")[0], 0)
        self.assert_state(A, {self.first})

    def test_a_replaced_file_that_changed_again_is_not_trusted(self):
        self.interrupt(1)
        self.path.write_bytes(b"something else")
        with self.unchanged():
            self.assertEqual(self.cli("model-restore", "--resume")[0], 1)
            code, answer = self.cli("model-restore", "--abort")
            self.assertEqual(code, 1)
            self.assertIn("neither the old nor the new", answer["detail"])

    def test_when_both_copies_are_damaged_nothing_is_touched_and_a_new_place_works(self):
        self.interrupt(1)["runs"].unlink()
        kept = next(self.path.parent.glob("models.db.replaced-*"))
        kept.write_bytes(kept.read_bytes()[:-1] + b"X")
        with self.unchanged():
            for option in ("--resume", "--abort"):
                self.assertEqual(self.cli("model-restore", option)[0], 1)
            self.assertEqual(self.cli("model-restore", self.pair, "--set-aside", "--dry-run")[0], 0)
            self.assertEqual(self.cli("model-restore", self.pair / "models.db", "--set-aside")[0], 1, "it needs both databases")
            self.assertEqual(self.cli("model-restore", kept, "--runs", self.pair / "twin.db", "--set-aside")[0], 1, "not from a file it would move")
        before = self.files()
        code, done = self.cli("model-restore", self.pair, "--set-aside")
        self.assertEqual(code, 0, done)
        folder = Path(done["set_aside"][0])
        moved = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir() if p.stat().st_size and not p.name.endswith("-shm")}
        self.assertEqual(moved, before, "every file is still there")
        self.assert_state(A, {self.first})
        self.assertEqual(self.cli("model-restore", self.pair, "--set-aside")[0], 1, "only for an interrupted restore")

    def test_setting_aside_leaves_other_files_and_folders_alone(self):
        folder = self.path.parent / "models.db-backups"
        shutil.copytree(self.pair, folder / "p1")
        (self.path.parent / "models.db.notes").write_text("mine", encoding="utf-8")
        self.interrupt()
        code, answer = self.cli("model-restore", folder / "p1", "--set-aside")
        self.assertEqual(code, 0, answer)
        self.assertTrue((folder / "p1" / "manifest.json").exists() and (self.path.parent / "models.db.notes").exists())
        self.assert_state(A, {self.first})

    def test_setting_aside_with_one_name_inside_the_other(self):
        place = self.root / "names"
        place.mkdir()
        with mock.patch.dict(os.environ, TWIN_MODEL_DB=str(place / "twin"), TWIN_DB=str(place / "twin.db")):
            self.path, self.run_db, self.record = place / "twin", place / "twin.db", place / "twin.restoring"
            self.assertEqual(self.cli("model-restore", self.pair)[0], 0)
            self.interrupt()
            self.assertEqual(self.cli("model-restore", self.pair, "--set-aside")[0], 0)
            self.assert_state(A, {self.first})

    def test_setting_aside_in_two_folders_that_stops_half_way_continues_in_the_same_place(self):
        runs = self.root / "runs"
        runs.mkdir()
        shutil.move(self.run_db, runs / "twin.db")
        with mock.patch.dict(os.environ, TWIN_DB=str(runs / "twin.db")):
            self.run_db = runs / "twin.db"
            self.interrupt()
            with mock.patch.dict(os.environ, TWIN_DB=str(self.root / "another.db")):
                self.assertEqual(self.cli("model-restore", self.pair, "--set-aside")[0], 1, "not the run database of the record")
            real, left = os.replace, [4]

            def replace(a, b):
                left[0] -= 1
                if not left[0]:
                    raise OSError(5, "Input/output error")
                return real(a, b)

            with mock.patch.object(recovery.os, "replace", replace):
                self.assertEqual(self.cli("model-restore", self.pair, "--set-aside")[0], 1)
            self.refuses_to_start("interrupted")
            answer = self.cli("model-restore", self.pair, "--set-aside")[1]
            self.assertEqual(len(answer["set_aside"]), 2)
            self.assertEqual(len(list(self.path.parent.glob("set-aside-*"))), 1)
            found = {p.name for folder in answer["set_aside"] for p in Path(folder).iterdir()}
            self.assertLessEqual({"models.db", "twin.db", "models.db.restoring"}, found)
            self.assert_state(A, {self.first})

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, "file rights do not stop this user")
    def test_a_mark_that_this_user_can_not_write_does_not_block_abort(self):
        self.interrupt()
        Path(f"{self.run_db}.restoring").chmod(0o444)
        self.assertEqual(self.cli("model-restore", "--abort")[0], 0)
        self.assert_original_files()

    def test_setting_aside_killed_at_any_file_operation_never_opens_an_empty_place(self):
        self.interrupt(1)["runs"].unlink()
        start = self.root / "start"
        shutil.copytree(self.path.parent, start)
        code = KILL_CODE + """
recovery.restore(*map(pathlib.Path, sys.argv[3:6]), set_aside=True)
"""
        for step in range(1, 100):
            shutil.rmtree(self.path.parent)
            shutil.copytree(start, self.path.parent)
            done = subprocess.run([sys.executable, "-c", code, str(APP), str(step), str(self.pair), str(self.path), str(self.run_db)], capture_output=True, text=True, timeout=60)
            if done.returncode == 0:
                break
            self.assertEqual(done.returncode, 9, done.stderr)
            with self.subTest(step=step):
                if self.record.exists():
                    self.refuses_to_start("interrupted")
                    if self.cli("model-restore", "--resume")[0]:
                        self.assertEqual(self.cli("model-restore", self.pair, "--set-aside")[0], 0)
                self.assert_state(A, {self.first})
        self.assertGreater(step, 15)

    def test_no_original_is_replaced_while_its_safety_copy_is_damaged(self):
        for name, harm in {"missing": Path.unlink, "damaged": lambda p: p.write_bytes(p.read_bytes()[:-1] + b"X")}.items():
            for which in ("models.db", "twin.db"):
                with self.subTest(copy=which, harm=name):
                    self.interrupt()
                    harm(next(self.path.parent.glob(f"{which}.replaced-*")))
                    with self.unchanged():
                        self.assertEqual(self.cli("model-restore", "--resume", "--dry-run")[1]["ok"], False)
                        self.assertIn("safety copy", self.cli("model-restore", "--resume")[1]["detail"])
                    self.assertEqual(self.cli("model-restore", "--abort")[0], 0)
                    self.assertEqual(self.files(), self.original)

    def test_something_written_after_the_interruption_is_not_lost(self):
        """An older image does not know the record and could open the run database."""
        code = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1]); db.execute("PRAGMA journal_mode=WAL")
db.execute("INSERT INTO meta VALUES ('later', 'work')"); db.commit(); os._exit(0)
"""
        for replaced in (0, 1):
            with self.subTest(replaced=replaced):
                self.interrupt(replaced)
                subprocess.run([sys.executable, "-c", code, str(self.run_db)], check=True, timeout=30)
                with self.unchanged():
                    for option in ("--resume", "--abort"):
                        answer = self.cli("model-restore", option)
                        self.assertEqual(answer[0], 1)
                        self.assertIn("something changed it", answer[1]["detail"])
                folder = Path(self.cli("model-restore", self.pair, "--set-aside")[1]["set_aside"][0])
                with contextlib.closing(sqlite3.connect(folder / "twin.db")) as db:
                    self.assertEqual(db.execute("SELECT value FROM meta WHERE key = 'later'").fetchone(), ("work",))
                for path in self.path.parent.iterdir():  # back to the state of setUp for the next round
                    shutil.rmtree(path) if path.is_dir() else path.unlink()
                self.assertEqual(self.cli("model-restore", self.pair)[0], 0)
                with self.server():
                    pass

    def test_another_server_can_not_use_a_run_database_that_is_being_replaced(self):
        other = ModelStore.create(self.root / "other.db", HOUSE)
        self.interrupt()
        with mock.patch.dict(os.environ, TWIN_MODEL_DB=str(other.path)), self.unchanged():
            self.refuses_to_start("interrupted restore of")
            self.assertEqual(self.cli("model-restore", self.pair, "--replace")[0], 1)
        self.assertEqual(self.cli("model-restore", "--abort")[0], 0)
        self.assert_original_files()
        # A mark that a crash left behind blocks nobody.
        Path(f"{self.run_db}.restoring").write_text(f"{other.path}\n", encoding="utf-8")
        with self.server() as c:
            self.assertEqual(c.get("/health").status_code, 200)

    def test_an_unreadable_record_blocks_everything(self):
        self.interrupt()
        good = json.loads(self.record.read_text(encoding="utf-8"))
        other = json.loads(json.dumps(good))
        other["files"][0]["target"] = str(self.root / "other.db")
        for text in ("", "{", "[]", json.dumps({**good, "format": 1}), json.dumps({**good, "files": [["a", "b"]]}), json.dumps(other)):
            self.record.write_text(text, encoding="utf-8")
            with self.unchanged():
                for option in ("--resume", "--abort"):
                    self.assertEqual(self.cli("model-restore", option)[0], 1, text[:40])
            self.refuses_to_start("interrupted")

    def test_resume_from_another_folder_does_not_touch_a_file_of_the_same_name(self):
        """TWIN_DB is a relative path here, as in a shell session."""
        def run(folder: Path, *args) -> int:
            env = {**os.environ, "TWIN_DB": "twin.db", "PYTHONPATH": str(APP)}
            return subprocess.run([sys.executable, "-m", "twin_server.cli", "model-restore", *map(str, args)], cwd=folder, env=env, capture_output=True, timeout=60).returncode

        self.interrupt(1)
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        shutil.copy(self.pair / "twin.db", elsewhere / "twin.db")
        before = (elsewhere / "twin.db").read_bytes()
        with self.unchanged():
            for args in (("--resume",), ("--abort",), ("--resume", "--dry-run")):
                self.assertEqual(run(elsewhere, *args), 1)
        self.assertEqual((elsewhere / "twin.db").read_bytes(), before)
        self.assertEqual(run(self.path.parent, "--resume"), 0)
        self.assert_state(A, {self.first})

    def test_ctrl_c_right_after_the_decision_keeps_the_old_files(self):
        real = os.replace

        def replace(a, b):
            real(a, b)
            if str(b) == str(self.record):
                raise KeyboardInterrupt

        with mock.patch.object(recovery.os, "replace", replace), self.assertRaises(KeyboardInterrupt):
            recovery.restore(self.pair, self.path, self.run_db, replace=True)
        self.assertEqual(len(list(self.path.parent.glob("*.replaced-*"))), 2)
        self.assertEqual(self.cli("model-restore", "--abort")[0], 0)
        self.assert_original_files()

    def test_a_file_that_can_not_be_replaced_is_put_back(self):
        """For example a database that is mounted into a container as a single file."""
        real = os.replace

        def replace(a, b):
            if str(b) == str(self.run_db):
                raise OSError(16, "Device or resource busy")
            return real(a, b)

        with mock.patch.object(recovery.os, "replace", replace):
            code, answer = self.cli("model-restore", self.pair, "--replace")
        self.assertEqual(code, 1)
        self.assertIn("busy", answer["detail"])
        self.refuses_to_start("interrupted")
        self.assertEqual(self.cli("model-restore", "--abort")[0], 0)
        self.assert_original_files()

    def test_a_folder_in_the_place_of_a_database_is_refused_before_anything_is_decided(self):
        for path in (self.path, self.run_db):
            kept = path.read_bytes()
            path.unlink()
            path.mkdir()
            for option in ("--dry-run", "--replace"):
                self.assertEqual(self.cli("model-restore", self.pair, option)[0], 1)
            self.assertFalse(self.record.exists())
            path.rmdir()
            path.write_bytes(kept)
        self.assert_original_files()

    def test_a_restore_never_deletes_its_own_source(self):
        for name in ("models.db.incoming-saved", "models.db.incoming-20260101T000000000000Z"):
            source = self.path.with_name(name)
            shutil.copy(self.pair / "models.db", source)
            self.assertEqual(self.cli("model-restore", source, "--runs", self.pair / "twin.db", "--replace")[0], 0)
            self.assertEqual(source.read_bytes(), (self.pair / "models.db").read_bytes())
            source.unlink()
        self.assert_state(A, {self.first})

    def test_a_disk_that_fills_before_the_decision_leaves_nothing_behind(self):
        with mock.patch.object(recovery.shutil, "copy2", side_effect=OSError(28, "No space left on device")):
            self.assertEqual(self.cli("model-restore", self.pair, "--replace")[0], 1)
        self.assert_original_files()

    def test_damaged_originals_and_an_open_transaction_come_back_byte_for_byte(self):
        self.path.write_bytes(b"damaged")
        Path(f"{self.path}-journal").write_bytes(b"journal of the damaged file")
        Path(f"{self.run_db}-wal").write_bytes(b"log of the run database")
        before = self.files()
        for replaced in (0, 1):
            self.interrupt(replaced)
            self.assertEqual(self.cli("model-restore", "--abort")[0], 0)
            self.assertEqual(self.files(), before)
        self.interrupt(1)
        self.assertEqual(self.cli("model-restore", "--resume")[0], 0)
        self.assert_state(A, {self.first})

    def test_abort_in_a_place_that_was_empty_leaves_it_empty(self):
        self.use(self.root / "empty")
        self.run_db, self.record = Path(os.environ["TWIN_DB"]), Path(f"{self.path}.restoring")
        self.interrupt(1)
        self.assertEqual(self.cli("model-restore", "--abort")[0], 0)
        self.assertEqual(self.files(), {})

    def test_a_restore_of_the_models_only_is_checked_against_the_runs_as_well(self):
        with self.server() as c:
            c.get("/health")
            self.cli("model-backup", self.root / "models only.db")
        self.original = self.files()
        self.interrupt(source=self.root / "models only.db")
        kept = self.run_db.read_bytes()
        self.run_db.write_bytes(b"")
        self.assertEqual(self.cli("model-restore", "--resume")[0], 1)
        self.assertTrue(self.record.exists())
        self.run_db.write_bytes(kept)
        self.assertEqual(self.cli("model-restore", "--resume")[0], 0)
        self.assert_state(B, {self.first, self.second})

    def test_resume_and_abort_killed_at_any_file_operation_can_be_repeated(self):
        code = KILL_CODE + """
getattr(recovery, sys.argv[3])(*map(pathlib.Path, sys.argv[4:6]))
"""
        for replaced, first in ((0, "resume"), (1, "resume"), (0, "abort"), (1, "abort")):
            self.interrupt(replaced)
            start = self.root / f"start-{replaced}-{first}"
            shutil.copytree(self.path.parent, start)
            for step in range(1, 100):
                shutil.rmtree(self.path.parent)
                shutil.copytree(start, self.path.parent)
                done = subprocess.run([sys.executable, "-c", code, str(APP), str(step), first, str(self.path), str(self.run_db)], capture_output=True, text=True, timeout=60)
                if done.returncode == 0:
                    break
                self.assertEqual(done.returncode, 9, done.stderr)
                with self.subTest(replaced=replaced, command=first, step=step):
                    if self.record.exists():
                        self.refuses_to_start("interrupted")
                        # Either command may follow. After the way back has begun, both continue it.
                        begun = json.loads(self.record.read_text(encoding="utf-8"))["purpose"]
                        after = "--abort" if step % 2 else "--resume"
                        self.assertEqual(self.cli("model-restore", after)[0], 0)
                        old = begun == "undo" or after == "--abort"
                    else:
                        old = self.files().get("models.db") == self.original["models.db"]
                    if old:
                        self.assert_original_files()
                    else:
                        self.assert_state(A, {self.first})
            else:
                self.fail("never finished")
            self.assertGreater(step, 5)
            shutil.rmtree(self.path.parent)
            shutil.copytree(self.root / "start-0-resume", self.path.parent)
            self.assertEqual(self.cli("model-restore", "--abort")[0], 0)


class RunInputTests(PendingRestoreCase):
    """Second review, finding 2: a wrong or empty file was accepted as an empty run history."""

    def wrong_files(self) -> dict[str, Path]:
        out = {"the model backup": self.pair / "models.db", "the live run database": self.run_db, "the live model store": self.path}
        good = (self.pair / "twin.db").read_bytes()

        def make(name: str, data: bytes = good, *sql: str) -> None:
            out[name] = self.root / f"wrong {len(out)}.db"
            out[name].write_bytes(data)
            if sql:
                with contextlib.closing(sqlite3.connect(out[name], isolation_level=None)) as db:
                    for statement in sql:
                        db.execute(statement)

        make("an empty file", b"")
        make("not a database", b"text" * 2000)
        make("half a file", good[: len(good) // 2])
        make("a database without tables", b"", "PRAGMA user_version=1")
        make("another database", b"", "CREATE TABLE runs (id INTEGER)")
        make("no samples", good, "DROP TABLE samples")
        make("a record that is not an object", good, "UPDATE runs SET doc = '[]'")
        make("a record without text", good, "UPDATE runs SET doc = NULL")
        make("a record of another run", good, "UPDATE runs SET run_id = 'other'")
        make("runs of another store", good, "UPDATE meta SET value = 'other'")
        make("a damaged page", good[:4096] + b"\xff" * 4096 + good[8192:])
        out["a missing file"] = self.root / "none.db"
        return out

    def test_a_file_that_is_not_the_matching_run_database_is_refused(self):
        for name, path in self.wrong_files().items():
            with self.subTest(name), self.unchanged():
                self.assertEqual(self.cli("model-restore", self.pair / "models.db", "--runs", path, "--dry-run")[0], 1)
                self.assertEqual(self.cli("model-restore", self.pair / "models.db", "--runs", path, "--replace")[0], 1)
                self.assertEqual(self.cli("model-restore", self.pair / "models.db", "--runs", path, "--replace", "--accept-loss")[0], 1)
        self.assert_original_files()

    def test_the_same_files_are_refused_inside_a_pair_with_a_matching_manifest(self):
        for i, (name, path) in enumerate(self.wrong_files().items()):
            if not path.exists() or name.startswith("the live"):
                continue
            folder = self.root / f"pair {i}"
            shutil.copytree(self.pair, folder)
            shutil.copy(path, folder / "twin.db")
            manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            manifest["sha256"]["twin.db"] = hashlib.sha256(path.read_bytes()).hexdigest()
            (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.subTest(name), self.unchanged():
                self.assertEqual(self.cli("model-restore", folder, "--dry-run")[0], 1)
                self.assertEqual(self.cli("model-restore", folder, "--replace")[0], 1)

    def test_a_damaged_live_run_database_blocks_a_restore_of_the_models_only(self):
        for data in (b"", b"text" * 2000):
            self.run_db.write_bytes(data)
            with self.unchanged():
                self.assertEqual(self.cli("model-restore", self.pair / "models.db", "--replace")[0], 1)
                self.assertEqual(self.cli("model-status")[0], 1)
                self.assertEqual(self.cli("model-backup", self.root / "bad", "--with-runs")[0], 1)
        self.assertFalse((self.root / "bad").exists())

    def test_no_file_plays_two_parts(self):
        link = self.root / "link.db"
        (os.link if os.name == "nt" else os.symlink)(self.run_db, link)  # a symbolic link needs extra rights on Windows
        for source, runs in ((self.path, None), (self.path, self.pair / "twin.db"), (self.pair / "models.db", link), (self.pair / "models.db", self.pair / "models.db")):
            with self.subTest(source=source.name, runs=runs), self.unchanged():
                extra = ("--runs", runs) if runs else ()
                self.assertEqual(self.cli("model-restore", source, *extra, "--replace")[0], 1)
        with mock.patch.dict(os.environ, TWIN_DB=str(self.path)):
            self.refuses_to_start("same file")

    def test_a_valid_history_without_runs_is_restored(self):
        self.use(self.root / "quiet")
        self.run_db = Path(os.environ["TWIN_DB"])
        with self.server():
            self.assertEqual(self.cli("model-backup", self.root / "quiet pair", "--with-runs")[1]["backup"]["runs"], 0)
        self.assertEqual(self.cli("model-restore", self.root / "quiet pair", "--replace")[0], 0)
        self.record = Path(f"{self.path}.restoring")
        self.assert_state(HOUSE, set())


class RunDatabaseTests(RecoveryCase):
    """Found while reviewing the recovery code again."""

    def test_a_run_database_that_lost_its_content_is_not_a_new_one(self):
        with self.server() as c:
            self.finished_run(c)
            self.cli("model-backup", self.root / "pair", "--with-runs")
        self.run_db.write_bytes(b"")
        self.refuses_to_start("is empty")
        self.assertEqual(self.cli("model-restore", self.root / "pair", "--replace")[0], 0)
        with self.server() as c:
            self.assertEqual(len(c.get("/api/runs").json()), 1)
        for lost in (b"", None):
            self.run_db.unlink() if lost is None else self.run_db.write_bytes(lost)
            self.refuses_to_start("is missing" if lost is None else "is empty")
            self.assertEqual(self.cli("model-status")[0], 1)
        self.assertEqual(self.cli("model-init", "--discard-runs")[0], 0)
        with self.server() as c:
            self.assertEqual(c.get("/api/runs").json(), [])

    def test_discarding_runs_keeps_every_part_of_them(self):
        """A run that a killed server committed can be in the -wal file only."""
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            run = self.finished_run(c)
        code = """
import json, os, sqlite3, sys
db = sqlite3.connect(sys.argv[1]); db.execute("PRAGMA journal_mode=WAL"); db.execute("PRAGMA wal_autocheckpoint=0")
db.execute("INSERT INTO runs VALUES ('late', '2099', 'stopped', ?)", (json.dumps({"run_id": "late", "created_at": "2099", "status": "stopped", "version": 0}),))
db.commit(); os._exit(0)
"""
        subprocess.run([sys.executable, "-c", code, str(self.run_db)], check=True, timeout=30)
        elsewhere = self.root / "moved by hand.db"
        shutil.move(self.run_db, elsewhere)
        self.refuses_to_start("twin.db-wal is still there")
        shutil.move(elsewhere, self.run_db)
        code, answer = self.cli("model-init", "--discard-runs")
        self.assertEqual(code, 0, answer)
        kept = Path(answer["earlier_runs_kept_in"][0]) / "twin.db"
        self.assertEqual(read_run_links(kept).run_ids(), {run, "late"})
        with self.server() as c:
            self.assertEqual((c.get("/api/runs").json(), c.get("/api/model/idf").text), ([], A))

    def test_discarding_runs_of_a_file_without_tables(self):
        with self.server() as c:
            self.finished_run(c)
        self.run_db.unlink()
        with contextlib.closing(sqlite3.connect(self.run_db)) as db:
            db.execute("PRAGMA journal_mode=WAL")
        self.refuses_to_start("--discard-runs")
        self.assertEqual(self.cli("model-init", "--discard-runs")[0], 0)
        with self.server() as c:
            self.assertEqual(c.get("/api/runs").json(), [])

    def test_a_left_over_journal_is_not_applied_to_a_new_store(self):
        Path(f"{self.path}-journal").write_bytes(b"work of a lost store")
        self.refuses_to_start("models.db-journal is still there")

    def test_a_restore_of_the_models_does_not_hide_that_the_runs_are_gone(self):
        with self.server() as c:
            self.finished_run(c)
            self.cli("model-backup", self.root / "models.db")
        self.run_db.unlink()
        with self.unchanged():
            code, answer = self.cli("model-restore", self.root / "models.db", "--replace")
            self.assertEqual(code, 1)
            self.assertIn("--discard-runs", answer["detail"])

    def test_a_pair_from_a_run_database_of_an_older_version_can_be_restored(self):
        with self.server() as c:
            run = self.finished_run(c)
        with contextlib.closing(sqlite3.connect(self.run_db)) as db:
            db.execute("DROP TABLE meta")
            db.commit()
        self.assertEqual(self.cli("model-backup", self.root / "pair", "--with-runs")[0], 0)
        self.assertEqual(self.cli("model-restore", self.root / "pair", "--replace")[0], 0)
        with self.server() as c:
            self.assertEqual(c.get(f"/api/runs/{run}").status_code, 200)

    def test_a_killed_model_writer_blocks_neither_backup_nor_undo(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            self.finished_run(c)
            self.cli("model-backup", self.root / "pair", "--with-runs")
        code = f"""
import os, sys
sys.path.insert(0, {str(APP)!r})
from twin_server.model_store import ModelStore
with ModelStore({str(self.path)!r})._open(write=True) as db:
    db.execute("PRAGMA cache_size=1")
    db.execute("INSERT INTO objects VALUES ('x', zeroblob(3000000))")
    os._exit(9)
"""
        def kill_writer():
            self.assertEqual(subprocess.run([sys.executable, "-c", code], timeout=30).returncode, 9)
            self.assertTrue(Path(f"{self.path}-journal").stat().st_size)

        kill_writer()
        self.assertEqual(self.cli("model-backup", self.root / "after a kill.db")[0], 0)
        kill_writer()
        models, runs = self.cli("model-restore", self.root / "pair", "--replace")[1]["previous_kept_as"]
        self.assertTrue(Path(f"{models}-journal").exists())
        code, answer = self.cli("model-restore", models, "--runs", runs, "--replace")
        self.assertEqual(code, 0, answer)
        self.assertEqual(ws.current_idf(), A)

    def test_a_model_that_came_back_is_protected_again(self):
        with self.server() as c:
            self.cli("model-backup", self.root / "old.db")
            c.post("/api/model/apply", json={"idf": A})
            run = self.finished_run(c)
            self.cli("model-backup", self.root / "new.db")
        self.assertEqual(self.cli("model-restore", self.root / "old.db", "--replace", "--accept-loss")[0], 0)
        with self.server() as c:  # the same text published again counts as well
            c.post("/api/model/apply", json={"idf": A})
            c.post("/api/model/apply", json={"idf": B})
        self.assertEqual(self.cli("model-prune", "--keep", 1, "--yes")[1]["removed"], [])
        self.assertEqual(self.cli("model-restore", self.root / "new.db", "--replace")[0], 0)
        with self.server() as c:
            self.assertNotIn("model_missing", c.get(f"/api/runs/{run}").json())
            self.assertEqual(ModelStore(self.path).verify()["pinned_runs"], 1)

    def test_models_restored_without_runs_start_clean_also_after_a_killed_first_start(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            self.finished_run(c)
            self.cli("model-backup", self.root / "models.db")
        self.use(self.root / "new place")
        self.assertEqual(self.cli("model-restore", self.root / "models.db")[0], 0)
        Path(os.environ["TWIN_DB"]).write_bytes(b"")
        with self.server() as c:
            self.assertEqual((c.get("/api/model/idf").text, c.get("/api/runs").json()), (A, []))

    def test_runs_in_memory_leave_no_pins(self):
        os.environ.pop("TWIN_DB")
        with self.server() as c:
            self.finished_run(c)
            self.assertEqual(ModelStore(self.path).verify()["pinned_runs"], 1)
        self.assertEqual(ModelStore(self.path).verify()["pinned_runs"], 0)

    def test_an_interrupted_first_start_is_repeated(self):
        self.run_db.write_bytes(b"")
        with self.server() as c:
            self.finished_run(c)

    def test_a_second_server_can_not_take_over_the_runs(self):
        with self.server() as c:
            run = c.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
            self.restart_process()
            with self.assertRaisesRegex(StoreError, "another server"):
                create_app(FirstOrderLagAdapter())
            with mock.patch.dict(os.environ, TWIN_MODEL_DB=str(self.root / "elsewhere.db")), self.assertRaisesRegex(StoreError, "another server"):
                create_app(FirstOrderLagAdapter())
            self.assertEqual(c.get(f"/api/runs/{run}").json()["status"], "ready")
            self.assertEqual(self.cli("model-backup", self.root / "pair", "--with-runs")[0], 0)
            self.assertEqual(self.cli("model-status")[0], 0)

    @unittest.skipIf(os.name == "nt", "links need extra rights on Windows")
    def test_a_link_to_the_store_leads_to_the_same_lock(self):
        with self.server():
            self.cli("model-backup", self.root / "pair", "--with-runs")
            link = self.root / "link.db"
            os.symlink(self.path, link)
            with mock.patch.dict(os.environ, TWIN_MODEL_DB=str(link)):
                self.assertIn("stop the server", self.cli("model-restore", self.root / "pair", "--replace")[1]["detail"])

    def test_a_candidate_from_before_a_restore_must_be_staged_again(self):
        with self.server() as c:
            candidate = c.post("/api/model/candidates", json={"idf": A}).json()["id"]
            self.cli("model-backup", self.root / "pair", "--with-runs")
        self.assertEqual(self.cli("model-restore", self.root / "pair", "--replace")[0], 0)
        with self.server() as c:
            self.assertEqual(c.post(f"/api/model/candidates/{candidate}/publish").status_code, 412)
            text = c.get(f"/api/model/candidates/{candidate}/idf").text
            again = c.post("/api/model/candidates", json={"idf": text}).json()["id"]
            self.assertEqual(c.post(f"/api/model/candidates/{again}/publish").json()["sha256"], digest(A))


class StoreIdentityTests(RecoveryCase):
    """Review finding 2: another valid store was adopted without a word."""

    def test_an_unrelated_store_is_refused_until_it_is_accepted(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            run = self.finished_run(c)
        other = ModelStore.create(self.root / "other.db", HOUSE)
        kept = self.path.read_bytes()
        shutil.copy(other.path, self.path)
        self.refuses_to_start("belongs to model store")
        for command in (("history",), ("revert", "baseline"), ("model-prune", "--yes")):
            self.restart_process()
            with self.unchanged():
                self.assertEqual(self.cli(*command)[0], 1, command)
        self.path.write_bytes(kept)
        with self.server() as c:
            self.assertEqual(c.get("/api/model/idf").text, A)
        with self.unchanged():
            self.assertEqual(self.cli("model-restore", other.path, "--replace")[0], 1)
        self.assertEqual(self.cli("model-restore", other.path, "--replace", "--accept-loss")[0], 0)
        with self.server() as c:
            self.assertTrue(c.get(f"/api/runs/{run}").json()["model_missing"])
            self.assertEqual(c.get("/api/model/idf").text, HOUSE)

    def test_an_empty_unrelated_store_without_any_run_is_refused_too(self):
        with self.server():
            pass
        shutil.copy(ModelStore.create(self.root / "other.db", HOUSE).path, self.path)
        self.refuses_to_start("belongs to model store")

    def test_a_repository_given_to_the_app_is_checked_as_well(self):
        os.environ.pop("TWIN_DB")
        repo = SqliteRepository()
        repo.bind_model_store("another store")
        with self.assertRaisesRegex(StoreError, "belongs to model store"):
            create_app(FirstOrderLagAdapter(), repo)

    def test_a_link_is_never_overwritten(self):
        repo = SqliteRepository()
        self.addCleanup(repo.close)
        repo.bind_model_store("one")
        repo.bind_model_store("one")
        with self.assertRaises(StoreError):
            repo.bind_model_store("two")
        self.assertEqual(repo.run_links().store_id, "one")

    def test_a_store_exchanged_under_a_running_server_is_noticed(self):
        with self.server() as c:
            shutil.copy(ModelStore.create(self.root / "other.db", HOUSE).path, self.path)
            self.assertEqual(c.get("/health").status_code, 503)
            self.assertEqual(c.post("/api/model/apply", json={"idf": A}).status_code, 503)

    def test_a_backup_file_copied_into_place_by_hand_is_refused(self):
        with self.server():
            self.cli("model-backup", self.root / "copy.db")
        shutil.copy(self.root / "copy.db", self.path)
        self.refuses_to_start("backup copy")

    def test_discarding_a_lost_store_marks_the_runs(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            run = self.finished_run(c)
            c.post("/api/model/revert", json={"version_id": "baseline"})
            scored_run = self.finished_run(c)
        self.path.unlink()
        self.assertEqual(self.cli("model-init", "--discard-missing")[0], 0)
        with self.server() as c:
            self.assertTrue(c.get(f"/api/runs/{run}").json()["model_missing"])
            self.assertNotIn("model_missing", c.get(f"/api/runs/{scored_run}").json())


class StoredCopyTests(RecoveryCase):
    """Review finding 3: a damaged inactive copy could become active."""

    def test_a_damaged_inactive_copy_is_never_published(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            c.post("/api/model/apply", json={"idf": B})
            run = c.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
            before = c.get("/api/model/history").json()
            self.path.write_bytes(self.path.read_bytes().replace(b"! edit A", b"! edit Z"))
            for path, body in (("apply", {"idf": A}), ("candidates", {"idf": A}), ("revert", {"version_id": digest(A)[:12]})):
                self.assertEqual(c.post(f"/api/model/{path}", json=body).status_code, 503, path)
            self.assertEqual(c.get("/health").status_code, 200)
            self.assertEqual(c.get("/api/model/history").json(), before)
            self.assertEqual(c.get("/api/model/candidates").json()["candidates"], [])
            self.assertEqual(c.post(f"/api/runs/{run}/advance", json={"wait": True}).status_code, 200)

    def test_an_intact_copy_is_reused(self):
        with self.server() as c:
            for text in (A, B, A):
                self.assertTrue(c.post("/api/model/apply", json={"idf": text}).json()["applied"])
            self.assertEqual(ModelStore(self.path).verify()["versions"], 3)


class TokenTests(RecoveryCase):
    """Review finding 4: a restore made old concurrency tokens valid again."""

    def test_no_token_from_before_a_restore_fits_afterwards(self):
        tokens = []
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            tokens.append(c.get("/api/model/history").json()["active_token"])
            self.cli("model-backup", self.root / "copy.db")
            tokens.append(c.post("/api/model/apply", json={"idf": B}).json()["token"])
        self.assertEqual(self.cli("model-restore", self.root / "copy.db", "--replace")[0], 0)
        with self.server() as c:
            answer = c.post("/api/model/apply", json={"idf": C}).json()
            self.assertEqual(answer["revision"], 3)  # the number is used again, the token is not
            before = c.get("/api/model/history").json()
            for stale in (*tokens, "3", "2", ""):
                headers = {"If-Match-Version": stale}
                self.assertEqual(c.post("/api/model/apply", json={"idf": B}, headers=headers).status_code, 412, stale)
                self.assertEqual(c.post("/api/model/revert", json={"version_id": "baseline"}, headers=headers).status_code, 412, stale)
                self.assertEqual(c.post("/api/model/candidates", json={"idf": B}, headers=headers).status_code, 412, stale)
            self.assertEqual(c.get("/api/model/history").json(), before)
            self.assertEqual(c.get("/health").json()["active_token"], answer["token"])
            self.assertEqual(c.post("/api/model/apply", json={"idf": B}, headers={"If-Match-Version": answer["token"]}).status_code, 200)

    def test_the_command_line_uses_the_same_token(self):
        ws.ensure_baseline()
        file = self.root / "edit.idf"
        file.write_text(A, encoding="utf-8")
        token = self.cli("history")[1]["active_token"]
        self.assertEqual(self.cli("apply-idf", file, "--if-version", "1")[0], 1)
        self.assertEqual(self.cli("apply-idf", file, "--if-version", "")[0], 1)
        self.assertEqual(self.cli("apply-idf", file, "--if-version", token)[0], 0)
        self.assertEqual(self.cli("reset-model", "--if-version", token)[0], 1)


class PublicationAndRunsTests(RecoveryCase):
    """Review finding 5: an edit could stop a run that already used the new model."""

    def publish(self, c, how: str):
        if how == "apply":
            return c.post("/api/model/apply", json={"idf": A})
        if how == "revert":
            return c.post("/api/model/revert", json={"version_id": digest(A)[:12]})
        return c.post(f"/api/model/candidates/{self.candidate}/publish")

    def test_only_runs_from_before_the_edit_are_stopped(self):
        for how, name in (("apply", "publish"), ("revert", "revert"), ("candidate", "publish_candidate")):
            with self.subTest(how):
                self.use(self.root / how)
                with self.server() as c:
                    if how == "revert":
                        c.post("/api/model/apply", json={"idf": A})
                        c.post("/api/model/apply", json={"idf": B})
                    if how == "candidate":
                        self.candidate = c.post("/api/model/candidates", json={"idf": A}).json()["id"]
                    old = c.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
                    committed, resume, asked = threading.Event(), threading.Event(), threading.Event()
                    real, pin = getattr(ModelStore, name), ModelStore.pin_active

                    def paused(store, *args, **kwargs):
                        result = real(store, *args, **kwargs)
                        committed.set()
                        self.assertTrue(resume.wait(10))
                        return result

                    with mock.patch.object(ModelStore, name, paused), ThreadPoolExecutor(2) as pool:
                        edit = pool.submit(self.publish, c, how)
                        self.assertTrue(committed.wait(10))

                        def new_run():
                            asked.set()
                            return c.post("/api/runs", json={"clock_mode": "external"}).json()

                        run = pool.submit(new_run)
                        self.assertTrue(asked.wait(10))
                        with self.assertRaises(FutureTimeout):  # it waits for the edit instead of slipping in between
                            run.result(0.3)
                        resume.set()
                        answer, new = edit.result(20).json(), run.result(20)
                    self.assertEqual((new["model_sha256"], answer["stopped_runs"]), (digest(A), [old]))
                    self.assertFalse(c.get(f"/api/runs/{new['run_id']}").json()["status"] == "stopped")

    def test_a_run_between_its_pin_and_its_registration_is_not_missed(self):
        with self.server() as c:
            pinned, resume = threading.Event(), threading.Event()
            real = ModelStore.pin_active

            def paused(store, run_id):
                result = real(store, run_id)
                pinned.set()
                self.assertTrue(resume.wait(10))
                return result

            with mock.patch.object(ModelStore, "pin_active", paused), ThreadPoolExecutor(2) as pool:
                run = pool.submit(c.post, "/api/runs", json={"clock_mode": "external"})
                self.assertTrue(pinned.wait(10))
                edit = pool.submit(self.publish, c, "apply")
                with self.assertRaises(FutureTimeout):
                    edit.result(0.3)
                resume.set()
                run_id, answer = run.result(20).json()["run_id"], edit.result(20).json()
            self.assertEqual(answer["stopped_runs"], [run_id])

    def test_an_unchanged_model_stops_nothing(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            run = c.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
            for answer in (self.publish(c, "apply").json(), self.publish(c, "revert").json()):
                self.assertEqual((answer["applied"], answer["stopped_runs"]), (False, []))
            self.assertEqual(c.post(f"/api/runs/{run}/advance", json={"wait": True}).status_code, 200)
            self.assertEqual(c.post("/api/runs/reset").json()["stopped"], [run])

    def test_a_run_that_does_not_stop_in_time_is_not_called_stopped(self):
        release = threading.Event()

        class Slow(FirstOrderLagAdapter):
            def stop(self, state):
                release.wait(10)
                super().stop(state)

        self.restart_process()
        with TestClient(create_app(Slow(), stop_wait_s=0.2)) as c:
            try:
                run = c.post("/api/runs", json={"clock_mode": "external"}).json()["run_id"]
                answer = self.publish(c, "apply").json()
                self.assertEqual((answer["applied"], answer["stopped_runs"], answer["still_stopping"]), (True, [], [run]))
            finally:
                release.set()


class PublicationRecordTests(RecoveryCase):
    """Review finding 6: a publication with a wrong version id passed the check."""

    def insert(self, path: Path, version_id: str, sha: str) -> None:
        with contextlib.closing(sqlite3.connect(path)) as db:
            db.execute("INSERT INTO publications (version_id, sha256, published_at, action, note) VALUES (?, ?, '2020', 'apply', '')", (version_id, sha))
            db.commit()

    def test_malformed_records_are_refused_in_the_store_and_in_a_backup(self):
        with self.server() as c:
            c.post("/api/model/apply", json={"idf": A})
            self.cli("model-backup", self.root / "copy.db")
        good, sha = self.path.read_bytes(), digest(A)
        for vid, content in (("bad-id", sha), (digest(B)[:12], sha), (sha[:12].upper(), sha), ("not-hex-1234", "not-hex-1234" + "0" * 52), (digest(C)[:12], digest(C))):
            with self.subTest(vid):
                self.path.write_bytes(good)
                self.insert(self.path, vid, content)
                self.refuses_to_start("publication|active revision")
                self.path.write_bytes(good)
                bad = self.root / "bad.db"
                shutil.copy(self.root / "copy.db", bad)
                self.insert(bad, vid, content)
                with self.unchanged():
                    self.assertEqual(self.cli("model-restore", bad, "--replace", "--accept-loss")[0], 1)

    def test_records_of_pruned_versions_stay_valid(self):
        with self.server() as c:
            for text in (A, B, C):
                c.post("/api/model/apply", json={"idf": text})
        self.assertEqual(len(self.cli("model-prune", "--keep", 1, "--yes")[1]["removed"]), 2)
        self.assertEqual(self.cli("model-status")[1]["publications"], 4)
        with self.server() as c:
            self.assertEqual(c.get("/health").status_code, 200)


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

    def test_repeating_an_import_with_a_missing_file_fails(self):
        """Review finding 7: it said 'already imported' and listed a missing file."""
        folder, idf = self.legacy()
        self.assertEqual(self.cli("model-import", folder, idf)[0], 0)
        before = self.path.read_bytes()
        (folder / "history" / f"{digest(A)[:12]}.idf").unlink()
        for option in (("--dry-run",), ()):
            code, answer = self.cli("model-import", folder, idf, *option)
            self.assertEqual(code, 1)
            self.assertIn("is missing", answer["detail"])
        self.assertEqual(self.path.read_bytes(), before)

    def test_import_does_not_replace_a_lost_store(self):
        with self.server():
            pass
        self.path.unlink()
        self.restart_process()
        self.assertEqual(self.cli("model-import", *self.legacy())[0], 1)
        self.assertFalse(self.path.exists())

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
