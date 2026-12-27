"""Durable model revisions: one SQLite file, separate from the run database.

What is kept apart:
  objects       immutable model text, addressed by SHA-256
  versions      models that were published at least once (or are the scored original)
  candidates    staged text that is not in use, with the revision it was based on
  publications  append-only log; the row with the highest revision is the active model
  pins          models that a stored run used; pruning keeps them

A publication is one transaction, so a crash leaves the previous revision active. A missing file is a first run.
Any existing file that does not verify is an error: nothing here falls back to the bundled house.
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import re
import shutil
import sqlite3
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

APPLICATION_ID = 0x0B7D5EED
FORMAT = 1
VERSION_ID = re.compile(r"[0-9a-f]{12}")
SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE objects (sha256 TEXT PRIMARY KEY, content BLOB NOT NULL);
CREATE TABLE versions (id TEXT PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE REFERENCES objects (sha256),
                       created_at TEXT NOT NULL, note TEXT NOT NULL, source TEXT NOT NULL);
CREATE TABLE candidates (id TEXT PRIMARY KEY, sha256 TEXT NOT NULL REFERENCES objects (sha256),
                         base_revision INTEGER NOT NULL, created_at TEXT NOT NULL, note TEXT NOT NULL);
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


def _sync_dir(folder: Path) -> None:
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
        _sync_dir(target.parent)


class ModelStore:
    def __init__(self, path: Path | str):
        self.path = Path(path)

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
                db.executemany("INSERT INTO meta VALUES (?, ?)", [("store_id", str(uuid.uuid4())), ("created_at", utc())])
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
                if hashlib.sha256(content).hexdigest() != sha:
                    problems.append(f"content of {sha[:12]} does not match its SHA-256")
            problems += [f"version {i} does not match its SHA-256" for i, sha in db.execute("SELECT id, sha256 FROM versions") if sha[:12] != i]
            if problems:
                raise StoreError(f"model store {self.path} is damaged: " + "; ".join(problems[:5]))
            active = self._active(db)
            count = lambda table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            return {"path": str(self.path), "store_id": self._store_id(db), "format": FORMAT, "active": active, "versions": count("versions"),
                    "candidates": count("candidates"), "publications": count("publications"), "pinned_runs": count("pins")}

    def backup(self, out: Path | str) -> dict[str, Any]:
        """Consistent copy of a store that may be in use. Refuses an existing file."""
        out = Path(out)
        if out.exists():
            raise FileExistsError(f"{out} already exists")
        temp = self._copy_to(out.parent)
        try:
            info = ModelStore(temp).verify()
            _place_new(temp, out)
        finally:
            temp.unlink(missing_ok=True)
        return {**info, "path": str(out)}

    def _copy_to(self, folder: Path, mode: str = "rw") -> Path:
        fd, name = tempfile.mkstemp(prefix=".models-copy.", dir=folder)
        os.close(fd)
        try:
            with self._open(mode=mode) as db, contextlib.closing(sqlite3.connect(name, isolation_level=None)) as copy:
                db.backup(copy)
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise
        return Path(name)

    def restore(self, source: Path | str, replace: bool = False, dry_run: bool = False) -> dict[str, Any]:
        """Verify a backup, then put it in place. With replace, the old files stay beside it as *.replaced-<time>."""
        origin = ModelStore(source)
        if not origin.path.is_file():
            raise StoreError(f"no backup file {source}")
        info = origin.verify(mode="ro")
        exists = self.path.exists()
        out = {"dry_run": dry_run, "from": str(source), "to": str(self.path), "replaces_existing": exists, "backup": info}
        if exists and not replace and not dry_run:
            raise StoreError(f"{self.path} already exists; use --replace to keep it aside and restore the backup")
        if dry_run:
            return out
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = origin._copy_to(self.path.parent, mode="ro")
        try:
            ModelStore(temp).verify()
            if exists:
                aside = self.path.with_name(f"{self.path.name}.replaced-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}")
                journal = Path(f"{self.path}-journal")
                shutil.copy2(self.path, aside)
                with open(aside, "rb+") as handle:
                    os.fsync(handle.fileno())
                if journal.exists():  # it belongs to the old file and must never be applied to the new one
                    os.replace(journal, f"{aside}-journal")
                os.replace(temp, self.path)
                _sync_dir(self.path.parent)
                out["previous_kept_as"] = str(aside)
            else:
                _place_new(temp, self.path)
        finally:
            temp.unlink(missing_ok=True)
        return out

    # --- read ----------------------------------------------------------------------------------
    @staticmethod
    def _store_id(db: sqlite3.Connection) -> str:
        row = db.execute("SELECT value FROM meta WHERE key = 'store_id'").fetchone()
        if row is None:
            raise StoreError("the model store has no identity record")
        return row[0]

    @staticmethod
    def _active(db: sqlite3.Connection) -> dict[str, Any]:
        row = db.execute("SELECT p.revision, p.version_id, p.sha256, p.published_at, v.id FROM publications p "
                         "LEFT JOIN versions v ON v.sha256 = p.sha256 ORDER BY p.revision DESC LIMIT 1").fetchone()
        if row is None or row[4] is None:
            raise StoreError("the model store has no usable active revision")
        return dict(zip(("revision", "version_id", "sha256", "published_at"), row))

    @staticmethod
    def _content(db: sqlite3.Connection, sha: str) -> str:
        row = db.execute("SELECT content FROM objects WHERE sha256 = ?", (sha,)).fetchone()
        if row is None:
            raise KeyError(f"no model content {sha[:12]}")
        if hashlib.sha256(row[0]).hexdigest() != sha:
            raise StoreError(f"model content {sha[:12]} does not match its SHA-256")
        return row[0].decode("utf-8")

    def store_id(self) -> str:
        with self._open() as db:
            return self._store_id(db)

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
        sha = digest(text)
        db.execute("INSERT OR IGNORE INTO objects VALUES (?, ?)", (sha, text.encode("utf-8")))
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

    def _switch(self, db: sqlite3.Connection, text: str, action: str, note: str, source: str, expected: int | None) -> dict[str, Any]:
        before = self._active(db)
        if expected is not None and expected != before["revision"]:
            raise StaleRevision(f"the active model is at revision {before['revision']}, not {expected}")
        sha = digest(text)
        if sha == before["sha256"]:
            return {"applied": False, "version_id": sha[:12], "sha256": sha, "revision": before["revision"], "message": "unchanged"}
        self._add_version(db, text, note, source)
        self._publish(db, text, action, note)
        return {"applied": True, "version_id": sha[:12], "sha256": sha, "revision": self._active(db)["revision"], "previous_sha256": before["sha256"]}

    def publish(self, text: str, note: str, source: str = "api", expected: int | None = None) -> dict[str, Any]:
        """Add the text and make it active, or change nothing."""
        with self._open(write=True) as db:
            return self._switch(db, text, "apply", note, source, expected)

    def revert(self, version_id: str, expected: int | None = None) -> dict[str, Any]:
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

    def stage(self, text: str, note: str, expected: int | None = None) -> dict[str, Any]:
        with self._open(write=True) as db:
            base = self._active(db)["revision"]
            if expected is not None and expected != base:
                raise StaleRevision(f"the active model is at revision {base}, not {expected}")
            row = (str(uuid.uuid4()), self._put_object(db, text), base, utc(), note)
            db.execute("INSERT INTO candidates VALUES (?, ?, ?, ?, ?)", row)
            return dict(zip(("id", "sha256", "base_revision", "created_at", "note"), row))

    def candidates(self) -> list[dict[str, Any]]:
        with self._open() as db:
            rows = db.execute("SELECT id, sha256, base_revision, created_at, note FROM candidates ORDER BY rowid").fetchall()
            return [dict(zip(("id", "sha256", "base_revision", "created_at", "note"), r)) for r in rows]

    @staticmethod
    def _candidate(db: sqlite3.Connection, candidate_id: str) -> tuple:
        row = db.execute("SELECT sha256, base_revision, note FROM candidates WHERE id = ?", (candidate_id,)).fetchone()
        if row is None:
            raise KeyError(f"no such candidate {candidate_id}")
        return row

    def candidate_text(self, candidate_id: str) -> str:
        with self._open() as db:
            return self._content(db, self._candidate(db, candidate_id)[0])

    def publish_candidate(self, candidate_id: str) -> dict[str, Any]:
        """Publish against the revision the candidate was staged on; a candidate based on an older one is refused and kept."""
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

    def unpin(self, run_ids: Iterable[str]) -> None:
        with self._open(write=True) as db:
            db.executemany("DELETE FROM pins WHERE run_id = ?", [(r,) for r in run_ids])

    @staticmethod
    def _drop_unused_objects(db: sqlite3.Connection) -> None:
        db.execute("DELETE FROM objects WHERE sha256 NOT IN (SELECT sha256 FROM versions UNION SELECT sha256 FROM candidates "
                   "UNION SELECT sha256 FROM pins)")

    def prune(self, keep: int, scored_sha: str, dry_run: bool = True) -> dict[str, Any]:
        """Drop old versions. The active and scored models, candidates, models of stored runs and the newest `keep` publications stay."""
        if keep < 1:
            raise ValueError("keep must be at least 1")
        with self._open(write=not dry_run) as db:
            safe = {scored_sha, self._active(db)["sha256"]}
            for sql in ("SELECT sha256 FROM pins", "SELECT sha256 FROM candidates",
                        f"SELECT sha256 FROM publications GROUP BY sha256 ORDER BY max(revision) DESC LIMIT {int(keep)}"):
                safe |= {r[0] for r in db.execute(sql)}
            drop = [(i, sha) for i, sha in db.execute("SELECT id, sha256 FROM versions ORDER BY rowid") if sha not in safe]
            if not dry_run:
                db.executemany("DELETE FROM versions WHERE id = ?", [(i,) for i, _ in drop])
                self._drop_unused_objects(db)
            return {"dry_run": dry_run, "removed" if not dry_run else "would_remove": [i for i, _ in drop]}
