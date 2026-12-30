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
                self.assertEqual((list(s.keeper.folder.glob(".export-*")), s.keeper.archives()), ([], []))
        self.assertTrue(self.export(s, key)["name"])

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

    def test_a_file_that_has_its_name_is_never_deleted(self):
        """The disk fails right after the name was given: nothing else happened, the file was written again in place, or it was replaced."""
        s = self.server()
        key = self.made(s)

        def replaced(path):
            other = path.with_name("other")
            other.write_bytes(b"of another program")
            os.replace(other, path)
        for number, (change, content) in enumerate(((lambda path: None, None), (lambda path: path.write_bytes(b"new content"), b"new content"), (replaced, b"of another program"))):
            seen = []

            def late(a, b):
                _place_new(a, b)
                change(b)
                seen.append(b)
                raise OSError(errno.EIO, "no sync")
            with self.subTest(number), mock.patch.object(retention, "_place_new", late):
                said = self.export(s, key, code=507)["detail"]
                self.assertIn(seen[0].name, said)
                self.assertNotIn("nothing was kept", said)
                self.assertEqual(s.keeper.archives(), [])
                self.assertTrue(self.export_works(s, key))  # and a later export does not clean it away
                if content is None:
                    self.assertEqual(len(retention.verify(seen[0])["forecasts"]), 1)
                else:
                    self.assertEqual(seen[0].read_bytes(), content)
                self.assertIn(seen[0].name, [u["name"] for u in s.keeper.report()["unlisted_archive_files"]])

    def export_works(self, s, key):
        with mock.patch.object(retention, "_place_new", _place_new):
            name = self.export(s, key)["name"]
        s.repo._all("DELETE FROM storage_archives")
        return name

    def test_a_failure_of_the_list_keeps_the_archive(self):
        s = self.server()
        key, real = self.made(s), s.repo._all

        def full(sql, *a):
            if sql.startswith("INSERT INTO storage_archives"):
                raise sqlite3.OperationalError("database or disk is full")
            return real(sql, *a)
        with mock.patch.object(s.repo, "_all", full):
            said = self.export(s, key, code=507)["detail"]
        left = [p.name for p in s.keeper.folder.glob("*.zip")]
        self.assertEqual(len(left), 1)
        self.assertIn(left[0], said)

    def test_the_work_folder_is_private_and_only_the_draft_is_removed_from_it(self):
        s = self.server()
        key, seen = self.made(s), []

        def fault(stage):
            if stage == "verified":
                seen.append(next(s.keeper.folder.glob(".export-*")))
                (seen[0] / "notes.txt").write_text("somebody's")
                raise OSError("controlled failure")
        s.keeper.fault = fault
        self.export(s, key, code=507)
        self.assertEqual([p.name for p in seen[0].iterdir()], ["notes.txt"])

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

    def test_a_failure_after_the_name_keeps_the_inbox_for_the_next_restore(self):
        head = self.lost()

        def late(a, b):
            _place_new(a, b)
            raise OSError(errno.EIO, "no sync")
        with mock.patch.object(recovery, "_place_new", late), self.assertRaisesRegex((StoreError, OSError), "no sync"):
            self.restore(replace=True)
        self.assertTrue(self.restore(replace=True)["inboxes"][0]["action"].startswith("kept"))
        self.assertEqual(self.filled(), head)

    def fails(self):
        with self.assertRaisesRegex(StoreError, "controlled failure") as caught:
            self.restore(replace=True)
        return str(caught.exception)

    def test_an_inbox_that_has_its_name_stays_when_the_databases_fail(self):
        """As it was placed, with a reading more, written again, or replaced by the same bytes or by others."""
        head = self.lost()

        def swap(data):
            other = self.live.with_name("other")
            other.write_bytes(data)
            os.replace(other, self.live)
        changes = {"untouched": lambda: None, "same bytes, other file": lambda: swap(self.live.read_bytes()), "another file": lambda: swap(b"readings of another program"),
                   "written in place": lambda: self.live.write_bytes(b"readings of another program")}
        for name, change in changes.items():
            def fail(*a, **more):
                change()
                raise StoreError("controlled failure")
            with self.subTest(name), mock.patch.object(recovery, "_replace", fail):
                said = self.fails()
                self.assertIn(str(self.live), said)
                self.assertIn("stays", said)
                self.assertTrue(self.live.exists())
            with self.subTest("again", name=name):
                if "bytes" in name or name == "untouched":
                    self.assertTrue(self.restore(replace=True)["inboxes"][0]["action"].startswith("kept"))
                    self.assertEqual(self.filled(), head)
                else:
                    self.assertEqual(self.live.read_bytes(), b"readings of another program")
                    with self.assertRaisesRegex(StoreError, "move it to another folder"):
                        self.restore(replace=True)
            self.gone()

    def test_no_code_deletes_an_inbox(self):
        text = Path(recovery.__file__).read_text(encoding="utf-8")
        part = text[text.index("def _with_inboxes"):text.index("# --- backup ---")]
        self.assertEqual([line.strip() for line in part.splitlines() if "unlink" in line or "rmtree" in line or "os.remove" in line], ["draft.unlink(missing_ok=True)"])


if __name__ == "__main__":
    unittest.main()
