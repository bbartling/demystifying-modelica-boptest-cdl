"""Durable model revisions: one SQLite file, separate from the run database.

What is kept apart:
  objects       immutable model text, addressed by SHA-256
  versions      models that were published at least once (or are the scored original)
  candidates    staged text that is not in use, with the token of the model it was based on
  publications  append-only log; the row with the highest revision is the active model
  pins          models that a stored run used; pruning keeps them

A publication is one transaction, so a crash leaves the previous revision active. Any existing file that does not verify is
an error: nothing here falls back to the bundled house. A token names one state of the active model: "<generation>.<revision>".
Every restore starts a new generation, so a token from before it never fits again. Restore itself is in recovery.py.
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import re
import sqlite3
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

APPLICATION_ID = 0x0B7D5EED
FORMAT = 2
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


def _place_new(temp: Path, target: Path) -> None:
    """Move a finished file to its name, but never over an existing file."""
    if os.name == "nt":
        os.rename(temp, target)  # refuses an existing target on Windows
    else:
        try:
            os.link(temp, target)
        except FileExistsError:
            raise
        except OSError:  # a file system without hard links, such as a USB stick
            if target.exists():
                raise FileExistsError(f"{target} already exists") from None
            os.rename(temp, target)
        temp.unlink(missing_ok=True)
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
        if version != FORMAT:
            raise StoreError(f"{self.path} has store format {version}; this server reads format {FORMAT}")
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
            return {"path": str(self.path), "store_id": self._meta(db, "store_id"), "format": FORMAT, "active": active, "versions": count("versions"),
                    "candidates": count("candidates"), "publications": count("publications"), "pinned_runs": count("pins")}

    def backup(self, out: Path | str) -> dict[str, Any]:
        """Consistent copy of a store that may be in use. Refuses an existing file."""
        out = Path(out)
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
            info = copy.verify()
            _place_new(temp, out)
        finally:
            temp.unlink(missing_ok=True)
        return {**info, "path": str(out)}

    def copy_to(self, target: Path) -> None:
        with self._open(mode="ro"):
            pass  # the source must be a model store
        copy_database(self.path, target)

    def begin_new_generation(self, runs: dict[str, str] | None) -> None:
        """In a prepared restore: end every token handed out before, and rebuild the pins from the stored runs."""
        with self._open(write=True) as db:
            db.execute("UPDATE meta SET value = ? WHERE key = 'generation'", (uuid.uuid4().hex[:12],))
            db.execute("UPDATE meta SET value = 'live' WHERE key = 'kind'")
            if runs is not None:
                db.execute("DELETE FROM pins")
                self._pin(db, runs)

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
        return {**dict(zip(("revision", "version_id", "sha256", "published_at"), row)), "token": f"{cls._meta(db, 'generation')}.{row[0]}"}

    @staticmethod
    def _content(db: sqlite3.Connection, sha: str) -> str:
        row = db.execute("SELECT content FROM objects WHERE sha256 = ?", (sha,)).fetchone()
        if row is None:
            raise KeyError(f"no model content {sha[:12]}")
        if not isinstance(row[0], bytes) or hashlib.sha256(row[0]).hexdigest() != sha:
            raise StoreError(f"model content {sha[:12]} does not match its SHA-256")
        return row[0].decode("utf-8")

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

    def content(self, sha: str) -> str:
        with self._open() as db:
            return self._content(db, sha)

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
    def _put_object(db: sqlite3.Connection, text: str) -> str:
        """Add the text, or reuse the stored copy after comparing it, so that a damaged copy never becomes active."""
        sha, content = digest(text), text.encode("utf-8")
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

    def _switch(self, db: sqlite3.Connection, text: str, action: str, note: str, source: str, expected: str | None) -> dict[str, Any]:
        before = self._active(db)
        self._check_token(before, expected)
        sha = self._put_object(db, text)
        if sha == before["sha256"]:
            return {"applied": False, "version_id": sha[:12], "sha256": sha, "revision": before["revision"], "token": before["token"], "message": "unchanged"}
        self._add_version(db, text, note, source)
        self._publish(db, text, action, note)
        after = self._active(db)
        return {"applied": True, "version_id": sha[:12], "sha256": sha, "revision": after["revision"], "token": after["token"],
                "previous_sha256": before["sha256"]}

    @staticmethod
    def _check_token(active: dict[str, Any], expected: str | None) -> None:
        if expected is not None and expected != active["token"]:
            raise StaleRevision(f"the active model is now {active['token']}, not {expected}; read it again (active_token in the history)")

    def publish(self, text: str, note: str, source: str = "api", expected: str | None = None) -> dict[str, Any]:
        """Add the text and make it active, or change nothing."""
        with self._open(write=True) as db:
            return self._switch(db, text, "apply", note, source, expected)

    def revert(self, version_id: str, expected: str | None = None) -> dict[str, Any]:
        with self._open(write=True) as db:
            text = self._content(db, self._version(db, version_id)["sha256"])
            return self._switch(db, text, "revert", f"revert to {version_id}", "api", expected)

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

    def stage(self, text: str, note: str, expected: str | None = None) -> dict[str, Any]:
        with self._open(write=True) as db:
            active = self._active(db)
            self._check_token(active, expected)
            row = (str(uuid.uuid4()), self._put_object(db, text), active["token"], utc(), note)
            db.execute("INSERT INTO candidates VALUES (?, ?, ?, ?, ?)", row)
            return dict(zip(("id", "sha256", "base_token", "created_at", "note"), row))

    def candidates(self) -> list[dict[str, Any]]:
        with self._open() as db:
            rows = db.execute("SELECT id, sha256, base_token, created_at, note FROM candidates ORDER BY rowid").fetchall()
            return [dict(zip(("id", "sha256", "base_token", "created_at", "note"), r)) for r in rows]

    @staticmethod
    def _candidate(db: sqlite3.Connection, candidate_id: str) -> tuple:
        row = db.execute("SELECT sha256, base_token, note FROM candidates WHERE id = ?", (candidate_id,)).fetchone()
        if row is None:
            raise KeyError(f"no such candidate {candidate_id}")
        return row

    def candidate_text(self, candidate_id: str) -> str:
        with self._open() as db:
            return self._content(db, self._candidate(db, candidate_id)[0])

    def publish_candidate(self, candidate_id: str) -> dict[str, Any]:
        """Publish on the model the candidate was staged on. After another publication or a restore it is refused and kept."""
        with self._open(write=True) as db:
            sha, base, note = self._candidate(db, candidate_id)
            answer = self._switch(db, self._content(db, sha), "publish", note, "candidate", base)
            db.execute("DELETE FROM candidates WHERE id = ?", (candidate_id,))
            return {**answer, "candidate_id": candidate_id}

    def discard_candidate(self, candidate_id: str) -> None:
        with self._open(write=True) as db:
            self._candidate(db, candidate_id)
            db.execute("DELETE FROM candidates WHERE id = ?", (candidate_id,))
            self._drop_unused_objects(db)

    # --- runs and pruning ----------------------------------------------------------------------
    def pin_active(self, run_id: str) -> dict[str, Any]:
        """Tie a run to the model that is active now, in the same transaction that reads it."""
        with self._open(write=True) as db:
            active = self._active(db)
            db.execute("INSERT INTO pins VALUES (?, ?)", (run_id, active["sha256"]))
            return active

    @staticmethod
    def _pin(db: sqlite3.Connection, runs: dict[str, str]) -> None:
        db.executemany("INSERT INTO pins VALUES (?, ?) ON CONFLICT (run_id) DO UPDATE SET sha256 = excluded.sha256", list(runs.items()))

    def protect_runs(self, runs: dict[str, str]) -> None:
        """Make sure that every stored run has its pin. The caller has checked that the models are here."""
        with self._open(write=True) as db:
            self._pin(db, runs)

    def release_all_runs(self) -> None:
        with self._open(write=True) as db:
            db.execute("DELETE FROM pins")

    def unpin(self, run_ids: Iterable[str]) -> None:
        with self._open(write=True) as db:
            db.executemany("DELETE FROM pins WHERE run_id = ?", [(r,) for r in run_ids])

    @staticmethod
    def _drop_unused_objects(db: sqlite3.Connection) -> None:
        db.execute("DELETE FROM objects WHERE sha256 NOT IN (SELECT sha256 FROM versions UNION SELECT sha256 FROM candidates "
                   "UNION SELECT sha256 FROM pins)")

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
