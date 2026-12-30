"""What a cleanup of live predictions may delete: nothing that is newer than its archive, and nothing without a second copy that was restored. Made-up files."""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import shutil
import sqlite3
import unittest
from pathlib import Path
from unittest import mock

import test_live_storage as base  # isolates twin_server first
from test_live_storage import DAY, MB, MINUTE, NOW, inbox, live, live_storage, retention


class RoomOnDisk(base.Made):
    """R4: only the file system knows what is free."""

    def test_pages_that_the_database_can_use_again_are_not_free_disk(self):
        self.disk(100)
        with mock.patch.object(self.room, "usage", return_value={"used_bytes": 5_000 * MB, "files_bytes": 7_000 * MB, "reusable_bytes": 2_000 * MB}):
            s = self.room.state()
        self.assertEqual((s["free_bytes"], s["level"], s["readings_taken"]), (100 * MB, "paused", False))
        self.assertEqual(s["reusable_bytes"], 2_000 * MB)

    def test_a_pause_does_not_end_because_of_reusable_pages(self):
        for free, spare, level in ((900, 0, "paused"), (900, 5000, "paused"), (1050, 5000, "paused"), (1200, 0, "warning")):
            with self.subTest(free=free, spare=spare), mock.patch.object(live_storage.shutil, "disk_usage", return_value=mock.Mock(free=free * MB)), \
                    mock.patch.object(self.room, "usage", return_value={"used_bytes": 10 * MB, "files_bytes": (10 + spare) * MB, "reusable_bytes": spare * MB}):
                self.assertEqual(self.room.state()["level"], level)

    def test_a_large_batch_is_refused_before_it_fills_the_disk(self):
        self.s.settings["on"] = True
        self.s._new_box([])
        self.disk(501)  # one reading still fits above half of the limit
        rows = [{"point": "zone_temp", "value": 20.0, "event": (NOW - n * MINUTE).isoformat()} for n in range(1000)]
        self.s.push(rows[:1])
        with self.assertRaisesRegex(live_storage.Full, "1000 readings"):
            self.s.push(rows)
        with inbox.Inbox(self.s.box, readonly=True) as box:
            self.assertEqual(box.count(), 1)

    def test_the_log_of_the_database_counts_as_used(self):
        before = self.room.usage()["used_bytes"]
        for n in range(400):  # they are in the log of the database first
            self.s.book.add("tombstones", str(n), "x" * 8000)
        self.assertGreater((self.folder / "live.db-wal").stat().st_size, 3 * MB)
        self.assertGreaterEqual(self.room.usage()["used_bytes"], before + 3 * MB)


class ReadingsStay(base.Made):
    """R3: a file of readings goes only when the archive holds exactly what is in it."""

    def push(self, value=27):
        self.s.push([{"point": "zone_temp", "event": NOW.isoformat(), "value": value}])

    def left(self):
        return self.room.plan()["left_over_files"]

    def interrupted(self):
        """A cleanup that was stopped between the rows and the file."""
        name = self.segment(40)
        self.recent()
        self.keep([name])
        with mock.patch.object(Path, "unlink", side_effect=PermissionError):
            self.go()
        return next(self.folder.glob("inbox-*.db"))

    def test_retained_inbox_changed(self):
        name = self.segment(40)
        self.recent()
        path = next(self.folder.glob("inbox-*.db"))
        self.s.box = path
        self.keep([name])
        with contextlib.suppress(retention.Refused):
            self.go()  # current inbox kept
        self.s.settings["on"] = True
        self.push()
        self.s._new_box([])  # rotate as for a new header
        self.assertEqual(self.left(), [])
        with contextlib.suppress(retention.Refused):
            self.go()
        self.assertTrue(path.is_file())
        self.assertEqual(self.count("segments", name), 1)  # still there, so it can be exported again
        self.keep([name])
        self.assertEqual(self.go()["removed"], [name])
        self.assertFalse(path.is_file())

    def test_a_left_over_file_that_changed_stays(self):
        path = self.interrupted()
        self.assertEqual([f["name"] for f in self.left()], [path.name])
        with inbox.Inbox(path, live.HEADER, clock=base.Clock(NOW)) as box:
            box.ingest({"readings": [{"point": "zone_temp", "value": 27, "event": NOW.isoformat()}]})
        plan = self.room.plan()
        self.assertEqual(plan["left_over_files"], [])
        self.assertIn("not what its archive holds", json.dumps(plan["left_over_kept"]))

    def test_another_file_with_the_same_name_and_size_stays(self):
        path = self.interrupted()
        size = path.stat().st_size
        path.write_bytes(b"somebody else".ljust(size, b"."))
        self.assertEqual(self.left(), [])
        path.unlink()
        with inbox.Inbox(path, live.HEADER, clock=base.Clock(NOW)) as box:
            box.ingest({"readings": [{"point": "zone_temp", "value": 1.0, "event": NOW.isoformat()}]})
        self.assertEqual(self.left(), [])

    def test_a_left_over_file_without_its_archive_stays(self):
        path = self.interrupted()
        archive = next(self.room.archives_folder.glob("*.zip"))
        data = archive.read_bytes()
        archive.unlink()
        self.assertEqual(self.left(), [])
        archive.write_bytes(data[:200] + b"x" + data[201:])
        self.assertEqual(self.left(), [])
        archive.write_bytes(data)
        self.assertEqual([f["name"] for f in self.left()], [path.name])

    def test_a_reading_that_arrives_while_the_cleanup_runs_is_kept(self):
        """The last look and the deletion are one step for whoever writes readings."""
        name = self.segment(40)
        self.recent()
        self.keep([name])
        path = next(self.folder.glob("inbox-*.db"))
        plan, real_plan = self.room.plan(), self.room.plan

        def then_a_writer(*a, **k):
            got = real_plan(*a, **k)
            with inbox.Inbox(path, live.HEADER, clock=base.Clock(NOW)) as box:
                box.ingest({"readings": [{"point": "zone_temp", "value": 27, "event": NOW.isoformat()}]})
            return got
        with mock.patch.object(self.room, "plan", then_a_writer), self.assertRaises((retention.Refused, retention.Partly)):
            self.room.apply(plan["plan_hash"], plan["confirm"], "Ann")
        self.assertTrue(path.is_file())
        self.assertEqual(self.count("steps", name), 30)


if __name__ == "__main__":
    unittest.main()
