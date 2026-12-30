"""The second copy of an archive: on another disk, read there, restored for a test, and looked at again before every cleanup. A made-up second disk."""
from __future__ import annotations

import json
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

import isolated_twin  # noqa: F401  before twin_server
import test_live_storage as base
import other_disk
import test_publication as tp
from test_live_storage import NOW, live, live_storage, retention
from twin_server import second_copy


class CopyTests(base.Made):
    def archived(self, days=40):
        name = self.segment(days)
        self.recent()
        doc = self.room.export([name])
        return name, doc

    def copy(self, doc, where="a made-up disk"):
        return self.room.copy_archive(doc["archive_id"], where, "Ann")

    def why(self):
        return self.room.plan()["stays_because"]

    def test_the_copy_is_restored_and_the_receipt_says_what_came_back(self):
        name, doc = self.archived()
        self.assertEqual(self.why(), {"its second copy is not there": 1})
        got = self.copy(doc)
        self.assertEqual({k: got["restored"][k] for k in ("segments", "steps", "truths", "ok")}, {"segments": 1, "steps": 30, "truths": 30, "ok": True})
        self.assertEqual((got["where"], got["by"], got["distance"]), ("a made-up disk", "Ann", "another physical disk"))
        self.assertEqual(sorted(p.name for p in self.second.iterdir()), [doc["name"], doc["name"] + ".receipt.json"])
        self.assertEqual([p.name for p in self.room.archives_folder.iterdir()], [doc["name"]])  # nothing of the test restore stays
        plan = self.room.plan()
        self.assertEqual((plan["segments"][0]["second_copy"]["where"], self.count("steps", name)), ("a made-up disk", 30))
        self.go()
        stone = json.loads(self.s.book.rows("SELECT doc FROM tombstones")[0][0])
        self.assertEqual(stone["second_copy"]["sha256"], doc["sha256"])

    def test_after_the_cleanup_and_the_loss_of_the_first_disk_everything_is_in_the_copy(self):
        name, doc = self.archived()
        before, trend = live_storage.signature(self.s.book.rows, name), self.trend(self.s)
        self.copy(doc)
        self.go()
        self.s.close()
        shutil.rmtree(self.folder)  # the made-up first disk
        shutil.rmtree(self.root / "archives")
        live_storage.read_back(self.second / doc["name"], self.root / "new")
        s = live.Live(None, self.root / "new", base.Clock(NOW - 40 * base.DAY + 40 * base.MINUTE))
        s.open()
        self.addCleanup(s.close)
        self.assertEqual((live_storage.signature(s.book.rows, name), self.trend(s)), (before, trend))

    def trend(self, s):
        s.base = base.Clock(NOW - 40 * base.DAY + 40 * base.MINUTE)
        try:
            return s.trend("zone_temp", 60, "a")
        finally:
            s.base = base.Clock(NOW)

    def test_a_missing_damaged_or_other_copy_protects_the_segment(self):
        name, doc = self.archived()
        self.copy(doc)
        path, receipt = self.second / doc["name"], self.second / (doc["name"] + ".receipt.json")
        data, note = path.read_bytes(), receipt.read_text()
        plan = self.room.plan()
        for words, spoil in (("not there", path.unlink), ("changed|trusted", lambda: path.write_bytes(data[:500] + b"xx" + data[502:])), ("trusted", lambda: path.write_bytes(b"")),
                             ("never restored", receipt.unlink), ("never restored", lambda: receipt.write_text("{")),
                             ("another archive", lambda: receipt.write_text(json.dumps({**json.loads(note), "sha256": "0" * 64}))),
                             ("another archive", lambda: receipt.write_text(json.dumps({**json.loads(note), "restored": {"ok": False}})))):
            with self.subTest(words):
                spoil()
                self.assertRegex(next(iter(self.why())), words)
                with self.assertRaises(retention.Refused):
                    self.room.apply(plan["plan_hash"], plan["confirm"], "Ann")
                path.write_bytes(data)
                receipt.write_text(note)
        self.assertEqual(self.count("steps", name), 30)
        self.assertEqual(self.room.plan()["plan_hash"], plan["plan_hash"])

    def test_a_copy_of_an_older_state_is_obsolete(self):
        name, doc = self.archived()
        self.copy(doc)
        self.s.book.add("truths", None, name, 3, NOW.isoformat(), "zone_temp", None, None, None, 1, 20.5, 20.0, 20.4, NOW.isoformat())
        self.assertEqual(self.why(), {"it is not in the archive exactly as it is now": 1})
        new = self.room.export([name])
        self.assertEqual(self.why(), {"its second copy is not there": 1})  # the new archive has none yet
        self.copy(new)
        self.assertEqual(self.go()["removed"], [name])

    def test_the_same_disk_is_no_second_disk(self):
        _, doc = self.archived()
        near = self.root / "beside"
        near.mkdir()
        two = lambda p: (hash(Path(p)), frozenset({1}))  # other volumes of one disk
        for words, folder, disks in (("same volume", near, other_disk.disks), ("same physical disk", near, two), ("Is its disk connected", self.root / "unplugged", other_disk.disks)):
            with self.subTest(words), mock.patch.dict(os.environ, TWIN_ARCHIVE_COPY_DIR=str(folder)), mock.patch.object(second_copy, "disks", disks), self.assertRaisesRegex(retention.Refused, words):
                self.copy(doc)
        self.assertFalse((self.root / "unplugged").exists())
        with mock.patch.dict(os.environ, TWIN_ARCHIVE_COPY_DIR=""), self.assertRaisesRegex(retention.Refused, "set TWIN_ARCHIVE_COPY_DIR"):
            self.copy(doc)

    def test_a_disk_that_can_not_be_told_apart_needs_the_words_of_a_person(self):
        _, doc = self.archived()
        other_disk.connect(self, self.root, known=False)
        with self.assertRaisesRegex(ValueError, "say where"):
            self.copy(doc, " x ")
        self.assertIn("can not be known", self.copy(doc, "the NAS in the office")["distance"])
        self.assertEqual(len(self.room.plan()["segments"]), 1)

    def test_a_copy_that_was_moved_to_the_first_disk_later_does_not_count(self):
        _, doc = self.archived()
        self.copy(doc)
        near = self.root / "beside"
        shutil.copytree(self.root / other_disk.SECOND, near)
        with mock.patch.dict(os.environ, TWIN_ARCHIVE_COPY_DIR=str(near)):
            self.assertIn("same volume", next(iter(self.why())))

    def test_a_restore_that_differs_gives_no_receipt(self):
        _, doc = self.archived()
        with mock.patch.object(live_storage, "_box_exact", return_value={"name": "x", "entries": 0, "head": None}), self.assertRaisesRegex(retention.Damaged, "came back other"):
            self.copy(doc)
        self.assertEqual(self.why(), {"its second copy was never restored for a test": 1})
        self.copy(doc)  # the file is there already, and now it is restored
        self.assertEqual(self.why(), {})

    def test_a_file_that_somebody_makes_at_that_moment_stays(self):
        _, doc = self.archived()
        for kind in tp.Base.kinds:
            seen = []
            with self.subTest(kind), tp.Base.disk(self, kind, lambda t: (t.write_bytes(b"somebody else"), seen.append(t))), self.assertRaises(retention.forecast.Overfull if kind == "no safe way" else retention.Refused):
                self.copy(doc)
            self.assertEqual([p.read_bytes() for p in self.second.iterdir()], [b"somebody else"])
            with self.assertRaisesRegex((retention.Refused, retention.Damaged), "stays as it is|too short"):
                self.copy(doc)
            seen[0].unlink()

    def test_no_room_and_a_disk_that_fails_leave_nothing(self):
        _, doc = self.archived()
        with mock.patch.object(second_copy.shutil, "disk_usage", return_value=mock.Mock(free=1000)), self.assertRaisesRegex(retention.forecast.Overfull, "that disk has"):
            self.copy(doc)
        with mock.patch.object(second_copy.shutil, "copyfile", side_effect=OSError(28, "No space left")), self.assertRaisesRegex(retention.forecast.Overfull, "No space left.*Nothing was deleted"):
            self.copy(doc)
        self.assertEqual(list(self.second.iterdir()), [])

    def test_the_disks_of_this_computer_can_be_asked(self):
        volume, own = REAL(self.root)
        self.assertEqual(volume, self.root.stat().st_dev)
        if sys.platform == "win32":
            self.assertIsNotNone(own)
        self.assertEqual(REAL(self.root), REAL(self.folder))


class AlertTests(base.Made):
    def test_a_person_is_told_before_the_room_ends(self):
        self.disk(100_000)
        self.assertEqual(self.room.alerts(), [])
        for d in (3, 2, 1.2):
            self.segment(d, 720)
        self.segment(0.1, 3)
        self.room.set_policy(0, "Ann", budget_mb=10)
        with mock.patch.object(self.room, "growth", return_value={"bytes_per_day": live_storage.MB // 2}):
            got = self.room.alerts()
        self.assertEqual([a["code"] for a in got], ["full_soon"])
        self.assertIn("2026-", got[0]["text"])
        with mock.patch.dict(os.environ, TWIN_ARCHIVE_COPY_DIR=""), self.assertLogs("twin.live", "WARNING") as log:
            self.disk(500)
            self.assertEqual([a["code"] for a in self.room.alerts()], ["paused", "no_second_disk"])
            self.room.alerts()
        self.assertEqual(len(log.output), 1)  # once for each new level

    def test_the_report_says_what_the_numbers_are(self):
        r = self.room.report()
        self.assertEqual((r["limits"]["predictions_checked_every_minutes"], r["limits"]["readings_refused_at_share_of_budget"], r["limits"]["longest_segment_minutes"]), (5, 1.05, 1440))
        self.assertIn("no largest size", r["limits"]["budget"])


REAL = second_copy.disks

if __name__ == "__main__":
    unittest.main()
