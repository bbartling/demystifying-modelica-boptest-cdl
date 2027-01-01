"""Where models, runs, inputs and values are kept. The API and the runner only use the Repository methods.

SqliteRepository needs no service: ":memory:" by default, or a file. A Postgres version on ../schema.sql can take
its place without a change to the HTTP API.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Protocol

from .model_store import StoreError

ACTIVE = ("created", "starting", "ready", "running", "stopping")


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Conflict(Exception):
    """The Idempotency-Key was used before with another request."""


class Repository(Protocol):
    def add_model(self, model: dict) -> dict: ...
    def models(self) -> list[dict]: ...
    def model(self, model_id: str) -> dict | None: ...
    def add_run(self, run: dict, key: tuple[str, str | None, str] | None = None) -> dict: ...
    def run(self, run_id: str) -> dict | None: ...
    def runs(self, active_only: bool = False, limit: int = 50) -> list[dict]: ...
    def update_run(self, run_id: str, **changes: Any) -> dict: ...
    def add_values(self, run_id: str, step_index: int, ts: str, source: str, values: Mapping[str, Any]) -> None: ...
    def values(self, run_id: str, names: Iterable[str] = (), source: str | None = None, start: str | None = None,
               end: str | None = None, limit: int = 1000) -> list[dict]: ...
    def add_command(self, run_id: str, step_index: int, kind: str, values: Mapping[str, Any]) -> None: ...
    def commands(self, run_id: str) -> list[dict]: ...
    def samples(self, run_id: str, source: str = "engine") -> list[dict]: ...
    def replay(self, scope: str, key: str | None, body: str) -> dict | None: ...
    def remember(self, scope: str, key: str | None, body: str, answer: dict) -> None: ...
    def prune(self, keep_runs: int) -> list[str]: ...
    def drop(self, run_id: str) -> None: ...
    def run_links(self) -> RunLinks: ...
    def bind_model_store(self, store_id: str) -> None: ...
    def close(self) -> None: ...


@dataclass
class RunLinks:
    """What a run database says about models: its store, and the model of every stored run."""
    store_id: str | None = None
    models: dict[str, Any] = field(default_factory=dict)  # run id -> SHA-256
    unrecorded: list[str] = field(default_factory=list)  # runs of a version that did not record their model
    accepted: set[str] = field(default_factory=set)  # runs whose model was given up on purpose
    manifests: dict[str, str] = field(default_factory=dict)  # run id -> SHA-256 of its manifest, for runs that have one

    def recorded(self) -> dict[str, Any]:
        return {run_id: sha for run_id, sha in self.models.items() if run_id not in self.accepted}

    def missing(self, available: set[str]) -> list[tuple[str, Any]]:
        """A lost manifest is no conflict: a store of format 2 has none. That run can be read, and not repeated."""
        return [(run_id, sha) for run_id, sha in self.recorded().items() if sha not in available]

    def with_model(self, available: set[str]) -> dict[str, Any]:
        """Every run whose model is here, also one that was given up earlier. These models must stay."""
        return {run_id: sha for run_id, sha in self.models.items() if sha in available}

    def with_manifest(self, available: set[str]) -> dict[str, str]:
        return {run_id: sha for run_id, sha in self.manifests.items() if sha in available}

    def run_ids(self) -> set[str]:
        return {*self.models, *self.unrecorded}


def _run_links(db: sqlite3.Connection) -> RunLinks:
    links = RunLinks()
    tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "meta" in tables:  # absent in a file written by a version without a model store
        row = db.execute("SELECT value FROM meta WHERE key = 'model_store_id'").fetchone()
        links.store_id = row[0] if row else None
    for run_id, text in db.execute("SELECT run_id, doc FROM runs") if "runs" in tables else ():
        doc = json.loads(text) if isinstance(text, str) else None
        if not isinstance(doc, dict) or doc.get("run_id") != run_id:
            raise ValueError(f"the record of run {run_id} is damaged")
        if doc.get("model_sha256") is None:
            links.unrecorded.append(run_id)
            continue
        links.models[run_id] = str(doc["model_sha256"])
        if doc.get("manifest_sha256"):
            links.manifests[run_id] = str(doc["manifest_sha256"])
        if doc.get("model_missing"):
            links.accepted.add(run_id)
    return links


RUN_COLUMNS = {"models": {"model_id", "created_at", "doc"}, "runs": {"run_id", "created_at", "status", "doc"},
               "samples": {"run_id", "step_index", "ts", "source", "doc"}, "answers": {"scope", "key", "body", "answer"}}


def _read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=10)


def _run_tables(db: sqlite3.Connection, required: Iterable[str]) -> None:
    """Refuse a database that is not a run database. Without this check a wrong file looks like an empty history."""
    if db.execute("PRAGMA application_id").fetchone()[0]:
        raise ValueError("it is another kind of database")
    for table in required:
        missing = RUN_COLUMNS[table] - {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
        if missing:
            raise ValueError(f"the table {table} is missing or lacks {', '.join(sorted(missing))}")


def check_run_db(path: Path) -> RunLinks:
    """Full check of a run database that recovery reads or writes. A valid one may hold no runs; an empty file is not valid."""
    try:
        if not path.stat().st_size:
            raise ValueError("the file is empty")
        with contextlib.closing(_read_only(path)) as db:
            _run_tables(db, RUN_COLUMNS)
            problems = [row[0] for row in db.execute("PRAGMA integrity_check") if row[0] != "ok"]
            if problems:
                raise ValueError("; ".join(problems[:3]))
            return _run_links(db)
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise StoreError(f"{path} is not a usable run database: {exc}") from exc


def read_run_links(path: Path | str) -> RunLinks | None:
    """Quick look at the run database for a server start. None: no file, or no tables yet. Creates and changes nothing."""
    if str(path) == ":memory:" or not Path(path).exists():
        return None
    try:
        with contextlib.closing(_read_only(Path(path))) as db:
            if not db.execute("SELECT 1 FROM sqlite_master").fetchone() and not db.execute("PRAGMA application_id").fetchone()[0]:
                return None  # the very first start was interrupted, or the content is lost; the caller decides
            _run_tables(db, ("runs",))
            return _run_links(db)
    except (sqlite3.Error, ValueError) as exc:
        raise StoreError(f"the run database {path} can not be read: {exc}") from exc


class SqliteRepository:
    def __init__(self, path: str = ":memory:"):
        self.lock, self.path = threading.RLock(), path
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        try:
            self._prepare()
        except BaseException:
            self.db.close()
            raise

    def _prepare(self) -> None:
        # One transaction, so that an interrupted first start leaves no half-made database.
        self.db.executescript("""
            PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; BEGIN;
            CREATE TABLE IF NOT EXISTS models (model_id TEXT PRIMARY KEY, created_at TEXT, doc TEXT);
            CREATE TABLE IF NOT EXISTS runs (run_id TEXT PRIMARY KEY, created_at TEXT, status TEXT, doc TEXT);
            CREATE TABLE IF NOT EXISTS samples (run_id TEXT, step_index INTEGER, ts TEXT, source TEXT, doc TEXT);
            CREATE INDEX IF NOT EXISTS samples_by_run ON samples (run_id, step_index);
            CREATE TABLE IF NOT EXISTS commands (seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, step_index INTEGER, kind TEXT, doc TEXT);
            CREATE INDEX IF NOT EXISTS commands_by_run ON commands (run_id, seq);
            CREATE TABLE IF NOT EXISTS answers (scope TEXT, key TEXT, body TEXT, answer TEXT, PRIMARY KEY (scope, key));
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
            COMMIT;
        """)
        # Engine processes do not survive a restart of the server.
        for run in self.runs(active_only=True, limit=10000):
            self.update_run(run["run_id"], status="lost", error_text="the server restarted")

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def bind_model_store(self, store_id: str) -> None:
        """Remember which model store belongs to these runs. An existing link is never overwritten."""
        with self.lock:
            self._all("INSERT OR IGNORE INTO meta VALUES ('model_store_id', ?)", (store_id,))
            bound = self._all("SELECT value FROM meta WHERE key = 'model_store_id'")[0][0]
        if bound != store_id:
            raise StoreError(f"the run database belongs to model store {bound}, not {store_id}")

    def run_links(self) -> RunLinks:
        with self.lock:
            return _run_links(self.db)

    def _all(self, sql: str, args: Iterable = ()) -> list[tuple]:
        with self.lock:
            return self.db.execute(sql, tuple(args)).fetchall()

    def add_model(self, model: dict) -> dict:
        self._all("INSERT OR REPLACE INTO models VALUES (?, ?, ?)", (model["model_id"], model["created_at"], json.dumps(model)))
        return model

    def models(self) -> list[dict]:
        return [json.loads(d) for (d,) in self._all("SELECT doc FROM models ORDER BY created_at")]

    def model(self, model_id: str) -> dict | None:
        rows = self._all("SELECT doc FROM models WHERE model_id = ?", (model_id,))
        return json.loads(rows[0][0]) if rows else None

    @contextlib.contextmanager
    def _transaction(self):
        """All or nothing. Inside another one of the same thread it is a part of that one."""
        with self.lock:
            if self.db.in_transaction:
                yield
                return
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise

    def add_run(self, run: dict, key: tuple[str, str | None, str] | None = None) -> dict:
        """key: scope, Idempotency-Key and body of the request, kept in the same transaction as the run."""
        run = {"run_id": str(uuid.uuid4()), "created_at": utc_now(), "version": 0, **run}
        with self._transaction():
            self.db.execute("INSERT INTO runs VALUES (?, ?, ?, ?)", (run["run_id"], run["created_at"], run["status"], json.dumps(run)))
            if key and key[1]:
                self.db.execute("INSERT INTO answers VALUES (?, ?, ?, ?)", (*key, json.dumps({"run_id": run["run_id"]})))
        return run

    def add_command(self, run_id: str, step_index: int, kind: str, values: Mapping[str, Any]) -> None:
        """Everything that was asked of the engine, in order. A null releases a point. Kinds: command, override, stale."""
        self._all("INSERT INTO commands (run_id, step_index, kind, doc) VALUES (?, ?, ?, ?)", (run_id, step_index, kind, json.dumps(dict(values))))

    def commands(self, run_id: str) -> list[dict]:
        rows = self._all("SELECT seq, step_index, kind, doc FROM commands WHERE run_id = ? ORDER BY seq", (run_id,))
        return [{"seq": s, "step_index": i, "kind": k, "values": json.loads(d)} for s, i, k, d in rows]

    def run(self, run_id: str) -> dict | None:
        rows = self._all("SELECT doc FROM runs WHERE run_id = ?", (run_id,))
        return json.loads(rows[0][0]) if rows else None

    def runs(self, active_only: bool = False, limit: int = 50) -> list[dict]:
        where = f"WHERE status IN ({','.join('?' * len(ACTIVE))})" if active_only else ""
        rows = self._all(f"SELECT doc FROM runs {where} ORDER BY created_at DESC LIMIT ?", (*(ACTIVE if active_only else ()), limit))
        return [json.loads(d) for (d,) in rows]

    def update_run(self, run_id: str, **changes: Any) -> dict:
        with self.lock:
            run = self.run(run_id)
            if run is None:
                raise KeyError(run_id)
            run = {**run, **changes, "version": run["version"] + 1}
            self.db.execute("UPDATE runs SET status = ?, doc = ? WHERE run_id = ?", (run["status"], json.dumps(run), run_id))
            return run

    def add_values(self, run_id: str, step_index: int, ts: str, source: str, values: Mapping[str, Any]) -> None:
        self._all("INSERT INTO samples VALUES (?, ?, ?, ?, ?)", (run_id, step_index, ts, source, json.dumps(dict(values))))

    def values(self, run_id: str, names: Iterable[str] = (), source: str | None = None, start: str | None = None,
               end: str | None = None, limit: int = 1000) -> list[dict]:
        """Without start or end: the newest value of each point. Otherwise the newest samples of the range, oldest first."""
        names, latest = set(names), start is None and end is None
        sql, args = "SELECT step_index, ts, source, doc FROM samples WHERE run_id = ?", [run_id]
        for clause, value in (("source = ?", source), ("ts >= ?", start), ("ts <= ?", end)):
            if value is not None:
                sql, args = f"{sql} AND {clause}", [*args, value]
        out: list[dict] = []
        seen: set = set()
        rows = self._all(f"{sql} ORDER BY step_index DESC, rowid DESC LIMIT ?", (*args, 50 if latest else limit))
        if latest and source is None:  # written only when it changes, so it can be older than the newest rows
            rows += self._all("SELECT step_index, ts, source, doc FROM samples WHERE run_id = ? AND source = 'applied' ORDER BY step_index DESC, rowid DESC LIMIT 1", (run_id,))
        for step, ts, origin, doc in rows:
            for name, value in json.loads(doc).items():
                if (names and name not in names) or (latest and (name, origin) in seen):
                    continue
                seen.add((name, origin))
                out.append({"point_name": name, "ts": ts, "step_index": step, "source": origin, "value": value, "quality": None})
                if len(out) >= limit:
                    return out if latest else out[::-1]
        return out if latest else out[::-1]

    def samples(self, run_id: str, source: str = "engine") -> list[dict]:
        """All samples of one source, a row for each step."""
        rows = self._all("SELECT step_index, ts, doc FROM samples WHERE run_id = ? AND source = ? ORDER BY step_index, rowid", (run_id, source))
        return [{"step_index": step, "ts": ts, "values": json.loads(doc)} for step, ts, doc in rows]

    def replay(self, scope: str, key: str | None, body: str) -> dict | None:
        if not key:
            return None
        rows = self._all("SELECT body, answer FROM answers WHERE scope = ? AND key = ?", (scope, key))
        if not rows:
            return None
        if rows[0][0] != body:
            raise Conflict("Idempotency-Key was used before with a different request")
        return json.loads(rows[0][1])

    def remember(self, scope: str, key: str | None, body: str, answer: dict) -> None:
        if key:
            self._all("INSERT OR REPLACE INTO answers VALUES (?, ?, ?, ?)", (scope, key, body, json.dumps(answer)))

    def prune(self, keep_runs: int) -> list[str]:
        """Delete the oldest finished runs and return their ids. The original of a kept repetition stays, so the two can be compared."""
        runs = self.runs(limit=100000)
        originals = {r.get("replay_of") for i, r in enumerate(runs) if i < keep_runs or r["status"] in ACTIVE}
        old = [r["run_id"] for r in runs[keep_runs:] if r["status"] not in ACTIVE and r["run_id"] not in originals]
        for run_id in old:
            self.drop(run_id)
        return old

    def drop(self, run_id: str) -> None:
        """Delete one run with all that it left."""
        with self._transaction():
            for sql in ("DELETE FROM samples WHERE run_id = ?", "DELETE FROM commands WHERE run_id = ?", "DELETE FROM runs WHERE run_id = ?",
                        "DELETE FROM answers WHERE scope LIKE '%' || ?", "DELETE FROM answers WHERE scope = 'runs' AND json_extract(answer, '$.run_id') = ?"):
                self.db.execute(sql, (run_id,))
