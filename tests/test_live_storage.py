"""Room of the live predictions: budget, pause and resume, archives, and deletion that a person allowed. Made-up segments, and one of EnergyPlus."""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
import test_live as real  # noqa: E402
import test_publication as tp  # noqa: E402
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))
import other_disk  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402
from twin_server import api, forecast, inbox, live, live_storage, retention  # noqa: E402

UTC, MINUTE, DAY = dt.timezone.utc, dt.timedelta(minutes=1), dt.timedelta(days=1)
NOW = dt.datetime(2026, 3, 20, 12, tzinfo=UTC)
TEXT, EPW = b"Version, 26.1;\n", b"LOCATION,made up\n"
MODEL = {"version_id": "made", "sha256": hashlib.sha256(TEXT).hexdigest(), "weather_sha256": hashlib.sha256(EPW).hexdigest()}
MB = live_storage.MB


class Clock:
    def __init__(self, now):
        self.t = now

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += dt.timedelta(seconds=seconds)


class Made(unittest.TestCase):
    """A service that never ran, with segments as it would have written them."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "live"
        self.folder.mkdir()
        self.second = other_disk.connect(self, self.root) / "live"
        (self.folder / f"model-{MODEL['sha256'][:16]}.idf").write_bytes(TEXT)
        (self.folder / f"weather-{MODEL['weather_sha256'][:16]}.epw").write_bytes(EPW)
        self.s = self.open()
        self.room = self.s.room

    def open(self):
        s = live.Live(object(), self.folder, Clock(NOW))
        s.settings = {"on": False, "header": live.HEADER, "options": live.DEFAULTS, "model": MODEL}
        s.book = live.Book(self.folder / "live.db")
        self.addCleanup(s.close)
        return s

    def segment(self, days_ago: float, minutes: int = 30, setup: str = "a") -> str:
        first = NOW - days_ago * DAY
        name = f"00000000-0000-4000-8000-{int(days_ago * 1000):012d}"
        path = self.folder / f"inbox-{first.strftime('%Y%m%dT%H%M%S%f')}.db"
        with inbox.Inbox(path, live.HEADER, clock=Clock(first)) as box:
            box.ingest({"readings": [{"point": "zone_temp", "value": 20.0 + n / 100, "event": (first - n * MINUTE).isoformat()} for n in range(5)]})
        self.s.book.add("segments", name, first.isoformat(), json.dumps({"inbox": path.name, "setup": setup, "model": MODEL, "header": live.HEADER, "options": live.DEFAULTS, "targets": ["zone_temp"]}))
        chain = "0" * 64
        for k in range(minutes):
            target = (first + (k + 1) * MINUTE).isoformat()
            record = {"k": k, "target": target, "predictions": {"zone_temp": {"value": 20.5, "simulated": 20.0, "last": 20.4}}}
            chain = retention._step_hash(chain, record)
            self.s.book.add("steps", name, k, (first + k * MINUTE).isoformat(), target, "issued", 1, zlib.compress(json.dumps(record).encode()), chain, target, 0.5, 1.0)
            self.s.book.add("truths", None, name, k, target, "zone_temp", 20.6, target, target, 0, 20.5, 20.0, 20.4, target)
        return name

    def count(self, table, segment=None):
        return self.s.book.rows(f"SELECT COUNT(*) FROM {table}" + (" WHERE segment = ?" if segment else ""), *([segment] if segment else []))[0][0]

    def recent(self, days=30):
        return self.room.set_policy(self.room.policy()["version"], "Ann", keep="recent", older_than_days=days)

    def keep(self, names):
        """Archive and second copy."""
        doc = self.room.export(names)
        self.room.copy_archive(doc["archive_id"], "a made-up disk", "Ann")
        return doc

    def go(self):
        plan = self.room.plan()
        return self.room.apply(plan["plan_hash"], plan["confirm"], "Ann")

    # --- room ------------------------------------------------------------------------------------
    def disk(self, free_mb):
        change = mock.patch.object(live_storage.shutil, "disk_usage", return_value=mock.Mock(free=free_mb * MB))
        change.start()
        self.addCleanup(change.stop)


class RoomTests(Made):
    def test_the_default_deletes_nothing_and_pauses_before_the_disk_is_full(self):
        p = self.room.policy()
        self.assertEqual((p["keep"], p["older_than_days"], p["budget_mb"], p["pause_free_mb"]), ("everything", None, 20_000, 1000))
        self.disk(100_000)
        self.assertEqual((self.room.state()["level"], self.room.state()["why"]), ("ok", []))

    def test_little_free_disk_warns_then_pauses_then_goes_on_with_a_gap(self):
        for free, level, taken in ((4999, "warning", True), (999, "paused", True), (1050, "paused", True), (499, "paused", False), (1200, "warning", True), (1050, "warning", True), (6000, "ok", True)):
            with self.subTest(free=free), mock.patch.object(live_storage.shutil, "disk_usage", return_value=mock.Mock(free=free * MB)):
                s = self.room.state()
                self.assertEqual((s["level"], s["readings_taken"]), (level, taken))
                self.assertEqual(bool(s["why"]), level != "ok")
                self.assertEqual(s["resume_when"] is not None, level == "paused")

    def test_a_budget_warns_pauses_and_refuses_readings_in_that_order(self):
        self.disk(100_000)
        self.room.set_policy(0, "Ann", budget_mb=100)
        for used, level, taken in ((79, "ok", True), (80, "warning", True), (100, "paused", True), (96, "paused", True), (105, "paused", False), (94, "warning", True), (99, "warning", True)):
            with self.subTest(used=used), mock.patch.object(self.room, "usage", return_value={"used_bytes": used * MB, "reusable_bytes": 0}):
                self.assertEqual((self.room.state()["level"], self.room.state()["readings_taken"]), (level, taken))

    def test_a_full_disk_answers_the_sender_and_keeps_what_is_there(self):
        self.s.settings["on"] = True
        self.s._new_box([])
        self.disk(100)
        with self.assertRaisesRegex(live_storage.Full, "are free on the disk"):
            self.s.push([{"point": "zone_temp", "value": 20.0, "event": NOW.isoformat()}])
        with inbox.Inbox(self.s.box, readonly=True) as box:
            self.assertEqual(box.count(), 0)

    def test_a_segment_does_not_begin_without_room(self):
        self.disk(100)
        with self.assertRaisesRegex(live.NoRoom, "paused: only 100 MB are free.*go on when.*Nothing is deleted"):
            self.s._need_room()

    def test_what_a_cleanup_freed_inside_the_file_counts_as_room(self):
        name = self.segment(40, 400)
        self.segment(1)
        self.recent()
        self.keep([name])
        before = self.room.usage()
        self.go()
        after = self.room.usage()
        self.assertGreater(after["reusable_bytes"], 0)
        self.assertLess(after["used_bytes"], before["used_bytes"] - after["reusable_bytes"] // 2)

    def test_settings_are_versions_and_a_stale_one_is_refused(self):
        self.recent()
        with self.assertRaisesRegex(retention.Refused, "version 1, not 0"):
            self.room.set_policy(0, "Bob")
        for wrong in ({"keep": "recent"}, {"keep": "everything", "older_than_days": 5}, {"warn_free_mb": 300, "pause_free_mb": 400}):
            with self.subTest(wrong), self.assertRaises(ValueError):
                self.room.set_policy(1, "Bob", **wrong)
        with self.assertRaises(sqlite3.DatabaseError):
            self.s.book.rows("DELETE FROM policies")

    def test_growth_is_measured_and_not_guessed(self):
        self.segment(3, 100)
        self.segment(2, 100)
        self.assertIsNone(self.room.report()["growth"]["bytes_per_day"])
        self.assertIsNone(self.room.report()["full_on"])
        self.segment(1.5, 1440)
        self.segment(0.1, 10)
        r = self.room.report()
        self.assertGreater(r["growth"]["predictions_bytes_per_day"], 1440 * 200)
        self.assertGreater(r["growth"]["readings_bytes_per_day"], 0)
        self.assertGreater(dt.datetime.fromisoformat(r["full_on"]), NOW)


class HistoryTests(Made):
    def test_segments_come_in_pages(self):
        names = [self.segment(d, 2) for d in (5, 4, 3, 2, 1)]
        seen, before = [], None
        while True:
            page = self.room.segments(before, 2)
            self.assertLessEqual(len(page["segments"]), 2)
            seen += [r["segment"] for r in page["segments"]]
            if not (before := page["before"]):
                break
        self.assertEqual(seen, names[::-1])

    def test_an_answer_for_a_few_hours_does_not_read_all_segments(self):
        for d in range(2, 12):
            self.segment(d, 2)
        new = self.segment(0.1, 20)
        self.assertEqual(list(self.s.book.segments((NOW - 3 * 60 * MINUTE).isoformat())), [new])
        asked, rows = [], self.s.book.rows
        with mock.patch.object(self.s.book, "rows", side_effect=lambda sql, *a: asked.append((sql, a)) or rows(sql, *a)):
            self.s.score(180)
            self.s.trend("zone_temp", 180)
        self.assertGreaterEqual(len(asked), 5)
        for sql, args in asked:
            plan = " ".join(r[3] for r in rows("EXPLAIN QUERY PLAN " + sql, *args))
            self.assertNotIn("SCAN", plan, sql)

    def test_an_old_setup_is_still_found_after_many_segments(self):
        self.segment(90, 2, "old")
        for d in range(2, 9):
            self.segment(d, 2)
        self.assertEqual(self.s._which("old"), "old")
        with self.assertRaisesRegex(KeyError, "no setup other"):
            self.s._which("other")


class ArchiveTests(Made):
    def test_an_archive_holds_everything_and_can_be_read_back(self):
        names = [self.segment(d) for d in (40, 39)]
        doc = self.room.export(names)
        path = self.room.archives_folder / doc["name"]
        self.assertEqual([s["steps"] for s in live_storage.verify(path)["segments"]], [30, 30])
        self.assertEqual((self.count("steps"), self.count("segments")), (60, 2))  # nothing went
        self.assertEqual(sorted(p.name for p in path.parent.iterdir()), [path.name])
        there = self.root / "back"
        live_storage.read_back(path, there)
        other = live.Live(object(), there, Clock(NOW - 39 * DAY + 40 * MINUTE))
        other.open()
        self.addCleanup(other.close)
        self.assertEqual(other.state, "off")
        for name in names:
            self.assertEqual(live_storage.signature(other.book.rows, name), live_storage.signature(self.s.book.rows, name))
        self.assertEqual(len(other.trend("zone_temp", 60, "a")), 30)
        with self.assertRaisesRegex(retention.Refused, "already exists"):
            live_storage.read_back(path, there)

    def test_a_changed_archive_is_found_wherever_it_was_changed(self):
        doc = self.room.export([self.segment(40)])
        path = self.room.archives_folder / doc["name"]
        data = path.read_bytes()
        for at in (40, len(data) // 2, len(data) - 10):
            with self.subTest(at=at):
                path.write_bytes(data[:at] + bytes([data[at] ^ 1]) + data[at + 1:])
                with self.assertRaises(retention.Damaged):
                    live_storage.verify(path)
        path.write_bytes(data[:-100])
        with self.assertRaises(retention.Damaged):
            live_storage.verify(path)
        path.write_bytes(b"")
        with self.assertRaises(retention.Damaged):
            live_storage.verify(path)

    def forged(self, change):
        """An archive with right hashes and wrong content: only the chains can tell."""
        doc = self.room.export([self.segment(40)])
        path, out = self.room.archives_folder / doc["name"], self.root / "forged.zip"
        with live_storage._unpacked(path) as (manifest, _, work):
            change(manifest, work)
            w = retention._Writer(out)
            for name in manifest["entries"]:
                w.add(name, [(work / name.split("/")[-1]).read_bytes()])
            w.finish({k: v for k, v in manifest.items() if k != "entries"})
        return out

    def test_a_forged_minute_breaks_the_chain(self):
        def change(manifest, work):
            with contextlib.closing(sqlite3.connect(work / "live.db", isolation_level=None)) as db:
                db.execute("DROP TRIGGER steps_no_update")
                doc = json.loads(zlib.decompress(db.execute("SELECT doc FROM steps WHERE k = 7").fetchone()[0]))
                doc["predictions"]["zone_temp"]["value"] = 99.0
                db.execute("UPDATE steps SET doc = ? WHERE k = 7", (zlib.compress(json.dumps(doc).encode()),))
                ask = lambda sql, *a: db.execute(sql, a).fetchall()
                manifest["segments"][0] |= live_storage.signature(ask, manifest["segments"][0]["segment"])
        with self.assertRaisesRegex(retention.Damaged, "minute 7 .* does not follow"):
            live_storage.verify(self.forged(change))

    def test_an_archive_with_a_path_outside_is_refused(self):
        out = self.root / "bad.zip"
        w = retention._Writer(out)
        w.add("../evil", [b"x"])
        w.finish({"format": live_storage.FORMAT, "segments": []})
        with self.assertRaisesRegex(retention.Damaged, "outside itself"):
            live_storage.verify(out)
        self.assertFalse((self.root.parent / "evil").exists())

    def test_a_file_that_somebody_makes_at_that_moment_stays(self):
        name, folder = self.segment(40), self.room.archives_folder
        for kind in tp.Base.kinds:
            seen = []
            refused = retention.forecast.Overfull if kind == "no safe way" else retention.Refused
            with self.subTest(kind), tp.Base.disk(self, kind, lambda t: (t.write_bytes(b"somebody else"), seen.append(t))), self.assertRaises(refused) as caught:
                self.room.export([name])
            self.assertEqual(seen[0].read_bytes(), b"somebody else")
            self.assertIn("stays as it is, try again" if kind != "no safe way" else "could not be written", str(caught.exception))
            self.assertEqual(sorted(p.name for p in folder.iterdir()), [seen[0].name])  # nothing of ours is left
            self.assertEqual(self.room.archives(), [])
            seen[0].unlink()
        self.assertTrue(self.room.export([name])["present"])

    def test_a_folder_that_somebody_makes_at_that_moment_stays(self):
        path = self.room.archives_folder / self.room.export([self.segment(40)])["name"]
        target = self.root / "read" / "here"

        def arrive(t):
            t.mkdir()
            (t / "theirs.txt").write_text("somebody else")
        with tp.Base.disk(self, "no links", arrive), self.assertRaises((retention.Refused, OSError)):
            live_storage.read_back(path, target)
        self.assertEqual([(p.name, p.read_text()) for p in target.iterdir()], [("theirs.txt", "somebody else")])
        self.assertEqual([p.name for p in target.parent.iterdir()], ["here"])

    def test_a_segment_that_can_still_change_is_not_exported(self):
        with self.assertRaisesRegex(retention.Refused, "can still change"):
            self.room.export([self.segment(0.3)])
        old = self.segment(40)
        self.s.segment, self.s.thread = old, mock.Mock()
        try:
            with self.assertRaisesRegex(retention.Refused, "it is running"):
                self.room.export([old])
        finally:
            self.s.thread = None
        with self.assertRaisesRegex(KeyError, "no segment"):
            self.room.export(["nope"])

    def test_no_room_for_the_archive_leaves_nothing_behind(self):
        name = self.segment(40)
        with mock.patch.object(live_storage.shutil, "disk_usage", return_value=mock.Mock(free=10 * MB)), self.assertRaisesRegex(forecast.Overfull, "TWIN_ARCHIVE_DIR"):
            self.room.export([name])
        with mock.patch.object(live_storage, "copy_database", side_effect=OSError(28, "No space left")), self.assertRaisesRegex(forecast.Overfull, "No space left.*Nothing was deleted"):
            self.room.export([name])
        self.assertEqual(list(self.room.archives_folder.iterdir()), [])
        self.assertEqual(self.room.archives(), [])


class CleanupTests(Made):
    def test_nothing_goes_without_permission_age_and_archive(self):
        old, new = self.segment(40), self.segment(5)
        why = lambda: {r["segment"]: r["why"] for r in self.room.plan()["stays_first"]}
        self.assertEqual(set(why().values()), {"the policy keeps everything"})
        self.recent()
        self.assertEqual(why(), {old: "no archive that is present holds it", new: "it is newer than 30 days"})
        with self.assertRaisesRegex(retention.Refused, "nothing to delete"):
            self.go()
        doc = self.room.export([old, new])
        self.assertRegex(why()[old], "no second copy|not there")
        self.room.copy_archive(doc["archive_id"], "a made-up disk", "Ann")
        self.assertEqual(why(), {new: "it is newer than 30 days"})
        self.assertEqual((self.count("steps", old), self.count("steps", new)), (30, 30))  # a plan deletes nothing

    def test_apply_deletes_exactly_the_plan(self):
        old, new = self.segment(40, setup="gone"), self.segment(5)
        self.recent()
        archive = self.keep([old])
        plan = self.room.plan()
        self.assertEqual([r["segment"] for r in plan["segments"]], [old])
        with self.assertRaisesRegex(retention.Refused, "type exactly"):
            self.room.apply(plan["plan_hash"], "yes", "Ann")
        with self.assertRaisesRegex(retention.Refused, "something changed"):
            self.room.apply("0" * 64, plan["confirm"], "Ann")
        self.assertEqual(self.count("steps"), 60)
        done = self.room.apply(plan["plan_hash"], plan["confirm"], "Ann")
        self.assertEqual((done["removed"], done["files_kept"]), ([old], []))
        self.assertEqual([self.count(t, old) for t in ("segments", "steps", "truths")], [0, 0, 0])
        self.assertEqual([self.count(t, new) for t in ("segments", "steps", "truths")], [1, 30, 30])
        self.assertEqual([p.name for p in self.folder.glob("inbox-*") if plan["segments"][0]["inbox"] in p.name], [])
        self.assertEqual(len(list(self.folder.glob("inbox-*.db"))), 1)
        with self.assertRaisesRegex(KeyError, archive["name"]):
            self.s._which("gone")
        with self.assertRaisesRegex(retention.Refused, "something changed"):
            self.room.apply(plan["plan_hash"], plan["confirm"], "Ann")  # once is once

    def test_the_book_lets_no_other_row_go(self):
        name = self.segment(40)
        for sql in ("DELETE FROM steps", "DELETE FROM truths", "DELETE FROM segments", "UPDATE steps SET warm = 0", "DELETE FROM tombstones", "DELETE FROM archives"):
            if "tombstones" in sql or "archives" in sql:
                self.s.book.add(sql.split()[-1], "x", "{}")
            with self.subTest(sql), self.assertRaisesRegex(sqlite3.DatabaseError, "only added to"):
                self.s.book.rows(sql)
        self.assertEqual(self.count("steps", name), 30)

    def test_a_missing_damaged_or_older_archive_protects_the_segment(self):
        old = self.segment(40)
        self.recent()
        path = self.room.archives_folder / self.keep([old])["name"]
        data = path.read_bytes()
        path.write_bytes(data[:100] + b"x" + data[101:])
        self.assertIn("can not be trusted", self.room.plan()["stays_first"][0]["why"])
        path.unlink()
        self.assertIn("no archive that is present", self.room.plan()["stays_first"][0]["why"])
        path.write_bytes(data)
        plan = self.room.plan()
        self.assertEqual(len(plan["segments"]), 1)
        self.s.book.add("truths", None, old, 3, (NOW - 40 * DAY).isoformat(), "zone_temp", None, None, None, 1, 20.5, 20.0, 20.4, NOW.isoformat())
        self.assertIn("exactly as it is now", self.room.plan()["stays_first"][0]["why"])
        with self.assertRaisesRegex(retention.Refused, "something changed"):
            self.room.apply(plan["plan_hash"], plan["confirm"], "Ann")
        self.assertEqual(self.count("steps", old), 30)

    def test_a_stop_between_rows_and_files_is_finished_by_the_next_plan(self):
        old = self.segment(40)
        self.recent()
        self.keep([old])
        with mock.patch.object(Path, "unlink", side_effect=PermissionError):
            kept = self.go()["files_kept"]
        self.assertTrue(kept)
        plan = self.room.plan()
        self.assertEqual((len(plan["segments"]), len(plan["left_over_files"])), (0, 1))
        self.go()
        self.assertEqual(list(self.folder.glob("inbox-*")), [])

    def test_the_newest_readings_stay(self):
        old = self.segment(40)
        self.s.box = next(self.folder.glob("inbox-*.db"))
        self.recent()
        self.keep([old])
        self.assertIn("still takes new ones", self.room.plan()["stays_first"][0]["why"])
        with self.assertRaisesRegex(retention.Refused, "nothing to delete"):
            self.go()
        self.assertTrue(self.s.box.is_file())
        self.assertEqual((self.count("segments", old), self.room.plan()["left_over_files"]), (1, []))

    def test_a_failure_inside_a_segment_changes_nothing_of_it(self):
        old = self.segment(40)
        self.recent()
        self.keep([old])
        self.s.book.rows("CREATE TRIGGER broken BEFORE DELETE ON segments BEGIN SELECT RAISE(ABORT, 'disk'); END")
        with self.assertRaises(sqlite3.DatabaseError):
            self.go()
        self.assertEqual([self.count(t, old) for t in ("segments", "steps", "truths")], [1, 30, 30])
        self.assertEqual(self.count("tombstones"), 0)

    def test_a_book_of_the_version_before_is_opened_and_can_be_cleaned(self):
        old = self.segment(40)
        for t in ("segments", "steps", "truths"):
            self.s.book.rows(f"DROP TRIGGER {t}_stays")
            self.s.book.rows(f"CREATE TRIGGER {t}_no_delete BEFORE DELETE ON {t} BEGIN SELECT RAISE(ABORT, 'this table is only added to'); END")
        self.s.book.close()
        self.s.book = live.Book(self.folder / "live.db")
        self.recent()
        self.keep([old])
        self.assertEqual(self.go()["removed"], [old])


class RouteTests(unittest.TestCase):
    def test_over_http(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"TWIN_LIVE_DIR": tmp + "/live", "TWIN_ARCHIVE_DIR": tmp + "/archives"}):
            app = api.create_app(real.ADAPTER)
            with TestClient(app) as http:
                self.assertEqual(http.get("/api/live/storage").json()["level"], "ok")
                self.assertEqual(http.post("/api/live/storage/cleanup/plan").status_code, 409)
                s = app.state.live
                s.folder.mkdir()
                s.book = live.Book(s.folder / "live.db")
                self.assertEqual(http.put("/api/live/storage/policy", json={"expected_version": 0, "budget_mb": 500}).json()["budget_mb"], 500)
                self.assertEqual(http.put("/api/live/storage/policy", json={"expected_version": 0}).status_code, 409)
                self.assertEqual(http.put("/api/live/storage/policy", json={"expected_version": 1, "keep": "recent", "older_than_days": 1}).status_code, 422)
                self.assertEqual(http.post("/api/live/storage/export", json={"segments": ["00000000-0000-4000-8000-000000000000"]}).status_code, 404)
                self.assertEqual(http.post("/api/live/storage/archives/00000000-0000-4000-8000-000000000000/copy", json={"where": "a disk"}).status_code, 404)
                self.assertEqual(http.post("/api/live/storage/archives/00000000-0000-4000-8000-000000000000/copy", json={"where": ""}).status_code, 422)
                self.assertEqual(http.post("/api/live/segment/close").status_code, 409)
                self.assertEqual(http.get("/api/live/storage/segments", params={"limit": 101}).status_code, 422)
                self.assertEqual(http.get("/api/live/storage/segments").json()["segments"], [])
                self.assertEqual(http.post("/api/live/storage/cleanup/apply", json={"plan_hash": "0" * 64, "confirm": "x"}).status_code, 409)
                self.assertIn("storage", http.get("/api/live").json())


class EngineTests(real.LiveCase):
    """With EnergyPlus: a pause in the middle, and the archive of a real segment."""

    def test_predictions_pause_when_the_disk_fills_and_go_on_after_it(self):
        start = dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC)
        clock = real.Building(start, 30 + 60)
        s = self.begin(clock)
        self.history(clock, 30)
        low = lambda _: mock.Mock(free=(800 if start + 45 * MINUTE < clock.t < start + 65 * MINUTE else 50_000) * MB)
        with mock.patch.object(live_storage.shutil, "disk_usage", side_effect=low):
            self.finish(s)
        got = [dt.datetime.fromisoformat(t) for (t,) in s.book.rows("SELECT target FROM steps WHERE status != 'lead-in' ORDER BY target")]
        inside = [t for t in got if start + 52 * MINUTE < t < start + 65 * MINUTE]
        self.assertEqual(inside, [])
        self.assertTrue([t for t in got if t < start + 45 * MINUTE] and [t for t in got if t > start + 68 * MINUTE], got)
        self.assertEqual(s.book.rows("SELECT COUNT(*) FROM segments")[0][0], 2)
        with inbox.Inbox(s.box, readonly=True) as box:  # the readings of the pause are there
            events = {dt.datetime.fromisoformat(d["event"]) for _, _, d in box.entries("reading")}
        self.assertTrue([e for e in events if start + 52 * MINUTE < e < start + 62 * MINUTE])

    def test_a_person_can_end_a_segment_and_the_next_one_goes_on(self):
        start = dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC)
        clock = real.Building(start, 30 + 50)
        s = self.begin(clock)
        self.history(clock, 30)
        with self.assertRaises(live.Off):
            s.close_segment()
        plain, asked = clock.wait, []

        def wait(seconds, stop):
            if clock.t > start + 50 * MINUTE and not asked:
                asked.append(s.close_segment())
            plain(seconds, stop)
        with mock.patch.object(clock, "wait", wait):
            self.finish(s)
        rows = s.book.rows("SELECT segment, COUNT(*), MAX(target) FROM steps WHERE status != 'lead-in' GROUP BY segment ORDER BY MIN(rowid)")
        self.assertEqual((len(rows), rows[0][0]), (2, asked[0]["closing"]))
        self.assertGreater(rows[1][1], 15)
        got = [dt.datetime.fromisoformat(t) for (t,) in s.book.rows("SELECT DISTINCT target FROM steps WHERE status != 'lead-in' ORDER BY target")]
        self.assertLessEqual(max(b - a for a, b in zip(got, got[1:])), 4 * MINUTE)
        with self.assertRaisesRegex(retention.Refused, "can still change"):
            s.room.export([rows[0][0]])
        clock.t = dt.datetime.fromisoformat(asked[0]["can_be_exported_after"])
        self.assertTrue(s.room.export([rows[0][0]])["present"])

    def test_a_real_segment_goes_to_an_archive_and_comes_back(self):
        s, clock = self.run_for(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 20)
        name, before = s.segment, s.trend("zone_temp", 60)
        clock.t += 3 * DAY
        doc = s.room.export([name])
        other_disk.connect(self, self.folder.parent)
        self.assertEqual(s.room.copy_archive(doc["archive_id"], "a made-up disk", "Ann")["restored"]["steps"], doc["segments"][0]["steps"])
        path = s.room.archives_folder / doc["name"]
        s.room.set_policy(0, "Ann", keep="recent", older_than_days=2)
        self.assertEqual(s.room.plan()["segments"], [])  # its file of readings is still the current one
        s._new_box([])
        plan = s.room.plan()
        s.room.apply(plan["plan_hash"], plan["confirm"], "Ann")
        self.assertEqual(s.book.rows("SELECT COUNT(*) FROM steps"), [(0,)])
        back = self.folder.parent / "back"
        live_storage.read_back(path, back)
        clock.t -= 3 * DAY
        other = live.Live(real.ADAPTER, back, clock)
        other.open()
        self.addCleanup(other.close)
        self.assertEqual(other.trend("zone_temp", 60, doc["segments"][0]["setup"]), before)


if __name__ == "__main__":
    unittest.main()
