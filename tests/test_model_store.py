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
            self.assertEqual(c.post(f"/api/model/candidates/{two['id']}/publish").status_code, 412)  # based on revision 1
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
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ["models.db", "models.db.lock"])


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
        """Every byte that matters. Reading a run database can leave an empty -wal and a -shm index, which hold no data."""
        found = {p.name: p.read_bytes() for p in self.path.parent.iterdir() if p.suffix != ".lock" and not p.name.endswith("-shm")}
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
        code = """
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
