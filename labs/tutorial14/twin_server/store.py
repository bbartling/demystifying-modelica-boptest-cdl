"""Where models, runs, inputs and values are kept. The API and the runner only use the Repository methods.

SqliteRepository needs no service: ":memory:" by default, or a file. A Postgres version on ../schema.sql can take
its place without a change to the HTTP API.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import threading
import uuid
from typing import Any, Iterable, Mapping, Protocol

ACTIVE = ("created", "starting", "ready", "running", "stopping")


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Conflict(Exception):
    """The Idempotency-Key was used before with another request."""


class Repository(Protocol):
    def add_model(self, model: dict) -> dict: ...
    def models(self) -> list[dict]: ...
    def model(self, model_id: str) -> dict | None: ...
    def add_run(self, run: dict) -> dict: ...
    def run(self, run_id: str) -> dict | None: ...
    def runs(self, active_only: bool = False, limit: int = 50) -> list[dict]: ...
    def update_run(self, run_id: str, **changes: Any) -> dict: ...
    def add_values(self, run_id: str, step_index: int, ts: str, source: str, values: Mapping[str, Any]) -> None: ...
    def values(self, run_id: str, names: Iterable[str] = (), source: str | None = None, start: str | None = None,
               end: str | None = None, limit: int = 1000) -> list[dict]: ...
    def replay(self, scope: str, key: str | None, body: str) -> dict | None: ...
    def remember(self, scope: str, key: str | None, body: str, answer: dict) -> None: ...
    def prune(self, keep_runs: int) -> None: ...


class SqliteRepository:
    def __init__(self, path: str = ":memory:"):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.executescript("""
            PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;
            CREATE TABLE IF NOT EXISTS models (model_id TEXT PRIMARY KEY, created_at TEXT, doc TEXT);
            CREATE TABLE IF NOT EXISTS runs (run_id TEXT PRIMARY KEY, created_at TEXT, status TEXT, doc TEXT);
            CREATE TABLE IF NOT EXISTS samples (run_id TEXT, step_index INTEGER, ts TEXT, source TEXT, doc TEXT);
            CREATE INDEX IF NOT EXISTS samples_by_run ON samples (run_id, step_index);
            CREATE TABLE IF NOT EXISTS answers (scope TEXT, key TEXT, body TEXT, answer TEXT, PRIMARY KEY (scope, key));
        """)
        # Engine processes do not survive a restart of the server.
        for run in self.runs(active_only=True, limit=10000):
            self.update_run(run["run_id"], status="lost", error_text="the server restarted")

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

    def add_run(self, run: dict) -> dict:
        run = {"run_id": str(uuid.uuid4()), "created_at": utc_now(), "version": 0, **run}
        self._all("INSERT INTO runs VALUES (?, ?, ?, ?)", (run["run_id"], run["created_at"], run["status"], json.dumps(run)))
        return run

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
        for step, ts, origin, doc in self._all(f"{sql} ORDER BY step_index DESC, rowid DESC LIMIT ?", (*args, 50 if latest else limit)):
            for name, value in json.loads(doc).items():
                if (names and name not in names) or (latest and (name, origin) in seen):
                    continue
                seen.add((name, origin))
                out.append({"point_name": name, "ts": ts, "step_index": step, "source": origin, "value": value, "quality": None})
                if len(out) >= limit:
                    return out if latest else out[::-1]
        return out if latest else out[::-1]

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

    def prune(self, keep_runs: int) -> None:
        old = [r["run_id"] for r in self.runs(limit=100000)[keep_runs:] if r["status"] not in ACTIVE]
        for run_id in old:
            for sql in ("DELETE FROM samples WHERE run_id = ?", "DELETE FROM runs WHERE run_id = ?", "DELETE FROM answers WHERE scope LIKE '%' || ?"):
                self._all(sql, (run_id,))
