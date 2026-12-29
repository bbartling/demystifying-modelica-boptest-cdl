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
                self.export(s, key, code=507 if kind == "no safe way" else 409)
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
            self.export(s, key, code=409)
        self.assertEqual([p.read_bytes() for p in s.keeper.folder.glob("*.zip")], [b"somebody else"])
        with mock.patch.object(retention, "file_id", return_value=(1, 0)), self.disk("plain", lambda t: t.write_bytes(b"again")):
            self.export(s, key, code=409)
        self.assertEqual(sorted(p.read_bytes() for p in s.keeper.folder.glob("*.zip")), [b"again", b"somebody else"])

    def test_a_draft_that_somebody_else_made_stays(self):
        """The name of the draft is taken before the export opens it."""
        s, real, seen = self.server(), retention._Writer, []
        key = self.made(s)

        def arrive(path):
            path.write_bytes(b"pending archive of another program")
            seen.append(path)
            return real(path)
        with mock.patch.object(retention, "_Writer", arrive):
            said = self.export(s, key, code=409)
        self.assertEqual(seen[0].read_bytes(), b"pending archive of another program")
        self.assertIn("try again", said["detail"])
        self.assertNotIn("nothing was kept", said["detail"])
        self.assertTrue(self.export(s, key)["name"])
        self.assertEqual(s.keeper.archives()[0]["present"], True)

    def test_a_full_disk_and_a_taken_name_are_told_apart(self):
        s = self.server()
        key = self.made(s)
        with mock.patch.object(retention, "_Writer", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            self.assertIn("No space left", self.export(s, key, code=507)["detail"])
        with self.disk("plain", lambda t: t.write_bytes(b"theirs")):
            self.assertIn("another program", self.export(s, key, code=409)["detail"])

    def test_a_finished_archive_that_nobody_can_tell_apart_is_kept_and_named(self):
        """The disk gives no file numbers and fails right after the name was given."""
        s = self.server()
        key = self.made(s)
        late = lambda a, b: (_place_new(a, b), (_ for _ in ()).throw(OSError(errno.EIO, "no sync")))
        with mock.patch.object(retention, "file_id", return_value=None), mock.patch.object(retention, "_place_new", late):
            said = self.export(s, key, code=507)["detail"]
        left = list(s.keeper.folder.glob("*.zip"))
        self.assertEqual((len(left), s.keeper.archives()), (1, []))
        self.assertIn(left[0].name, said)
        self.assertNotIn("nothing was kept", said)
        self.assertEqual(len(retention.verify(left[0])["forecasts"]), 1)
        self.assertTrue(self.export(s, key)["name"])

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

    def swapped(self, data=None):
        """The restore fails after somebody put another file under the name of the inbox."""
        def swap(*a, **more):
            other = self.live.with_name("other")
            other.write_bytes(data or self.live.read_bytes())
            os.replace(other, self.live)
            raise StoreError("controlled failure")
        return mock.patch.object(recovery, "_replace", swap)

    def fails(self):
        with self.assertRaisesRegex(StoreError, "controlled failure") as caught:
            self.restore(replace=True)
        return str(caught.exception)

    def test_another_file_under_the_name_is_not_taken_back(self):
        self.lost()
        with self.swapped():  # the same bytes, but a file of somebody else
            self.assertIn(str(self.live), self.fails())
        self.assertTrue(self.live.exists())

    def test_a_disk_without_file_numbers_keeps_the_copy_and_the_next_restore_uses_it(self):
        """The number is unknown when the copy is made, when it is taken back, or both times."""
        head = self.lost()
        real = model_store.file_id
        for unknown in ((0,), (1,), (0, 1)):
            for other in (True, False):
                asked = []

                def number(path):
                    asked.append(path)
                    return None if len(asked) - 1 in unknown else real(path)
                with self.subTest(unknown=unknown, other=other), mock.patch.object(recovery, "file_id", number):
                    with self.swapped() if other else mock.patch.object(recovery, "_replace", side_effect=StoreError("controlled failure")):
                        said = self.fails()
                    self.assertTrue(self.live.exists())
                    self.assertIn(str(self.live), said)
                    self.assertIn("can not be told", said)
                    self.assertNotIn("new readings", said)
                with self.subTest("again", unknown=unknown, other=other):
                    self.assertTrue(self.restore(replace=True)["inboxes"][0]["action"].startswith("kept"))
                    self.assertEqual(self.filled(), head)
                self.gone()

    def test_a_failed_restore_takes_its_own_copy_back(self):
        self.lost()
        with mock.patch.object(recovery, "_replace", side_effect=StoreError("controlled failure")):
            self.assertNotIn("kept", self.fails())
        self.assertFalse(self.live.exists())

    def test_a_copy_with_other_content_stays(self):
        self.lost()
        for number in (model_store.file_id, lambda p: (1, 1), lambda p: None):
            with self.subTest(), mock.patch.object(recovery, "file_id", number), self.swapped(b"readings of another program"):
                self.assertIn("kept", self.fails())
                self.assertEqual(self.live.read_bytes(), b"readings of another program")
            self.gone()


if __name__ == "__main__":
    unittest.main()
