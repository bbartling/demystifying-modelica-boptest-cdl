"""Archives and inboxes of an operator: the callers of model_store._place_new beside those in test_publication.py."""
from __future__ import annotations

import contextlib
import errno
import os
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
import test_publication as tp  # noqa: E402
import test_retention as tr  # noqa: E402
from twin_server import model_store, recovery, retention  # noqa: E402
from twin_server.model_store import StoreError, _place_new  # noqa: E402

POSIX = tp.POSIX
SIDES = ("", *recovery.SIDE_FILES)


class Base(tr.Base):
    """The server of the storage tests with the disks and the second process of the publication tests."""
    process, writer, disk, kinds, theirs, clean = (tp.Base.__dict__[n] for n in ("process", "writer", "disk", "kinds", "theirs", "clean"))


class ReadBackTests(Base):
    """The tests of every caller, for the database that is read back from an archive."""
    test_a_database_that_somebody_commits_at_that_moment_stays = tp.CallerTests.test_a_database_that_somebody_commits_at_that_moment_stays
    test_a_disk_without_links_works_and_one_without_a_safe_way_refuses = tp.CallerTests.test_a_disk_without_links_works_and_one_without_a_safe_way_refuses

    def callers(self):
        s = self.server()
        archive = s.keeper.folder / self.export(s, self.made(s))["name"]
        (self.folder / "read").mkdir()
        return {"read back": (self.folder / "read" / "x.db", lambda t: retention.read_back(archive, t))}


class ExportTests(Base):
    def test_an_export_never_deletes_a_file_that_is_not_its_own(self):
        s = self.server()
        key = self.made(s)
        for kind in self.kinds:
            seen = []
            with self.subTest(kind), self.disk(kind, lambda t: (t.write_bytes(b"somebody else"), seen.append(t))):
                self.export(s, key, code=507)
                self.assertEqual(seen[0].read_bytes(), b"somebody else")
                self.assertEqual((list(s.keeper.folder.glob(".forecasts-*")), s.keeper.archives()), ([], []))
        self.assertTrue(self.export(s, key)["name"])

    def test_a_drive_that_gives_no_file_numbers(self):
        s = self.server()
        key, real = self.made(s), os.stat

        def stat(*a, **more):
            found = real(*a, **more)
            return os.stat_result([found[0], 0, *found[2:10]]) if str(a[0]).endswith((".zip", ".zip.part")) else found
        with self.disk("plain", lambda t: t.write_bytes(b"somebody else")), mock.patch.object(os, "stat", stat):
            self.assertIsNone(model_store.file_id(s.keeper.folder / "x.zip"))
            self.export(s, key, code=507)
        self.assertEqual([p.read_bytes() for p in s.keeper.folder.glob("*.zip")], [b"somebody else"])
        with mock.patch.object(retention, "file_id", return_value=(1, 0)), self.disk("plain", lambda t: t.write_bytes(b"again")):
            self.export(s, key, code=507)
        self.assertEqual(sorted(p.read_bytes() for p in s.keeper.folder.glob("*.zip")), [b"again", b"somebody else"])

    def test_an_export_that_fails_after_the_name_takes_its_own_file_back(self):
        s = self.server()
        key = self.made(s)
        with mock.patch.object(retention, "_place_new", lambda a, b: (_place_new(a, b), (_ for _ in ()).throw(OSError(errno.EIO, "no sync")))):
            self.export(s, key, code=507)
        self.assertEqual((list(s.keeper.folder.glob("*.zip")), s.keeper.archives()), ([], []))

    def test_a_failure_after_the_name_leaves_a_whole_database(self):
        s = self.server()
        archive = s.keeper.folder / self.export(s, self.made(s))["name"]
        target = self.folder / "back.db"
        with mock.patch.object(retention, "_place_new", lambda a, b: (_place_new(a, b), (_ for _ in ()).throw(OSError(errno.EIO, "no sync")))), self.assertRaises(OSError):
            retention.read_back(archive, target)
        with contextlib.closing(sqlite3.connect(target)) as db:
            self.assertEqual((db.execute("PRAGMA integrity_check").fetchone(), db.execute("SELECT COUNT(*) FROM forecasts").fetchone()), (("ok",), (1,)))
        self.assertEqual(list(self.folder.glob(".back.db*")), [])


class InboxTests(Base):
    """The inbox that a restore puts in place."""
    place, pair, restore, filled, lost = (tr.BackupTests.__dict__[n] for n in ("place", "pair", "restore", "filled", "lost"))

    def setUp(self):
        super().setUp()
        self.live = self.folder / "live.db"
        self.place(self.folder / "one")
        self.path = self.volume / "twin.db"

    def gone(self):
        for side in SIDES:
            Path(f"{self.live}{side}").unlink(missing_ok=True)

    def test_a_file_of_somebody_else_stays_and_the_next_restore_works(self):
        self.lost()
        commit = self.writer()
        for kind in self.kinds:
            said = []
            with self.subTest(kind):
                with self.disk(kind, lambda t: t == self.live and said.append(commit(t))), self.assertRaises((StoreError, OSError)):
                    self.restore(replace=True)
                self.assertEqual((said, self.theirs(self.live)), (["committed"], [("keep",)]))
                self.assertEqual(list(self.live.parent.glob("*.incoming-*")), [])
            self.gone()
        if POSIX:
            with self.disk("no safe way"), self.assertRaisesRegex((StoreError, OSError), "without the risk of replacing"):
                self.restore(replace=True)
            self.assertFalse(self.live.exists())
        with self.disk(self.kinds[:2][-1]):
            self.assertEqual(self.restore(replace=True)["inboxes"][0]["action"], "restored")

    def test_a_failure_after_the_name_takes_the_copy_back(self):
        head = self.lost()

        def late(a, b):
            _place_new(a, b)
            raise OSError(errno.EIO, "no sync")
        with mock.patch.object(recovery, "_place_new", late), self.assertRaisesRegex((StoreError, OSError), "no sync"):
            self.restore(replace=True)
        self.assertFalse(self.live.exists())
        self.assertEqual(self.restore(replace=True)["inboxes"][0]["action"], "restored")
        self.assertEqual(self.filled(), head)

    def test_another_file_under_the_name_is_not_taken_back(self):
        self.lost()

        def swap(*a, **more):
            data = self.live.read_bytes()
            other = self.live.with_name("other")
            other.write_bytes(data)  # the same bytes, but a file of somebody else
            os.replace(other, self.live)
            raise StoreError("controlled failure")
        with mock.patch.object(recovery, "_replace", swap), self.assertRaisesRegex(StoreError, "controlled failure"):
            self.restore(replace=True)
        self.assertTrue(self.live.exists())


if __name__ == "__main__":
    unittest.main()
