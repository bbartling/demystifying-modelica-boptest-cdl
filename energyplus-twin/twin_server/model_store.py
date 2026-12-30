"""Durable model revisions: one SQLite file, separate from the run database.

What is kept apart:
  objects       immutable model text, addressed by SHA-256
  versions      models that were published at least once (or are the scored original)
  candidates    staged text that is not in use, with the token of the model it was based on
  publications  append-only log; the row with the highest revision is the active model
  pins          models that a stored run used; pruning keeps them
  *_inputs      other files that belong to a run, a publication or a candidate, such as the weather file and the run manifest
  reports       results of the checks of a model with a weather file on one EnergyPlus build
  imports       models that came from outside: the original files, where they are from, and what was found

A publication is one transaction, so a crash leaves the previous revision active. Any existing file that does not verify is
an error: nothing here falls back to the bundled house. A token names one state of the active model: "<generation>.<revision>".
Every restore starts a new generation, so a token from before it never fits again. Restore itself is in recovery.py.
"""
from __future__ import annotations

import contextlib
import ctypes
import errno
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Literal, Mapping

from . import snapshot

APPLICATION_ID = 0x0B7D5EED
FORMAT = 3
READABLE = (2, 3)  # an older store is upgraded in one transaction, after a backup of it (model_workspace.upgrade_store)
VERSION_ID = re.compile(r"[0-9a-f]{12}")
SHA256 = re.compile(r"[0-9a-f]{64}")
SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE objects (sha256 TEXT PRIMARY KEY, content BLOB NOT NULL);
CREATE TABLE versions (id TEXT PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE REFERENCES objects (sha256),
                       created_at TEXT NOT NULL, note TEXT NOT NULL, source TEXT NOT NULL);
CREATE TABLE candidates (id TEXT PRIMARY KEY, sha256 TEXT NOT NULL REFERENCES objects (sha256),
                         base_token TEXT NOT NULL, created_at TEXT NOT NULL, note TEXT NOT NULL);
CREATE TABLE publications (revision INTEGER PRIMARY KEY AUTOINCREMENT, version_id TEXT NOT NULL, sha256 TEXT NOT NULL,
                           published_at TEXT NOT NULL, action TEXT NOT NULL, note TEXT NOT NULL);
CREATE TABLE pins (run_id TEXT PRIMARY KEY, sha256 TEXT NOT NULL REFERENCES objects (sha256));
CREATE TRIGGER objects_immutable BEFORE UPDATE ON objects BEGIN SELECT RAISE(ABORT, 'model content is immutable'); END;
CREATE TRIGGER versions_immutable BEFORE UPDATE ON versions BEGIN SELECT RAISE(ABORT, 'model versions are immutable'); END;
CREATE TRIGGER publications_no_update BEFORE UPDATE ON publications BEGIN SELECT RAISE(ABORT, 'the publication log is append-only'); END;
CREATE TRIGGER publications_no_delete BEFORE DELETE ON publications BEGIN SELECT RAISE(ABORT, 'the publication log is append-only'); END;
"""
# Added by format 3. One statement each, so that the upgrade can run in the transaction that also sets the format.
SCHEMA_3 = (
    "CREATE TABLE run_inputs (run_id TEXT NOT NULL, name TEXT NOT NULL, sha256 TEXT NOT NULL REFERENCES objects (sha256), PRIMARY KEY (run_id, name))",
    "CREATE TABLE publication_inputs (revision INTEGER NOT NULL, name TEXT NOT NULL, sha256 TEXT NOT NULL REFERENCES objects (sha256), PRIMARY KEY (revision, name))",
    "CREATE TABLE candidate_inputs (candidate_id TEXT NOT NULL, name TEXT NOT NULL, sha256 TEXT NOT NULL REFERENCES objects (sha256), PRIMARY KEY (candidate_id, name))",
    "CREATE TABLE reports (sha256 TEXT NOT NULL, weather TEXT NOT NULL, engine TEXT NOT NULL, created_at TEXT NOT NULL, ok INTEGER NOT NULL, doc TEXT NOT NULL, "
    "PRIMARY KEY (sha256, weather, engine))",
    "CREATE TABLE imports (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, doc TEXT NOT NULL)",
    "CREATE TABLE import_files (import_id TEXT NOT NULL, name TEXT NOT NULL, sha256 TEXT NOT NULL REFERENCES objects (sha256), PRIMARY KEY (import_id, name))",
    "CREATE TRIGGER run_inputs_immutable BEFORE UPDATE ON run_inputs BEGIN SELECT RAISE(ABORT, 'run inputs are immutable'); END",
    "CREATE TRIGGER publication_inputs_immutable BEFORE UPDATE ON publication_inputs BEGIN SELECT RAISE(ABORT, 'publication inputs are immutable'); END",
)
TABLES_3 = ("run_inputs", "publication_inputs", "candidate_inputs", "reports", "imports", "import_files")
WEATHER = "weather.epw"
MANIFEST = "manifest.json"


class StoreError(RuntimeError):
    """The model store is unreadable, damaged, full or belongs to something else."""


class StaleRevision(Exception):
    """The active model changed after the caller last looked."""


def utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sync_file(path: Path) -> None:
    with open(path, "rb+") as handle:
        os.fsync(handle.fileno())


def copy_database(source: Path, target: Path) -> None:
    """Consistent copy of a SQLite file that may be in use. The target must be new."""
    os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    try:
        with contextlib.closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True, timeout=10)) as db, \
                contextlib.closing(sqlite3.connect(target)) as copy:
            db.backup(copy)
            copy.execute("PRAGMA journal_mode=DELETE")  # one plain file, readable from a read-only folder
    except sqlite3.Error as exc:
        target.unlink(missing_ok=True)
        raise StoreError(f"cannot copy {source}: {exc}") from exc


def sync_dir(folder: Path) -> None:
    if os.name == "nt":
        return
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


NO_SUCH_STEP = (errno.ENOSYS, errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP)


def _rename_new(temp: Path, target: Path) -> None:
    """Rename in one step that fails if the target exists. For systems where os.rename replaces a file."""
    libc = ctypes.CDLL(None, use_errno=True)
    source, place = os.fsencode(temp), os.fsencode(target)
    if hasattr(libc, "renameat2"):  # Linux
        failed = libc.renameat2(ctypes.c_int(-100), source, ctypes.c_int(-100), place, ctypes.c_uint(1))  # AT_FDCWD, RENAME_NOREPLACE
    elif hasattr(libc, "renamex_np"):  # macOS
        failed = libc.renamex_np(source, place, ctypes.c_uint(4))  # RENAME_EXCL
    else:
        raise OSError(errno.ENOSYS, os.strerror(errno.ENOSYS))
    if failed:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(target))  # EEXIST becomes FileExistsError


def _place_new(temp: Path, target: Path) -> None:
    """Give a finished file its name, never over an existing file and never by way of an empty or half file under that name.

    Each way is one step of the system. Where the disk offers none, this refuses and the target stays as it is. A check before an ordinary
    rename, or an empty file that reserves the name, is not enough: another program can write between two steps.
    An error after the file has its name leaves it there, complete. Somebody may use it already, so only a caller that knows better removes it.
    """
    if os.name == "nt":
        os.rename(temp, target)  # refuses an existing target on Windows
        return
    try:
        os.link(temp, target)
    except FileExistsError:
        raise
    except OSError as link:  # a disk without hard links, such as a USB stick
        try:
            _rename_new(temp, target)
        except FileExistsError:
            raise
        except OSError as exc:
            if exc.errno not in NO_SUCH_STEP:
                raise
            raise OSError(link.errno or errno.ENOTSUP, f"this disk can not name a new file without the risk of replacing another one ({link.strerror or link}); nothing was put there, use a folder on another disk") from exc
    else:
        with contextlib.suppress(OSError):  # a second name of the same file; every caller removes its own temporary names
            temp.unlink()
    sync_dir(target.parent)


def _place_new_folder(temp: Path, target: Path) -> None:
    """The same for a folder. Where the disk has no such step an ordinary rename is used, which can replace an empty folder and nothing else."""
    if os.name == "nt":
        os.rename(temp, target)
    else:
        try:
            _rename_new(temp, target)
        except OSError as exc:
            if exc.errno not in NO_SUCH_STEP:
                raise
            os.rename(temp, target)
    sync_dir(target.parent)


class ModelStore:
    def __init__(self, path: Path | str, expected_id: str | None = None, backup: bool = False):
        """expected_id: refuse any other store found at the path later. backup: also accept a file made by backup()."""
        self.path, self.expected_id, self.accept_backup = Path(path), expected_id, backup

    # --- connection ----------------------------------------------------------------------------
    @contextlib.contextmanager
    def _open(self, write: bool = False, mode: str = "rw") -> Iterator[sqlite3.Connection]:
        """One short connection per operation. mode=rw never creates a file, and recovers an interrupted write."""
        db = None
        try:
            db = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode={mode}", uri=True, timeout=10, isolation_level=None)
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=EXTRA")
            self._check_format(db)
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.execute("COMMIT")
        except sqlite3.Error as exc:
            raise StoreError(f"model store {self.path}: {exc}") from exc
        finally:
            if db is not None:
                db.close()  # an open transaction is rolled back

    def _check_format(self, db: sqlite3.Connection) -> None:
        app, version = (db.execute(f"PRAGMA {name}").fetchone()[0] for name in ("application_id", "user_version"))
        if app != APPLICATION_ID:
            raise StoreError(f"{self.path} exists but is not a model store; restore a backup or move the file away")
        if version not in READABLE:
            raise StoreError(f"{self.path} has store format {version}; this server reads format {' and '.join(map(str, READABLE))}")
        if not self.accept_backup and self._meta(db, "kind") != "live":
            raise StoreError(f"{self.path} is a backup copy; put it in place with 'model-restore'")
        if self.expected_id and self._meta(db, "store_id") != self.expected_id:
            raise StoreError(f"{self.path} was exchanged for another model store while it was in use")

    # --- create, verify, copy ------------------------------------------------------------------
    @classmethod
    def create(cls, path: Path | str, scored: str, versions: Iterable[dict[str, Any]] = (), active: str | None = None,
               action: str = "seed", note: str = "scored original") -> "ModelStore":
        """Build a complete store beside the target, then give it its name in one step. Never replaces a file."""
        store = cls(path)
        store.path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=f".{store.path.name}.", dir=store.path.parent)
        os.close(fd)
        temp = Path(name)
        try:
            with contextlib.closing(sqlite3.connect(temp, isolation_level=None)) as db:
                db.executescript(f"PRAGMA application_id={APPLICATION_ID}; PRAGMA user_version={FORMAT}; PRAGMA synchronous=EXTRA;")
                db.executescript("BEGIN;" + SCHEMA)
                for statement in SCHEMA_3:
                    db.execute(statement)
                db.executemany("INSERT INTO meta VALUES (?, ?)", [
                    ("store_id", str(uuid.uuid4())), ("generation", uuid.uuid4().hex[:12]), ("kind", "live"), ("created_at", utc())])
                cls._add_version(db, scored, "baseline", "calibration")
                for v in versions:
                    cls._add_version(db, v["text"], v["note"], v["source"], v["created_at"])
                cls._publish(db, active if active is not None else scored, action, note)
                db.execute("COMMIT")
            cls(temp).verify()
            _place_new(temp, store.path)
        except FileExistsError:
            pass  # another process finished first; its store is used
        except (sqlite3.Error, OSError) as exc:
            raise StoreError(f"cannot create the model store {store.path}: {exc}") from exc
        finally:
            temp.unlink(missing_ok=True)
        return store

    def verify(self, mode: str = "rw") -> dict[str, Any]:
        """Check the whole file: SQLite structure, every content hash, every reference and the active revision."""
        with self._open(mode=mode) as db:
            problems = [r[0] for r in db.execute("PRAGMA integrity_check") if r[0] != "ok"]
            problems += [f"broken reference in {r[0]}" for r in db.execute("PRAGMA foreign_key_check")]
            for sha, content in db.execute("SELECT sha256, content FROM objects"):
                if not isinstance(content, bytes) or hashlib.sha256(content).hexdigest() != sha:
                    problems.append(f"content of {sha[:12]} does not match its SHA-256")
            problems += [f"version {i} does not match its SHA-256" for i, sha in db.execute("SELECT id, sha256 FROM versions") if sha[:12] != i]
            for revision, vid, sha in db.execute("SELECT revision, version_id, sha256 FROM publications"):
                # The version itself may have been pruned; the record must still be well formed.
                if not SHA256.fullmatch(str(sha)) or str(sha)[:12] != vid:
                    problems.append(f"publication {revision} names version {vid!r}, which is not the id of its SHA-256")
            if problems:
                raise StoreError(f"model store {self.path} is damaged: " + "; ".join(problems[:5]))
            active = self._active(db)
            count = lambda table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            return {"path": str(self.path), "store_id": self._meta(db, "store_id"), "format": self._format(db), "active": active, "versions": count("versions"),
                    "candidates": count("candidates"), "publications": count("publications"), "pinned_runs": count("pins")}

    def backup(self, out: Path | str) -> dict[str, Any]:
        """Consistent copy of a store that may be in use. Refuses an existing file."""
        return self._backup(Path(out), lambda copy: {})

    def _backup(self, out: Path, change: Callable[["ModelStore"], dict[str, Any]]) -> dict[str, Any]:
        """change: what is done to the copy before it gets its name. From then on it belongs to everybody and is not touched."""
        if out.exists():
            raise FileExistsError(f"{out} already exists")
        temp = out.with_name(f".{out.name}.{uuid.uuid4().hex}")
        with self._open():
            pass  # completes the transaction of a writer that was killed; a read-only copy could not
        try:
            self.copy_to(temp)
            copy = ModelStore(temp, backup=True)
            with copy._open(write=True) as db:
                db.execute("UPDATE meta SET value = 'backup' WHERE key = 'kind'")
            more = change(copy)
            info = copy.verify()
            _place_new(temp, out)
        finally:
            temp.unlink(missing_ok=True)
        return {**info, "path": str(out), **more}

    def copy_to(self, target: Path) -> None:
        with self._open(mode="ro"):
            pass  # the source must be a model store
        copy_database(self.path, target)

    def begin_new_generation(self, runs: dict[str, str] | None, manifests: dict[str, str] | None = None) -> None:
        """In a prepared restore: end every token handed out before, and rebuild the pins from the stored runs."""
        with self._open(write=True) as db:
            db.execute("UPDATE meta SET value = ? WHERE key = 'generation'", (uuid.uuid4().hex[:12],))
            db.execute("UPDATE meta SET value = 'live' WHERE key = 'kind'")
            if runs is not None:
                db.execute("DELETE FROM pins")
                self._pin(db, runs)
                if self._format(db) > 2:
                    db.execute("DELETE FROM run_inputs")
                    self._pin_inputs(db, manifests or {})

    # --- format ----------------------------------------------------------------------------------
    @staticmethod
    def _format(db: sqlite3.Connection) -> int:
        return db.execute("PRAGMA user_version").fetchone()[0]

    def format(self) -> int:
        with self._open() as db:
            return self._format(db)

    def upgrade(self) -> None:
        """Format 2 to 3: only adds tables. All or nothing."""
        with self._open(write=True) as db:
            if self._format(db) == 2:
                for statement in SCHEMA_3:
                    db.execute(statement)
                db.execute(f"PRAGMA user_version={FORMAT}")

    def downgrade_copy(self, out: Path | str) -> dict[str, Any]:
        """A backup of this store that a server of format 2 can restore. Says what that server can not know."""
        def older(copy: ModelStore) -> dict[str, Any]:
            if copy.format() == 2:
                return {"left_out": {}}
            with copy._open(write=True) as db:
                count = lambda table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                lost = {table: count(table) for table in TABLES_3}
                if self._inputs(db, "publication_inputs", "revision", self._active(db)["revision"]):
                    raise StoreError("the active model has its own weather file, which format 2 can not hold; publish a model without one first")
                for table in TABLES_3:
                    db.execute(f"DROP TABLE {table}")
                db.execute("PRAGMA user_version=2")
                self._drop_unused_objects(db)
            return {"left_out": {k: v for k, v in lost.items() if v}}
        return self._backup(Path(out), older)

    # --- read ----------------------------------------------------------------------------------
    @staticmethod
    def _meta(db: sqlite3.Connection, key: str) -> str:
        row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        if row is None:
            raise StoreError(f"the model store has no {key} record")
        return row[0]

    @classmethod
    def _active(cls, db: sqlite3.Connection) -> dict[str, Any]:
        row = db.execute("SELECT p.revision, p.version_id, p.sha256, p.published_at, v.id FROM publications p "
                         "LEFT JOIN versions v ON v.sha256 = p.sha256 AND v.id = p.version_id ORDER BY p.revision DESC LIMIT 1").fetchone()
        if row is None or row[4] is None:
            raise StoreError("the model store has no usable active revision")
        weather = cls._inputs(db, "publication_inputs", "revision", row[0]).get(WEATHER)
        return {**dict(zip(("revision", "version_id", "sha256", "published_at"), row)), "token": f"{cls._meta(db, 'generation')}.{row[0]}",
                **({"weather_sha256": weather} if weather else {})}

    @classmethod
    def _content(cls, db: sqlite3.Connection, sha: str) -> str:
        return cls._bytes(db, sha).decode("utf-8")

    @staticmethod
    def _inputs(db: sqlite3.Connection, table: str, key: str, value: Any) -> dict[str, str]:
        if ModelStore._format(db) < 3:
            return {}
        return dict(db.execute(f"SELECT name, sha256 FROM {table} WHERE {key} = ?", (value,)).fetchall())

    @staticmethod
    def _bytes(db: sqlite3.Connection, sha: str) -> bytes:
        row = db.execute("SELECT content FROM objects WHERE sha256 = ?", (sha,)).fetchone()
        if row is None:
            raise KeyError(f"no model content {sha[:12]}")
        if not isinstance(row[0], bytes) or hashlib.sha256(row[0]).hexdigest() != sha:
            raise StoreError(f"model content {sha[:12]} does not match its SHA-256")
        return row[0]

    def store_id(self) -> str:
        with self._open() as db:
            return self._meta(db, "store_id")

    def available(self, mode: str = "rw") -> set[str]:
        """SHA-256 of every model text in the store."""
        with self._open(mode=mode) as db:
            return {sha for (sha,) in db.execute("SELECT sha256 FROM objects")}

    def active(self) -> tuple[dict[str, Any], str]:
        """The active revision and its text, from one snapshot."""
        with self._open() as db:
            active = self._active(db)
            return active, self._content(db, active["sha256"])

    def snapshot(self, selector: str) -> snapshot.Snapshot:
        """Text and weather file of 'active', a version id, revision:<n>, candidate:<id> or run:<id>, from one transaction."""
        kind, _, key = selector.partition(":")
        with self._open() as db:
            token = self._active(db)["token"]

            def build(kind: str, sha: str, weather: str | None, rule: str, revision: int | None = None, others: tuple = ()) -> snapshot.Snapshot:
                return snapshot.of(selector, kind, self._content(db, sha), weather=self._bytes(db, weather) if weather else None, weather_sha256=weather, weather_rule=rule, token=token,
                                   revision=revision, other_weather=others)

            weather_at = lambda revision: self._inputs(db, "publication_inputs", "revision", revision).get(WEATHER)
            if selector == "active":
                now = self._active(db)
                return build("active", now["sha256"], now.get("weather_sha256"), "publication", now["revision"])
            if kind == "candidate" and key:
                return build("candidate", self._candidate(db, key)[0], self._inputs(db, "candidate_inputs", "candidate_id", key).get(WEATHER), "candidate")
            if kind == "run" and key:
                row = db.execute("SELECT sha256 FROM pins WHERE run_id = ?", (key,)).fetchone()
                if row is None:
                    raise KeyError(f"no stored model for run {key}")
                weather = self._inputs(db, "run_inputs", "run_id", key).get(WEATHER)
                return build("run", row[0], weather, "run" if weather else "unrecorded")
            if kind == "revision" and key:
                row = db.execute("SELECT revision, sha256 FROM publications WHERE revision = ?", (int(key),)).fetchone() if key.isdecimal() and len(key) < 16 else None
                if row is None:
                    raise KeyError(f"no such revision {key}")
                return build("revision", row[1], weather_at(row[0]), "publication", row[0])
            sha = self._version(db, selector)["sha256"]
            log = [(r, weather_at(r)) for (r,) in db.execute("SELECT revision FROM publications WHERE sha256 = ? ORDER BY revision", (sha,)).fetchall()]
            if not log:
                return build("version", sha, None, "never_published")
            last, weather = log[-1]
            return build("version", sha, weather, "last_publication", last, tuple(sorted({w for _, w in log} - {weather}, key=str)))

    def content(self, sha: str) -> str:
        with self._open() as db:
            return self._content(db, sha)

    def blob(self, sha: str) -> bytes:
        with self._open() as db:
            return self._bytes(db, sha)

    def version(self, version_id: str) -> tuple[dict[str, Any], str]:
        with self._open() as db:
            row = self._version(db, version_id)
            return row, self._content(db, row["sha256"])

    @staticmethod
    def _version(db: sqlite3.Connection, version_id: str) -> dict[str, Any]:
        row = db.execute("SELECT id, sha256, created_at, note, source FROM versions WHERE id = ?", (version_id,)).fetchone() \
            if VERSION_ID.fullmatch(version_id) else None
        if row is None:
            raise KeyError(f"no such version {version_id}")
        return dict(zip(("id", "sha256", "created_at", "note", "source"), row))

    def history(self) -> dict[str, Any]:
        with self._open() as db:
            versions = db.execute("SELECT id, sha256, created_at, note, source FROM versions ORDER BY rowid").fetchall()
            log = db.execute("SELECT revision, version_id, sha256, published_at, action, note FROM publications ORDER BY revision").fetchall()
            return {"active": self._active(db),
                    "versions": [dict(zip(("id", "sha256", "created_at", "note", "source"), r)) for r in versions],
                    "publications": [dict(zip(("revision", "version_id", "sha256", "published_at", "action", "note"), r)) for r in log]}

    # --- write ---------------------------------------------------------------------------------
    @staticmethod
    def _put_object(db: sqlite3.Connection, text: str | bytes) -> str:
        """Add the text, or reuse the stored copy after comparing it, so that a damaged copy never becomes active."""
        content = text.encode("utf-8") if isinstance(text, str) else text
        sha = hashlib.sha256(content).hexdigest()
        old = db.execute("SELECT content FROM objects WHERE sha256 = ?", (sha,)).fetchone()
        if old is None:
            db.execute("INSERT INTO objects VALUES (?, ?)", (sha, content))
        elif old[0] != content:
            raise StoreError(f"the stored copy of model {sha[:12]} is damaged; nothing was changed. Restore a backup")
        return sha

    @classmethod
    def _add_version(cls, db: sqlite3.Connection, text: str, note: str, source: str, created_at: str | None = None) -> str:
        sha = cls._put_object(db, text)
        old = db.execute("SELECT sha256 FROM versions WHERE id = ?", (sha[:12],)).fetchone()
        if old is None:
            db.execute("INSERT INTO versions VALUES (?, ?, ?, ?, ?)", (sha[:12], sha, created_at or utc(), note, source))
        elif old[0] != sha:
            raise ValueError(f"version id {sha[:12]} is already used by other content")
        return sha

    @staticmethod
    def _publish(db: sqlite3.Connection, text: str, action: str, note: str) -> None:
        sha = digest(text)
        db.execute("INSERT INTO publications (version_id, sha256, published_at, action, note) VALUES (?, ?, ?, ?, ?)",
                   (sha[:12], sha, utc(), action, note))

    def _switch(self, db: sqlite3.Connection, text: str, action: str, note: str, source: str, expected: str | None, weather: str | None = None) -> dict[str, Any]:
        before = self._active(db)
        self._check_token(before, expected)
        sha = self._put_object(db, text)
        if sha == before["sha256"] and weather == before.get("weather_sha256"):
            return {"applied": False, "version_id": sha[:12], "sha256": sha, "revision": before["revision"], "token": before["token"], "message": "unchanged"}
        self._add_version(db, text, note, source)
        self._publish(db, text, action, note)
        if weather:
            db.execute("INSERT INTO publication_inputs SELECT max(revision), ?, ? FROM publications", (WEATHER, weather))
        after = self._active(db)
        return {"applied": True, "version_id": sha[:12], "sha256": sha, "revision": after["revision"], "token": after["token"],
                "previous_sha256": before["sha256"]}

    @staticmethod
    def _check_token(active: dict[str, Any], expected: str | None) -> None:
        if expected is not None and expected != active["token"]:
            raise StaleRevision(f"the active model is now {active['token']}, not {expected}; read it again (active_token in the history)")

    def publish(self, text: str, note: str, source: str = "api", expected: str | None = None, weather: str | None = None) -> dict[str, Any]:
        """Add the text and make it active, or change nothing. weather is the SHA-256 of a stored weather file; None means the one of the house."""
        with self._open(write=True) as db:
            return self._switch(db, text, "apply", note, source, expected, weather)

    def revert(self, snap: snapshot.Snapshot, expected: str | None = None) -> dict[str, Any]:
        """Make exactly this pair active again, the one that was checked. Later publications of the same text do not change it."""
        with self._open(write=True) as db:
            if snap.weather is not None:
                self._put_object(db, snap.weather)
            return self._switch(db, snap.text, "revert", f"revert to {snap.selector}", "api", expected, snap.weather_sha256)

    def import_versions(self, versions: Iterable[dict[str, Any]], active: str) -> None:
        """Add older revisions to a store that holds only the scored original."""
        with self._open(write=True) as db:
            if db.execute("SELECT count(*) FROM versions").fetchone()[0] > 1:
                raise StoreError(f"{self.path} already has other revisions")
            for v in versions:
                self._add_version(db, v["text"], v["note"], v["source"], v["created_at"])
            self._publish(db, active, "import", "imported from an older file workspace")

    def keep(self, text: str, note: str, source: str) -> None:
        """Store a version without making it active."""
        with self._open(write=True) as db:
            self._add_version(db, text, note, source)

    def stage(self, text: str, note: str, expected: str | None = None, weather: bytes | None = None) -> dict[str, Any]:
        with self._open(write=True) as db:
            active = self._active(db)
            self._check_token(active, expected)
            row = (str(uuid.uuid4()), self._put_object(db, text), active["token"], utc(), note)
            db.execute("INSERT INTO candidates VALUES (?, ?, ?, ?, ?)", row)
            out = dict(zip(("id", "sha256", "base_token", "created_at", "note"), row))
            if weather is not None:
                out["weather_sha256"] = self._put_object(db, weather)
                db.execute("INSERT INTO candidate_inputs VALUES (?, ?, ?)", (row[0], WEATHER, out["weather_sha256"]))
            return out

    def candidates(self) -> list[dict[str, Any]]:
        with self._open() as db:
            rows = db.execute("SELECT id, sha256, base_token, created_at, note FROM candidates ORDER BY rowid").fetchall()
            inputs = {r[0]: self._inputs(db, "candidate_inputs", "candidate_id", r[0]).get(WEATHER) for r in rows}
            return [{**dict(zip(("id", "sha256", "base_token", "created_at", "note"), r)), **({"weather_sha256": inputs[r[0]]} if inputs[r[0]] else {})} for r in rows]

    @staticmethod
    def _candidate(db: sqlite3.Connection, candidate_id: str) -> tuple:
        row = db.execute("SELECT sha256, base_token, note FROM candidates WHERE id = ?", (candidate_id,)).fetchone()
        if row is None:
            raise KeyError(f"no such candidate {candidate_id}")
        return row

    def candidate_text(self, candidate_id: str) -> str:
        with self._open() as db:
            return self._content(db, self._candidate(db, candidate_id)[0])

    def candidate_weather(self, candidate_id: str) -> str | None:
        with self._open() as db:
            return self._inputs(db, "candidate_inputs", "candidate_id", candidate_id).get(WEATHER)

    def publish_candidate(self, candidate_id: str) -> dict[str, Any]:
        """Publish on the model the candidate was staged on. After another publication or a restore it is refused and kept."""
        with self._open(write=True) as db:
            sha, base, note = self._candidate(db, candidate_id)
            weather = self._inputs(db, "candidate_inputs", "candidate_id", candidate_id).get(WEATHER)
            answer = self._switch(db, self._content(db, sha), "publish", note, "candidate", base, weather)
            self._delete_candidate(db, candidate_id)
            return {**answer, "candidate_id": candidate_id}

    def discard_candidate(self, candidate_id: str) -> None:
        with self._open(write=True) as db:
            self._candidate(db, candidate_id)
            self._delete_candidate(db, candidate_id)
            self._drop_unused_objects(db)

    def _delete_candidate(self, db: sqlite3.Connection, candidate_id: str) -> None:
        db.execute("DELETE FROM candidates WHERE id = ?", (candidate_id,))
        if self._format(db) > 2:
            db.execute("DELETE FROM candidate_inputs WHERE candidate_id = ?", (candidate_id,))

    # --- checks and imports ----------------------------------------------------------------------
    def setting(self, key: str) -> dict[str, Any] | None:
        """A choice of a person that belongs to the building and not to one text: `surface_points` (selection.py) or `flow_layout`."""
        with self._open() as db:
            row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def set_setting(self, key: Literal["surface_points", "flow_layout"], change: Callable[[dict[str, Any]], Mapping[str, Any]]) -> dict[str, Any]:
        """change gets what is stored and gives what is to be stored, in one transaction."""
        with self._open(write=True) as db:
            row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            doc = {**change(json.loads(row[0]) if row else {}), "decided_at": utc()}
            db.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value", (key, json.dumps(doc)))
        return doc

    def report(self, sha: str, weather: str, engine: str) -> dict[str, Any] | None:
        with self._open() as db:
            row = db.execute("SELECT doc FROM reports WHERE sha256 = ? AND weather = ? AND engine = ?", (sha, weather, engine)).fetchone()
            return json.loads(row[0]) if row else None

    def add_report(self, sha: str, weather: str, engine: str, ok: bool, doc: dict[str, Any]) -> None:
        with self._open(write=True) as db:
            db.execute("INSERT OR REPLACE INTO reports VALUES (?, ?, ?, ?, ?, ?)", (sha, weather, engine, utc(), int(ok), json.dumps(doc)))

    def add_import(self, doc: dict[str, Any], files: dict[str, bytes]) -> dict[str, Any]:
        """Keep the original bytes and what is known about them. Nothing becomes active."""
        with self._open(write=True) as db:
            row = {"id": str(uuid.uuid4()), "created_at": utc(), **doc, "files": {name: {"sha256": self._put_object(db, data), "bytes": len(data)} for name, data in files.items()}}
            db.execute("INSERT INTO imports VALUES (?, ?, ?)", (row["id"], row["created_at"], json.dumps(row)))
            db.executemany("INSERT INTO import_files VALUES (?, ?, ?)", [(row["id"], name, f["sha256"]) for name, f in row["files"].items()])
            return row

    def update_import(self, import_id: str, **changes: Any) -> dict[str, Any]:
        with self._open(write=True) as db:
            doc = {**self._import(db, import_id), **changes}
            db.execute("UPDATE imports SET doc = ? WHERE id = ?", (json.dumps(doc), import_id))
            return doc

    def add_conversion(self, import_id: str, result: Mapping[str, Any], name: str, data: bytes) -> dict[str, Any]:
        """Keep a converted text beside the original files, with the record of how it was made. The original stays as it is."""
        with self._open(write=True) as db:
            doc = self._import(db, import_id)
            if name in doc["files"] or (doc.get("conversion") or {}).get("file"):
                raise ValueError("this import has a converted text already")
            row = {"sha256": self._put_object(db, data), "bytes": len(data)}
            db.execute("INSERT INTO import_files VALUES (?, ?, ?)", (import_id, name, row["sha256"]))
            doc = {**doc, "conversion": dict(result), "derived_files": {**doc.get("derived_files", {}), name: row}}
            db.execute("UPDATE imports SET doc = ? WHERE id = ?", (json.dumps(doc), import_id))
            return doc

    def add_receipt(self, import_id: str, receipt: Mapping[str, Any], verified: Mapping[str, Any], note: str, files: Mapping[str, bytes]) -> dict[str, Any]:
        """Add the result of a check. Earlier receipts stay as they are. `files`: what was simulated and is not an original of the import.

        Each receipt gets the next number of this store in the same transaction, because times are whole seconds. The number stays outside
        the receipt, whose id is the hash of its content. Receipts of earlier versions have none, and none is made up for them.
        """
        with self._open(write=True) as db:
            doc = self._import(db, import_id)
            cal = doc["calibration"]
            old = cal.get("verified")  # one without a receipt, from an older version, would be lost
            bare = [dict(old)] if old and (old.get("checked_at"), old.get("case_sha256")) not in {(r["checked_at"], r["case_sha256"]) for r in cal.get("receipts", ())} else []
            for name, data in files.items():
                row = {"sha256": self._put_object(db, data), "bytes": len(data)}
                doc["check_files"] = {**doc.get("check_files", {}), name: row}
                db.execute("INSERT OR IGNORE INTO import_files VALUES (?, ?, ?)", (import_id, name, row["sha256"]))
            doc["calibration"] = {**cal, "status": "verified" if receipt["result"]["pass"] else "not_reproduced", "verified": dict(verified), "receipts": [*cal.get("receipts", ()), dict(receipt)], "receipt_order": {**cal.get("receipt_order", {}), receipt["id"]: self._next_receipt(db)}, "without_receipt": [*cal.get("without_receipt", ()), *bare], "note": note}
            db.execute("UPDATE imports SET doc = ? WHERE id = ?", (json.dumps(doc), import_id))
            return doc

    @staticmethod
    def _next_receipt(db: sqlite3.Connection) -> int:
        row = db.execute("SELECT value FROM meta WHERE key = 'receipt_order'").fetchone()
        number = int(row[0]) + 1 if row else 1
        db.execute("INSERT OR REPLACE INTO meta VALUES ('receipt_order', ?)", (str(number),))
        return number

    @staticmethod
    def _import(db: sqlite3.Connection, import_id: str) -> dict[str, Any]:
        row = db.execute("SELECT doc FROM imports WHERE id = ?", (import_id,)).fetchone()
        if row is None:
            raise KeyError(f"no such import {import_id}")
        return json.loads(row[0])

    def imported(self, import_id: str) -> dict[str, Any]:
        with self._open() as db:
            return self._import(db, import_id)

    def imports(self) -> list[dict[str, Any]]:
        with self._open() as db:
            return [json.loads(doc) for (doc,) in db.execute("SELECT doc FROM imports ORDER BY rowid")]

    def import_file(self, import_id: str, name: str) -> bytes:
        with self._open() as db:
            row = db.execute("SELECT sha256 FROM import_files WHERE import_id = ? AND name = ?", (import_id, name)).fetchone()
            if row is None:
                raise KeyError(f"import {import_id} has no file {name}")
            return self._bytes(db, row[0])

    def delete_import(self, import_id: str) -> None:
        """Remove the record and the original files that nothing else uses."""
        with self._open(write=True) as db:
            self._import(db, import_id)
            db.execute("DELETE FROM import_files WHERE import_id = ?", (import_id,))
            db.execute("DELETE FROM imports WHERE id = ?", (import_id,))
            self._drop_unused_objects(db)

    # --- runs and pruning ----------------------------------------------------------------------
    def pin_active(self, run_id: str) -> dict[str, Any]:
        """Tie a run to the model that is active now, in the same transaction that reads it."""
        with self._open(write=True) as db:
            active = self._active(db)
            db.execute("INSERT INTO pins VALUES (?, ?)", (run_id, active["sha256"]))
            return active

    def pin_run(self, run_id: str, sha: str) -> None:
        """Tie a run to a stored model that need not be active, for the repetition of an older run."""
        with self._open(write=True) as db:
            self._content(db, sha)
            db.execute("INSERT INTO pins VALUES (?, ?)", (run_id, sha))

    def require_token(self, expected: str | None) -> None:
        """Refuse a stale edit before the slow checks. The publication compares again."""
        with self._open() as db:
            self._check_token(self._active(db), expected)

    def add_run_inputs(self, run_id: str, files: dict[str, bytes]) -> dict[str, str]:
        """Freeze the inputs of a run that is pinned already. They can not be exchanged later."""
        with self._open(write=True) as db:
            rows = {name: self._put_object(db, data) for name, data in files.items()}
            db.executemany("INSERT INTO run_inputs VALUES (?, ?, ?)", [(run_id, name, sha) for name, sha in rows.items()])
            return rows

    def run_inputs(self, run_id: str) -> dict[str, str]:
        with self._open() as db:
            return self._inputs(db, "run_inputs", "run_id", run_id)

    def _pin_inputs(self, db: sqlite3.Connection, manifests: dict[str, str]) -> None:
        """Tie the inputs to their runs again, from the manifests that name them."""
        for run_id, sha in manifests.items():
            artifacts = json.loads(self._content(db, sha)).get("artifacts", {})
            for name, part in {MANIFEST: sha, **artifacts}.items():
                if db.execute("SELECT 1 FROM objects WHERE sha256 = ?", (part,)).fetchone():
                    db.execute("INSERT OR IGNORE INTO run_inputs VALUES (?, ?, ?)", (run_id, name, part))

    @staticmethod
    def _pin(db: sqlite3.Connection, runs: dict[str, str]) -> None:
        db.executemany("INSERT INTO pins VALUES (?, ?) ON CONFLICT (run_id) DO UPDATE SET sha256 = excluded.sha256", list(runs.items()))

    def protect_runs(self, runs: dict[str, str], manifests: dict[str, str] | None = None) -> None:
        """Make sure that every stored run has its pin. The caller has checked that the models are here."""
        with self._open(write=True) as db:
            self._pin(db, runs)
            if manifests:
                self._pin_inputs(db, manifests)

    def release_all_runs(self) -> None:
        with self._open(write=True) as db:
            db.execute("DELETE FROM pins")
            if self._format(db) > 2:
                db.execute("DELETE FROM run_inputs")

    def unpin(self, run_ids: Iterable[str]) -> None:
        with self._open(write=True) as db:
            rows = [(r,) for r in run_ids]
            db.executemany("DELETE FROM pins WHERE run_id = ?", rows)
            if self._format(db) > 2:
                db.executemany("DELETE FROM run_inputs WHERE run_id = ?", rows)
                self._drop_unused_objects(db)

    @classmethod
    def _drop_unused_objects(cls, db: sqlite3.Connection) -> None:
        more = ("run_inputs", "publication_inputs", "candidate_inputs", "import_files") if cls._format(db) > 2 else ()
        db.execute("DELETE FROM objects WHERE sha256 NOT IN (" + " UNION ".join(f"SELECT sha256 FROM {t}" for t in ("versions", "candidates", "pins", *more)) + ")")
        if more:
            db.execute("DELETE FROM reports WHERE sha256 NOT IN (SELECT sha256 FROM objects)")

    def prune(self, keep: int, scored_sha: str, dry_run: bool = True, runs: dict[str, str] | None = None) -> dict[str, Any]:
        """Drop old versions. The active and scored models, candidates, models of stored runs and the newest `keep` publications stay."""
        if keep < 1:
            raise ValueError("keep must be at least 1")
        with self._open(write=not dry_run) as db:
            safe = {scored_sha, self._active(db)["sha256"], *(runs or {}).values()}
            for sql in ("SELECT sha256 FROM pins", "SELECT sha256 FROM candidates",
                        f"SELECT sha256 FROM publications GROUP BY sha256 ORDER BY max(revision) DESC LIMIT {int(keep)}"):
                safe |= {r[0] for r in db.execute(sql)}
            drop = [(i, sha) for i, sha in db.execute("SELECT id, sha256 FROM versions ORDER BY rowid") if sha not in safe]
            if not dry_run:
                db.executemany("DELETE FROM versions WHERE id = ?", [(i,) for i, _ in drop])
                self._drop_unused_objects(db)
            return {"dry_run": dry_run, "removed" if not dry_run else "would_remove": [i for i, _ in drop]}
