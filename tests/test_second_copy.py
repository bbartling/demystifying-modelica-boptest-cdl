"""The second copy of an archive: on another disk, read there, restored for a test, and looked at again before every cleanup. A made-up second disk."""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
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

    def test_a_disk_that_can_not_be_told_apart_may_take_a_copy_but_deletes_nothing(self):
        name, doc = self.archived()
        other_disk.connect(self, self.root, known=False)
        with self.assertRaisesRegex(ValueError, "say where"):
            self.copy(doc, " x ")
        got = self.copy(doc, "the NAS in the office")  # copying and the test restore stay possible
        self.assertIn("can not be known", got["distance"])
        self.assertTrue(got["restored"]["ok"])
        why = next(iter(self.why()))
        self.assertRegex(why, "nobody can prove.*other disk.*words.*do not prove")
        self.assertEqual(live_storage.verify(self.second / doc["name"])["sha256"], doc["sha256"])
        self.assertEqual(self.count("steps", name), 30)

    def test_an_old_receipt_does_not_help_when_the_disks_are_not_known_any_more(self):
        name, doc = self.archived()
        self.copy(doc)
        plan = self.room.plan()
        self.assertEqual(len(plan["segments"]), 1)
        other_disk.connect(self, self.root, known=False)
        with self.assertRaises(retention.Refused):
            self.room.apply(plan["plan_hash"], plan["confirm"], "Ann")
        self.assertEqual((self.room.plan()["segments"], self.count("steps", name)), ([], 30))

    def test_a_disk_that_is_a_file_or_a_volume_of_a_virtual_machine_proves_nothing(self):
        for bus, product, plain in ((11, b"Made SSD", True), (17, b"Made NVMe", True), (7, b"Made USB disk", True), (15, b"Made", False), (14, b"Made", False), (9, b"Made", False), (16, b"Made", False), (8, b"Made", False), (10, b"Msft    Virtual Disk", False), (11, b"QEMU HARDDISK", False)):
            with self.subTest(bus=bus, product=product):
                self.assertEqual(second_copy.plain_disk(bus, product), plain)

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


class LostDuringTheCleanup(base.Made):
    """Two copies are promised for every single deletion, so both are looked at again right before each one."""

    def two(self):
        names = [self.segment(50), self.segment(40)]
        self.recent()
        return names, self.keep(names)

    def spoil(self, kind, doc):
        copy, first = self.second / doc["name"], self.room.archives_folder / doc["name"]
        receipt = copy.with_name(copy.name + ".receipt.json")
        if kind == "second copy gone":
            copy.rename(copy.with_suffix(".offline"))
        elif kind == "first archive gone":
            first.rename(first.with_suffix(".offline"))
        elif kind == "whole disk gone":
            self.second.rename(self.second.with_name("offline"))
        elif kind == "replaced by the same bytes":  # another file: nobody has read it
            other = copy.with_suffix(".new")
            other.write_bytes(copy.read_bytes())
            other.replace(copy)
        elif kind == "changed with its old time":
            old, data = copy.stat(), copy.read_bytes()
            copy.write_bytes(data[:300] + bytes([data[300] ^ 1]) + data[301:])
            os.utime(copy, ns=(old.st_atime_ns, old.st_mtime_ns))
        elif kind == "receipt changed":
            receipt.write_text(receipt.read_text() + " ")
        elif kind == "now on the first disk":
            change = mock.patch.object(second_copy, "disks", lambda p: (hash(Path(p)), frozenset({1})))
            change.start()
            self.addCleanup(change.stop)

    KINDS = ("second copy gone", "first archive gone", "whole disk gone", "replaced by the same bytes", "changed with its old time", "receipt changed", "now on the first disk")

    def anew(self):
        self.doCleanups()
        self.setUp()
        return self.two()

    def check_kept(self, names):
        for n in names:
            self.assertEqual((self.count("steps", n), self.count("truths", n), self.count("segments", n)), (30, 30, 1))
            self.assertTrue(live_storage._box_exact(self.folder / self.room._state_of(n)["inbox"]["name"])["entries"])

    def test_before_the_first_deletion(self):
        for kind in self.KINDS:
            with self.subTest(kind):
                names, doc = self.anew()
                plan, real = self.room.plan(), self.room.plan

                def then(*a, **k):
                    got = real(*a, **k)
                    self.spoil(kind, doc)
                    return got
                with mock.patch.object(self.room, "plan", then):
                    try:
                        self.room.apply(plan["plan_hash"], plan["confirm"], "Ann")
                    except retention.Refused as exc:
                        self.assertIn("nothing was deleted", str(exc))
                        self.check_kept(names)
                    else:  # the bytes were read again after the plan, so only the same bytes may pass
                        self.assertIn(kind, ("replaced by the same bytes", "receipt changed"))

    def test_between_two_deletions(self):
        for kind in self.KINDS:
            with self.subTest(kind):
                names, doc = self.anew()
                real, spoiled = self.room._drop_file, []

                def then(*a):
                    got = real(*a)
                    if not spoiled:
                        spoiled.append(1)
                        self.spoil(kind, doc)
                    return got
                with mock.patch.object(self.room, "_drop_file", then), self.assertRaisesRegex(retention.Partly, "1 segments were removed before that") as told:
                    self.go()
                self.assertEqual(told.exception.done, names[:1])
                self.check_kept(names[1:])
                self.assertEqual(self.s.book.rows("SELECT segment FROM tombstones"), [(names[0],)])

    def test_right_before_the_commit(self):
        for kind in self.KINDS:
            with self.subTest(kind):
                names, doc = self.anew()
                real = self.room._delete_rows

                def then(*a):
                    real(*a)
                    self.spoil(kind, doc)
                with mock.patch.object(self.room, "_delete_rows", then), self.assertRaisesRegex(retention.Refused, "nothing was deleted"):
                    self.go()
                self.check_kept(names)
                self.assertEqual(self.count("tombstones"), 0)

    def test_the_file_of_readings_and_left_over_files_stay_too(self):
        names, doc = self.two()
        real = self.room._delete_rows
        with mock.patch.object(Path, "unlink", side_effect=PermissionError):
            self.go()  # stopped between the rows and the files
        plan, real_plan = self.room.plan(), self.room.plan
        self.assertEqual(len(plan["left_over_files"]), 2)

        def then(*a, **k):
            got = real_plan(*a, **k)
            self.spoil("second copy gone", doc)
            return got
        with mock.patch.object(self.room, "plan", then), self.assertRaises(retention.Refused):
            self.room.apply(plan["plan_hash"], plan["confirm"], "Ann")
        self.assertEqual(len(list(self.folder.glob("inbox-*.db"))), 2)

    def test_a_disk_that_does_not_answer_stops_the_cleanup_and_not_the_readings(self):
        names, doc = self.two()
        real, waiting = second_copy._identity, []

        def slow(path):
            if self.second in Path(path).parents and waiting:
                time.sleep(5)
            return real(path)
        rows = self.room._delete_rows
        with mock.patch.object(second_copy, "_identity", slow), mock.patch.object(second_copy, "ANSWER_S", 0.2), mock.patch.object(self.room, "_delete_rows", lambda *a: (rows(*a), waiting.append(1))), self.assertRaisesRegex(retention.Refused, "does not answer"):
            began = time.perf_counter()
            self.go()
        self.assertLess(time.perf_counter() - began, 3)
        self.check_kept(names)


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
