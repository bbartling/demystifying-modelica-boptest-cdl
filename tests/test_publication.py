"""A finished file gets its name in one step or not at all. Every caller of model_store._place_new, with a real second process at that moment.

On Linux the ways of the system itself are used; only a disk without hard links, or without any safe way, is made by letting these calls fail.
"""
from __future__ import annotations

import contextlib
import errno
import os
import sqlite3
import subprocess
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

from twin_server import model_store, model_workspace as ws, retention  # noqa: E402
from twin_server.model_store import ModelStore, StoreError, _place_new  # noqa: E402

REFUSED = (StoreError, OSError, retention.Refused)
POSIX = os.name != "nt"
WRITER = """
import sqlite3, sys
print("ready", flush=True)
for line in sys.stdin:
    try:
        db = sqlite3.connect(line.strip(), timeout=10)
        db.execute("CREATE TABLE theirs (v)")
        db.execute("INSERT INTO theirs VALUES ('keep')")
        db.commit()
        db.close()
        print("committed", flush=True)
    except Exception as exc:
        print("failed", exc, flush=True)
"""


def number(path):
    """The disk's own number of the file, to tell two files with the same content apart."""
    return os.stat(path).st_ino


class Base(unittest.TestCase):
    def setUp(self):
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        self.folder = Path(made.name)
        self.addCleanup(ws._verified.clear)
        ws._verified.clear()
        own = mock.patch.dict(os.environ, TWIN_MODEL_DB=str(self.folder / "store" / "models.db"))
        own.start()
        self.addCleanup(own.stop)

    def process(self, code, *args):
        p = subprocess.Popen([sys.executable, "-c", code, *map(str, args)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.communicate()))
        return p

    def writer(self):
        p = self.process(WRITER)
        self.assertEqual(p.stdout.readline(), "ready\n")

        def commit(path):
            p.stdin.write(f"{path}\n")
            p.stdin.flush()
            return p.stdout.readline().strip()
        return commit

    @contextlib.contextmanager
    def disk(self, kind, meanwhile=lambda target: None, code=errno.EPERM):
        """kind: "plain", "no links" or "no safe way". meanwhile(target) runs right before the step that gives the name."""
        def before(real):
            def step(source, target, *more, **named):
                meanwhile(Path(target))
                return real(source, target, *more, **named)
            return step
        with contextlib.ExitStack() as stack:
            if not POSIX:
                stack.enter_context(mock.patch.object(os, "rename", before(os.rename)))
            elif kind == "plain":
                stack.enter_context(mock.patch.object(os, "link", before(os.link)))
            else:
                stack.enter_context(mock.patch.object(os, "link", side_effect=OSError(code, os.strerror(code))))
                last = model_store._rename_new if kind == "no links" else mock.Mock(side_effect=OSError(errno.EINVAL, "no such way"))
                stack.enter_context(mock.patch.object(model_store, "_rename_new", before(last)))
            yield

    kinds = ("plain", "no links", "no safe way") if POSIX else ("plain",)

    def theirs(self, path):
        with contextlib.closing(sqlite3.connect(f"{Path(path).as_uri()}?mode=ro", uri=True)) as db:
            return db.execute("SELECT v FROM theirs").fetchall()

    def clean(self, folder, *names):
        """Only these files are in the folder: no temporary file of ours is left."""
        self.assertEqual(sorted(p.name for p in Path(folder).iterdir()), sorted(names))


class StepTests(Base):
    def test_a_new_file_and_a_taken_name(self):
        for kind in self.kinds[:2]:
            with self.subTest(kind), self.disk(kind):
                folder = self.folder / kind.replace(" ", "-")
                folder.mkdir()
                a, b = folder / "a", folder / "b"
                a.write_text("new")
                before = number(a)
                _place_new(a, b)
                self.assertEqual((b.read_text(), number(b), a.exists()), ("new", before, False))
                a.write_text("newer")
                with self.assertRaises(FileExistsError):
                    _place_new(a, b)
                self.assertEqual((a.read_text(), b.read_text()), ("newer", "new"))

    @unittest.skipUnless(POSIX, "Windows renames without replacing")
    def test_any_failure_of_a_link_never_shows_a_half_file(self):
        a, b = self.folder / "a", self.folder / "b"
        for code in (errno.EPERM, errno.EOPNOTSUPP, errno.EIO, errno.EMLINK, errno.ENOSPC, errno.EXDEV):
            with self.subTest(errno.errorcode[code]):
                a.write_text("new")
                seen = []
                with self.disk("no safe way", lambda target: seen.append(target.exists()), code), self.assertRaisesRegex(OSError, "without the risk of replacing"):
                    _place_new(a, b)
                self.assertEqual((seen, b.exists(), a.read_text()), ([False], False, "new"))
                with self.disk("no links", lambda target: seen.append(target.exists()), code):
                    _place_new(a, b)
                self.assertEqual((seen, b.read_text()), ([False, False], "new"))
                b.unlink()

    @unittest.skipUnless(POSIX, "Windows renames without replacing")
    def test_an_error_of_the_disk_itself_is_named_and_nothing_is_there(self):
        a, b = self.folder / "a", self.folder / "b"
        a.write_text("new")
        with self.disk("no links"), mock.patch.object(model_store, "_rename_new", side_effect=OSError(errno.EIO, "broken")), self.assertRaisesRegex(OSError, "broken"):
            _place_new(a, b)
        self.assertFalse(b.exists())

    def test_what_is_committed_under_the_name_is_never_lost(self):
        """No hook here: a second process writes to the name as fast as it can while files get that name."""
        ours = self.folder / "ours.db"
        with contextlib.closing(sqlite3.connect(ours)) as db:
            db.execute("CREATE TABLE ours (v)")
            db.commit()
        for kind in self.kinds[:2]:
            folder = self.folder / f"race-{kind.replace(' ', '-')}"
            folder.mkdir()
            p, count = self.process("""
import pathlib, sqlite3, sys, time
folder = pathlib.Path(sys.argv[1])
print("ready", flush=True)
for line in sys.stdin:
    name, wait = line.split()
    until = time.perf_counter() + float(wait)
    while time.perf_counter() < until:
        pass
    try:
        db = sqlite3.connect(folder / name, timeout=10)
        db.execute("CREATE TABLE theirs (v)")
        db.execute("INSERT INTO theirs VALUES ('keep')")
        db.commit()
        db.close()
        print("committed", flush=True)
    except sqlite3.Error as exc:
        print("failed", exc, flush=True)
""", folder), {"placed": 0, "refused": 0}
            self.assertEqual(p.stdout.readline(), "ready\n")
            wait, n = 0.0, 0  # below zero the other process waits
            with self.subTest(kind), self.disk(kind):
                while n < 60 or min(count.values()) < 10 and n < 3000:
                    n += 1
                    draft, target = folder / f"draft-{n}", folder / f"{n}.db"
                    draft.write_bytes(ours.read_bytes())
                    p.stdin.write(f"{target.name} {max(0.0, -wait):.6f}\n")
                    p.stdin.flush()
                    until = time.perf_counter() + wait
                    while time.perf_counter() < until:
                        pass
                    before = count["placed"]
                    try:
                        _place_new(draft, target)
                        count["placed"] += 1
                    except FileExistsError:
                        count["refused"] += 1
                    except PermissionError:  # Windows: the other process has it open
                        self.assertFalse(POSIX)
                        count["refused"] += 1
                    # Whoever came first comes a little later next time, so that both meet in the middle of the other one's work.
                    wait += 0.0001 if count["placed"] > before else -0.0001
                    said = p.stdout.readline().strip()
                    if said == "committed":
                        self.assertEqual(self.theirs(target), [("keep",)])
                    else:
                        self.assertTrue(said.startswith("failed"), said)
                self.assertGreaterEqual(min(count.values()), 10, count)

    def test_of_two_publishers_one_wins(self):
        code = f"""
import os, pathlib, sys, time
sys.path.insert(0, {str(APP)!r})
from twin_server import model_store
if sys.argv[3] == "no links":
    def link(*a): raise OSError(1, "no links")
    os.link = link
folder, me = pathlib.Path(sys.argv[1]), sys.argv[2]
print("ready", flush=True)
for line in sys.stdin:
    draft = folder / f"draft-{{me}}"
    draft.write_text(me * 1000)
    try:
        model_store._place_new(draft, folder / line.strip())
        print("won", flush=True)
    except FileExistsError:
        print("refused", flush=True)
"""
        for kind in self.kinds[:2]:
            folder = self.folder / f"two-{kind.replace(' ', '-')}"
            folder.mkdir()
            two = {me: self.process(code, folder, me, kind) for me in "ab"}
            for p in two.values():
                self.assertEqual(p.stdout.readline(), "ready\n", p.poll() is not None and p.stderr.read())
            for n in range(40):
                for p in two.values():
                    p.stdin.write(f"t{n}\n")
                    p.stdin.flush()
                said = {me: p.stdout.readline().strip() for me, p in two.items()}
                self.assertEqual(sorted(said.values()), ["refused", "won"])
                winner = next(me for me, word in said.items() if word == "won")
                self.assertEqual((folder / f"t{n}").read_text(), winner * 1000)

    @unittest.skipUnless(POSIX, "Windows renames in one step")
    def test_a_kill_around_the_step_leaves_no_name_or_a_whole_file(self):
        code = f"""
import os, pathlib, sys
sys.path.insert(0, {str(APP)!r})
from twin_server import model_store
def fail(*a): raise OSError(1, "no links")
die = lambda *a: os._exit(7)
kind, when = sys.argv[3:]
if kind == "no links": os.link = fail
if when == "before":
    if kind == "no links": model_store._rename_new = die
    else: os.link = die
else:
    model_store.sync_dir = die
    if kind == "plain": pathlib.Path.unlink = die
model_store._place_new(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]))
"""
        for kind in ("plain", "no links"):
            for when in ("before", "after"):
                with self.subTest(kind, when=when):
                    a, b = self.folder / f"a-{when}-{kind}", self.folder / f"b-{when}-{kind}"
                    a.write_text("whole")
                    self.assertEqual(self.process(code, a, b, kind, when).wait(60), 7)
                    self.assertEqual(b.read_text() if b.exists() else None, None if when == "before" else "whole")
                    if when == "before":
                        _place_new(a, b)  # the next try works
                        self.assertEqual(b.read_text(), "whole")


class CallerTests(Base):
    """Every place that gives a file its name this way."""

    CALLERS = [("live_storage.py", "_place_new(work / name, folder / name)"),  # tested in test_live_storage.py
               ("model_store.py", "_place_new(temp, out)"), ("model_store.py", "_place_new(temp, store.path)"),
               # tested in test_publication_archive.py
               ("recovery.py", "_place_new(draft, target)"), ("retention.py", "_place_new(draft, final)"), ("retention.py", "_place_new(draft, target)"),
               ("second_copy.py", "_place_new(work / row[\"name\"], target)")]  # tested in test_second_copy.py
    FOLDERS = [("live_storage.py", "_place_new_folder(work, target)"), ("recovery.py", "_place_new_folder(temp, out)")]

    def test_the_callers_are_the_ones_tested_here(self):
        lines = [(p.name, line.strip()) for p in (APP / "twin_server").rglob("*.py") for line in p.read_text(encoding="utf-8").splitlines() if "def " not in line]
        for name, known in (("_place_new(", self.CALLERS), ("_place_new_folder(", self.FOLDERS)):
            self.assertEqual(sorted(row for row in lines if name in row[1]), known)

    def callers(self):
        """name: (the target in a folder of its own, the call)"""
        store = ws.ensure_baseline()
        place = lambda name: (self.folder / name / "x.db", (self.folder / name).mkdir())[0]
        return {"backup": (place("backup"), store.backup), "downgrade": (place("downgrade"), store.downgrade_copy), "first start": (place("start"), self.first)}

    def first(self, target):
        with mock.patch.dict(os.environ, TWIN_MODEL_DB=str(target)):
            ws._verified.clear()
            try:
                return ws.ensure_baseline().verify()
            finally:
                ws._verified.clear()

    def test_a_database_that_somebody_commits_at_that_moment_stays(self):
        commit = self.writer()
        for name, (target, call) in self.callers().items():
            for kind in self.kinds:
                said = []
                with self.subTest(name, kind=kind):
                    with self.disk(kind, lambda t: said.append(commit(t))), self.assertRaises(REFUSED):
                        call(target)
                    self.assertEqual((said, self.theirs(target)), (["committed"], [("keep",)]))
                    self.clean(target.parent, *(["x.db", "x.db.lock"] if Path(f"{target}.lock").exists() else ["x.db"]))
                target.unlink()

    @unittest.skipUnless(POSIX, "Windows renames without replacing")
    def test_a_disk_without_links_works_and_one_without_a_safe_way_refuses(self):
        for name, (target, call) in self.callers().items():
            with self.subTest(name):
                with self.disk("no safe way"), self.assertRaisesRegex((StoreError, OSError), "without the risk of replacing"):
                    call(target)
                self.assertFalse(target.exists())
                with self.disk("no links"):
                    self.assertTrue(call(target))
                with contextlib.closing(sqlite3.connect(target)) as db:
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))

    def test_a_downgraded_copy_is_complete_before_it_has_its_name(self):
        store, out, seen = ws.ensure_baseline(), self.folder / "old.db", []
        with mock.patch.object(ModelStore, "_drop_unused_objects", lambda self, db: seen.append(out.exists())):
            self.assertEqual(store.downgrade_copy(out)["format"], 2)
        self.assertEqual((seen, ModelStore(out, backup=True).format()), ([False], 2))
        out.unlink()
        with mock.patch.object(ModelStore, "_drop_unused_objects", side_effect=StoreError("no")), self.assertRaises(StoreError):
            store.downgrade_copy(out)
        self.assertEqual(list(self.folder.glob("*old.db*")), [])

    def test_a_folder_that_somebody_makes_meanwhile_stays(self):
        for full in (False, True):
            temp, out = self.folder / f"temp-{full}", self.folder / f"out-{full}"
            for folder in (temp, out):
                folder.mkdir()
            (temp / "ours").write_text("ours")
            if full:
                (out / "theirs").write_text("theirs")
            before = number(out)
            with self.assertRaises(OSError):
                model_store._place_new_folder(temp, out)
            if full and POSIX:
                with mock.patch.object(model_store, "_rename_new", side_effect=OSError(errno.EINVAL, "no such way")), self.assertRaises(OSError):
                    model_store._place_new_folder(temp, out)
            self.assertEqual((number(out), sorted(p.name for p in out.iterdir())), (before, ["theirs"] if full else []))
            model_store._place_new_folder(temp, self.folder / f"new-{full}")
            self.assertTrue((self.folder / f"new-{full}" / "ours").exists())


if __name__ == "__main__":
    unittest.main()
