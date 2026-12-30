"""Repeating the calibrated year of an import: the preview, one start for one look, progress, cancel, and that the stored check stays."""
from __future__ import annotations

import base64
import contextlib
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))

from fastapi.testclient import TestClient  # noqa: E402
from twin_server import idf, model_workspace, study  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402

READY = EnergyPlusAdapter().health().ok
TWO_ZONE = (APP / "examples" / "two_zone" / "two_zone.idf").read_text(encoding="utf-8")
BILLS = [100.0 + n for n in range(12)]


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed here")
class RepeatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(folder.cleanup)
        cls.enterClassContext(mock.patch.dict(os.environ, TWIN_MODEL_DB=str(Path(folder.name) / "models.db"), TWIN_DB=str(Path(folder.name) / "runs.db")))
        cls.adapter = EnergyPlusAdapter()
        cls.c = TestClient(create_app(cls.adapter))
        cls.c.__enter__()
        cls.addClassCleanup(cls.c.__exit__, None, None, None)
        m = idf.Model(TWO_ZONE)
        cls.text = m.set(m.one("Timestep"), 0, 4).text
        cls.n = 0

    def brought(self, kind="calibrated", bills=BILLS, own_weather=True):
        type(self).n += 1
        weather = {"weather": {"name": "site.epw", "base64": base64.b64encode(self.adapter.weather() + b"\n").decode()}} if own_weather else {}
        doc = self.c.post("/api/model/imports", json={"kind": kind, "model": {"name": "made.idf", "text": f"! number {self.n}\n{self.text}"}, **weather}).json()
        if bills:
            r = self.c.post(f"/api/model/imports/{doc['id']}/verify-calibration", json={"monthly_kwh": bills})
            self.assertEqual(r.status_code, 200, r.text)
        return doc["id"]

    def look(self, key):
        r = self.c.get(f"/api/calibration/imports/{key}/repeat")
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def start(self, key, sha):
        return self.c.post(f"/api/calibration/imports/{key}/repeat", json={"preview_sha256": sha})

    def ended(self, key, seconds=120):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            doc = self.c.get(f"/api/calibration/repeats/{key}").json()
            if doc["state"] not in ("queued", "running"):
                return doc
            time.sleep(0.05)
        self.fail("it did not end")

    def test_the_whole_way_and_nothing_stored_changes(self):
        key = self.brought()
        before, score = self.c.get(f"/api/model/imports/{key}").json(), self.c.get("/api/model/score").json()
        plan = self.look(key)
        self.assertTrue(plan["possible"])
        self.assertEqual((plan["target"]["months"], plan["target"]["used_for_fitting"], plan["steps_per_hour"], plan["repeats_before"], plan["open"], plan["cost"]["seconds"]), (BILLS, "not known", 4, 0, None, None))
        self.assertEqual((plan["engine"]["same"], plan["weather"]["from"], plan["calendar"]["first_day"], plan["calendar"]["days"]), (True, "the import", "Thursday", 365))
        self.assertIn("None", plan["meaning"]["independent_holdout"])
        self.assertEqual(self.look(key)["preview_sha256"], plan["preview_sha256"])  # looking changes nothing
        self.assertEqual(self.c.get("/api/calibration/repeats", params={"import_id": key}).json()["repeats"], [])
        with mock.patch.object(study, "run_cases", side_effect=AssertionError("an answer from the cache is not fresh")):
            r = self.start(key, plan["preview_sha256"])
            self.assertEqual((r.status_code, r.json()["already_started"]), (202, False), r.text)
            doc = self.ended(r.json()["repeat_id"])
        self.assertEqual(doc["state"], "done", doc["error"])
        a = doc["answer"]
        self.assertTrue(a["repeats_the_stored_year"], a)
        checked = before["calibration"]["verified"]
        self.assertEqual((a["score"]["cvrmse_pct"], a["score"]["pass"], a["stored_modeled_kwh"]), (checked["cvrmse_pct"], checked["pass"], checked["modeled_kwh"]))
        self.assertEqual(self.c.get(f"/api/model/imports/{key}").json(), before)
        self.assertEqual(self.c.get("/api/model/score").json(), score)
        again = self.start(key, plan["preview_sha256"])  # a second click, or a repeated request
        self.assertEqual((again.json()["repeat_id"], again.json()["already_started"], again.json()["answer"]), (doc["repeat_id"], True, a))
        new = self.look(key)
        self.assertNotEqual(new["preview_sha256"], plan["preview_sha256"])
        self.assertEqual((new["repeats_before"], new["cost"]["seconds"] is not None), (1, True))
        with self.assertRaisesRegex(sqlite3.DatabaseError, "do not change"):
            self.c.app.state.repo._all("UPDATE calibration_jobs SET answer = '{}' WHERE id = ?", (doc["repeat_id"],))

    def test_a_stale_preview_and_a_second_one_are_refused(self):
        key = self.brought()
        plan = self.look(key)
        self.assertEqual(self.start(key, "0" * 64).status_code, 409)
        self.assertEqual(self.c.post(f"/api/model/imports/{key}/verify-calibration", json={"monthly_kwh": [2 * b for b in BILLS]}).status_code, 200)
        r = self.start(key, plan["preview_sha256"])
        self.assertEqual(r.status_code, 409)
        self.assertIn("inputs changed", r.json()["detail"])
        first = self.start(key, self.look(key)["preview_sha256"]).json()
        now = self.look(key)
        self.assertEqual(now["open"], first["repeat_id"])
        self.assertEqual(self.start(key, now["preview_sha256"]).status_code, 409)
        self.ended(first["repeat_id"])
        self.assertEqual(len(self.c.get("/api/calibration/repeats", params={"import_id": key}).json()["repeats"]), 1)

    def test_cancel_leaves_no_result_and_the_days_are_counted(self):
        key = self.brought()
        row = self.start(key, self.look(key)["preview_sha256"]).json()
        seen, end = 0, time.monotonic() + 60
        while time.monotonic() < end and not seen:
            p = self.c.get(f"/api/calibration/repeats/{row['repeat_id']}").json()["progress"]
            seen = p["days_done"] if p else 0
        self.assertTrue(0 < seen <= 365)
        self.assertEqual(self.c.delete(f"/api/calibration/repeats/{row['repeat_id']}").status_code, 200)
        doc = self.ended(row["repeat_id"])
        self.assertEqual((doc["state"], doc["answer"]), ("cancelled", None))
        self.assertEqual(self.c.get(f"/api/model/imports/{key}").json()["calibration"]["status"], "not_reproduced")
        self.assertIsNone(self.look(key)["open"])

    def test_what_has_nothing_to_repeat_says_why(self):
        for kind, bills, why in (("fresh", None, "nobody has fitted"), ("calibrated", None, "no measured values")):
            plan = self.look(self.brought(kind, bills))
            self.assertEqual(plan["possible"], False)
            self.assertIn(why, plan["why"])
        self.assertEqual(self.start(self.brought("fresh", None), "0" * 64).status_code, 422)
        self.assertEqual(self.c.get("/api/calibration/imports/00000000-0000-4000-8000-000000000000/repeat").status_code, 404)

    def test_without_its_own_weather_the_bytes_of_the_check_are_used(self):
        key = self.brought(own_weather=False)
        with mock.patch.object(EnergyPlusAdapter, "weather", side_effect=OSError("exchanged")):
            plan = self.look(key)
        self.assertEqual((plan["possible"], plan["weather"]["from"]), (True, "the installation, as it was at the check"))

    def test_bills_that_do_not_fit_their_receipt_are_not_used(self):
        key = self.brought()
        with contextlib.closing(sqlite3.connect(model_workspace.store_path())) as db:
            doc = json.loads(db.execute("SELECT doc FROM imports WHERE id = ?", (key,)).fetchone()[0])
            doc["calibration"]["verified"]["measured_kwh"][0] += 1
            db.execute("UPDATE imports SET doc = ? WHERE id = ?", (json.dumps(doc), key))
            db.commit()
        self.assertIn("does not belong to the stored bills", self.look(key)["why"])

    def test_a_restart_ends_what_was_running(self):
        key = self.brought()
        plan = self.look(key)
        self.c.app.state.repo._all("INSERT INTO calibration_jobs (id, kind, parent, created_at, doc, state, attempt) VALUES ('11111111-1111-4111-8111-111111111111', 'repeat', ?, '2026', ?, 'running', 'gone')",
                                   (key, json.dumps({"repeat_id": "11111111-1111-4111-8111-111111111111", "import_id": key, "preview": plan})))
        from twin_server.api_calibration import Store
        Store(self.c.app.state.repo)
        self.assertEqual(self.c.get("/api/calibration/repeats/11111111-1111-4111-8111-111111111111").json()["state"], "interrupted")
        self.assertIsNone(self.look(key)["open"])


class PermissionTests(unittest.TestCase):
    def test_a_reader_may_look_and_not_start(self):
        rows = TestClient(create_app(EnergyPlusAdapter())).get("/api/agent").json()["permissions"]
        needs = {r["call"]: r.get("permission") for r in rows if "repeat" in r["call"] and not r["call"].startswith("GET ")}
        self.assertEqual(needs, {"POST /api/calibration/imports/{import_id}/repeat": "propose", "DELETE /api/calibration/repeats/{repeat_id}": "propose"})


if __name__ == "__main__":
    unittest.main()
