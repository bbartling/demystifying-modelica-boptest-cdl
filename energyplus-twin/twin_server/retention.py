"""How much the stored recordings and forecasts take, and the only way to make room: export, look at a plan, then delete exactly that.

Nothing is deleted by default and nothing here runs by itself. The order is fixed:
  export  writes an archive and reads it again before it counts
  plan    lists what would go, what stays and why, and gives a hash of all of that
  apply   takes that hash; it makes the plan again and refuses when anything differs, or when an archive does not verify
Every forecast goes in one transaction together with its tombstone, which says which archive holds it.

An archive is a ZIP file. manifest.json names every other entry with its size and SHA-256 and holds the end of each chain. The ZIP comment
is the SHA-256 of all bytes before it, so no byte can change unseen. That finds damage. It does not find somebody who writes a whole new
archive; the SHA-256 in the list of archives and in the tombstone does.

  python -m twin_server.retention report | export <forecast id>... | verify <archive> | read <archive> --into <new file> | plan
  python -m twin_server.retention apply --yes-delete <plan hash>      only while no server uses the database
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import uuid
import zipfile
import zlib
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping

from . import forecast, model_workspace, recovery
from .model_store import ModelStore, StoreError, _place_new, sync_file
from .store import SqliteRepository, utc_now

FORMAT = "twin-archive/v1"
DAY = dt.timedelta(days=1)
GROWTH_DAYS, LEAST_DAYS = 28, 3  # growth is measured over this many days, and not at all with less history than that
SPARE_BYTES = 50_000_000  # stays free on the disk after an export
MOST_IN_ONE = 200  # forecasts in one archive
DEFAULT = {"version": 0, "keep": "everything", "older_than_days": None, "keep_newest": 0, "created_at": None, "by": None}
UNFINISHED = ("queued", "running")
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
OUTER = 64  # the hash at the very end of an archive
# kind: table, columns that count, whether it counts towards the limit of forecast.Store.room
KINDS = {
    "traces": ("traces", ("body", "doc"), True), "forecasts": ("forecasts", ("doc",), True), "inputs": ("forecast_files", ("data",), True), "steps": ("forecast_steps", ("doc",), True),
    "attempts": ("forecast_attempts", ("attempt_id", "forecast_id", "began_at", "ended_at"), False), "references": ("diagnosis_references", ("doc",), False), "tombstones": ("storage_tombstones", ("doc",), False),
}
# Tables that hold the forecasts themselves, or values and no links. In every other table an id of a forecast or trace is a link that protects it.
NO_LINKS = {t for t, _, _ in KINDS.values()} - {"diagnosis_references"} | {"answers", "samples", "commands", "models", "meta", "storage_policy", "storage_archives", "sqlite_sequence"}

REFERENCES = "CREATE TABLE IF NOT EXISTS diagnosis_references (reference_id TEXT PRIMARY KEY, created_at TEXT, doc TEXT)"  # no route makes these any more; older databases and archives have them


class Refused(Exception):
    """Nothing was changed, and why."""


class Damaged(Exception):
    """An archive that can not be trusted."""


class Partly(Exception):
    """A cleanup that ended early. What is in `done` is gone and has its tombstones; everything else is as it was."""

    def __init__(self, why: str, done: list[str], what: str = "forecasts"):
        super().__init__(f"{why}. {len(done)} {what} were removed before that and have their tombstones; everything else is as it was. Make a new plan to go on")
        self.done = done


def _sha(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def _digest(doc: Any) -> str:
    return _sha(json.dumps(doc, sort_keys=True))


def _time(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def _step_hash(before: str, record: Mapping[str, Any]) -> str:
    return _sha(before + json.dumps(record, sort_keys=True))


def signature(created_at: str, state: str, doc: str, attempts: Iterable, answers: Iterable, steps: int, head: str | None) -> str:
    """One hash for everything that is stored about a forecast. Steps are covered by the end of their chain."""
    return _digest([created_at, state, doc, [list(a) for a in attempts], [list(a) for a in answers], steps, head])


# --- archive: reading ------------------------------------------------------------------------------


def _plain(exc: Exception) -> str:
    """What went wrong without the folders of this machine, for answers that others read."""
    return (exc.strerror or "the disk gave an error") if isinstance(exc, OSError) else str(exc)


def _outer(path: Path) -> tuple[str, str, str]:
    """Hash of all bytes before the last 64, those 64, and the hash of the whole file."""
    left, inner, whole = path.stat().st_size - OUTER, hashlib.sha256(), hashlib.sha256()
    if left < 0:
        raise Damaged(f"{path.name} is too short to be an archive")
    with path.open("rb") as f:
        while left:
            if not (block := f.read(min(left, 1 << 20))):
                raise Damaged(f"{path.name} became shorter while it was read")
            left -= len(block)
            inner.update(block)
            whole.update(block)
        end = f.read(OUTER)
    whole.update(end)
    return inner.hexdigest(), end.decode("latin-1"), whole.hexdigest()


class _Reader:
    """Entries of an archive whose outer hash was right. Each is checked against the manifest as it is read."""

    def __init__(self, path: Path):
        self.zip = zipfile.ZipFile(path)
        names = self.zip.namelist()
        self.manifest = json.loads(self.zip.read("manifest.json"))
        if self.manifest.get("format") != FORMAT:
            raise Damaged(f"the format is {self.manifest.get('format')!r}; this version reads {FORMAT}")
        if sorted(names) != sorted([*self.manifest["entries"], "manifest.json"]):
            raise Damaged("the archive holds other entries than its manifest names")

    def lines(self, name: str) -> Iterator[bytes]:
        want, seen, size = self.manifest["entries"][name], hashlib.sha256(), 0
        if self.zip.getinfo(name).file_size != want["bytes"]:
            raise Damaged(f"{name} has another size than in the manifest")
        with self.zip.open(name) as f:
            for line in f:
                seen.update(line)
                size += len(line)
                yield line
        if (seen.hexdigest(), size) != (want["sha256"], want["bytes"]):
            raise Damaged(f"{name} does not match its hash")

    def data(self, name: str) -> bytes:
        return b"".join(self.lines(name))

    def json(self, name: str) -> Any:
        return json.loads(self.data(name))

    def steps(self, f: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
        """The minutes of one forecast in order, with every link of the chain computed again."""
        chain, k = f["chain_start"], -1
        for k, line in enumerate(self.lines(f"steps/{f['forecast_id']}.jsonl")):
            row = json.loads(line)
            chain = _step_hash(chain, row["record"])
            if row["k"] != k or row["record"].get("k") != k:
                raise Damaged(f"step {k} of forecast {f['forecast_id']} is missing")
            if row["chain"] != chain:
                raise Damaged(f"step {k} of forecast {f['forecast_id']} does not fit to the ones before it")
            yield row
        if (k + 1, chain) != (f["steps"], f["chain_head"]):
            raise Damaged(f"the steps of forecast {f['forecast_id']} do not end as the manifest says")


@contextlib.contextmanager
def _opened(path: Path) -> Iterator[tuple[_Reader, str]]:
    """An archive with the right outer hash, and the hash of the file. Whatever goes wrong while it is read means damage."""
    reader = None
    try:
        inner, end, whole = _outer(path)
        if inner != end:
            raise Damaged("its bytes do not match the hash at its end")
        reader = _Reader(path)
        yield reader, whole
    except Damaged as exc:
        raise Damaged(f"{path.name} is damaged: {exc}") from exc
    except OSError as exc:
        raise Damaged(f"{path.name} can not be read: {exc.strerror or exc}") from exc
    except (zipfile.BadZipFile, zlib.error, ValueError, KeyError, TypeError, AttributeError, EOFError, RuntimeError, NotImplementedError) as exc:
        raise Damaged(f"{path.name} is damaged: {type(exc).__name__}: {exc}") from exc
    finally:
        if reader:
            reader.zip.close()


def _start(doc: Mapping[str, Any], text: bytes, epw: bytes, form: str) -> str:
    """Where the chain of a forecast begins: the hash of its inputs, as forecast.Forecaster makes it."""
    return _digest([form, doc["config"], doc["begin"], _sha(text), _sha(epw)])


def _checked(r: _Reader, f: Mapping[str, Any]) -> tuple[dict, dict]:
    """The stored rows of one forecast and its trace, after every link between them was followed. The steps are not read here."""
    row = r.json(f"forecasts/{f['forecast_id']}.json")
    doc, trace = json.loads(row["doc"]), r.json(f"traces/{f['trace_id']}.json")
    inputs = {name: r.data(f"inputs/{sha}") for name, sha in doc["files"].items()}
    recording = json.loads(trace["doc"])
    for what, right in (("the id", doc["forecast_id"] == f["forecast_id"]), ("an input file", all(_sha(inputs[n]) == s for n, s in doc["files"].items())),
                        ("the recording", doc["trace_id"] == recording["trace_id"] == f["trace_id"] and _sha(r.data(f"traces/{f['trace_id']}.jsonl")) == recording["file_sha256"] == doc["trace_sha256"]),
                        ("the start of the chain", f["chain_start"] == _start(doc, inputs["model.idf"], inputs["weather.epw"], f["step_format"])),
                        ("the result", doc["state"] != "done" or doc["result"]["chain"] == f["chain_head"]),
                        ("the signature", f["signature"] == signature(row["created_at"], row["state"], row["doc"], row["attempts"], row["answers"], f["steps"], f["chain_head"] if f["steps"] else None))):
        if not right:
            raise Damaged(f"{what} of forecast {f['forecast_id']} does not fit")
    for ref in f["references"]:
        named = json.loads(r.json(f"references/{ref}.json")["doc"])
        if named["reference_id"] != ref or {"forecast_id": f["forecast_id"], "chain": f["chain_head"]} not in [{k: u[k] for k in ("forecast_id", "chain")} for u in named["forecasts"]]:
            raise Damaged(f"the reference {ref} was not learned from forecast {f['forecast_id']} as it is here")
    return row, trace


def verify(path: Path) -> dict[str, Any]:
    """Read a whole archive: outer hash, every entry, every chain from the inputs to its last minute. Raises Damaged."""
    with _opened(Path(path)) as (r, whole):
        for name in r.manifest["entries"]:  # also entries that no forecast names
            if not name.startswith("steps/"):
                for _ in r.lines(name):
                    pass
        for f in r.manifest["forecasts"]:
            _checked(r, f)
            for _ in r.steps(f):
                pass
        return {"ok": True, "archive": Path(path).name, "sha256": whole, "bytes": Path(path).stat().st_size, "format": r.manifest["format"], "created_at": r.manifest["created_at"],
                "forecasts": [{k: f[k] for k in ("forecast_id", "steps", "chain_head", "signature", "references")} for f in r.manifest["forecasts"]]}


def read_back(path: Path, target: Path) -> dict[str, Any]:
    """The archive in a new run database, never in one that exists. A server with TWIN_DB on it shows the same series.

    It is made in a new folder beside the target and gets its name only when it is complete. Whoever makes a file with that name meanwhile
    keeps it as it is. A process that is killed leaves the folder, which nobody reads and which can be deleted.
    """
    from .api_forecast import Jobs
    target = Path(target)

    def free() -> None:
        for side in ("", *recovery.SIDE_FILES):
            if os.path.lexists(f"{target}{side}"):
                raise Refused(f"{target}{side} already exists; an archive is only read into a new file")
    free()
    checked = verify(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    own = Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=target.parent))
    draft, repo = own / "runs.db", None
    try:
        repo = SqliteRepository(str(draft))
        Jobs(repo)
        with _opened(Path(path)) as (r, whole), repo._transaction():
            if whole != checked["sha256"]:
                raise Damaged("it changed while it was read")
            put = repo.db.execute
            put(REFERENCES)
            for f in r.manifest["forecasts"]:
                row, trace = _checked(r, f)
                put("INSERT INTO forecasts VALUES (?, ?, ?, ?)", (f["forecast_id"], row["created_at"], row["state"], row["doc"]))
                put("INSERT OR IGNORE INTO traces VALUES (?, ?, ?, ?)", (f["trace_id"], trace["created_at"], trace["doc"], zlib.compress(r.data(f"traces/{f['trace_id']}.jsonl"))))
                for sha in json.loads(row["doc"])["files"].values():
                    put("INSERT OR IGNORE INTO forecast_files VALUES (?, ?)", (sha, zlib.compress(r.data(f"inputs/{sha}"))))
                for a in row["attempts"]:
                    put("INSERT INTO forecast_attempts (attempt_id, forecast_id, began_at, ended_at, cancel) VALUES (?, ?, ?, ?, ?)", (a[0], f["forecast_id"], *a[1:]))
                for ref in f["references"]:
                    held = r.json(f"references/{ref}.json")
                    put("INSERT OR IGNORE INTO diagnosis_references VALUES (?, ?, ?)", (ref, held["created_at"], held["doc"]))
                for a in row["answers"]:
                    put("INSERT INTO answers VALUES ('forecasts', ?, ?, ?)", a)
                for s in r.steps(f):
                    put("INSERT INTO forecast_steps VALUES (?, ?, ?, ?, ?, ?, ?)", (f["forecast_id"], s["k"], s["target"], s["chain"], zlib.compress(json.dumps(s["record"]).encode()), s["stored_at"], s["step_ms"]))
        busy = repo.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
        repo.close()
        if busy or any(Path(f"{draft}{side}").exists() for side in recovery.SIDE_FILES):
            raise StoreError("the new database could not be finished; nothing was kept of it")
        recovery.check_run_db(draft)
        sync_file(draft)
        free()
        try:
            _place_new(draft, target)
        except FileExistsError as exc:
            raise Refused(f"{target} was made by somebody else meanwhile; it stays as it is") from exc
    finally:
        if repo:
            repo.close()
        shutil.rmtree(own, ignore_errors=True)
    return {**checked, "into": str(target)}


def exercise(path: Path, work: Path, forecasts: list[dict[str, Any]]) -> dict[str, Any]:
    """Restore an archive into a new database and compare every forecast with what was exported."""
    read_back(path, work / "runs.db")
    repo = SqliteRepository(str(work / "runs.db"))
    try:
        keeper, steps = Keeper(repo, None, work), 0
        for want in forecasts:
            got = keeper._parts(want["forecast_id"])
            if (got["signature"], got["steps"], got["head"]) != (want["signature"], want["steps"], want["chain_head"]):
                raise Damaged(f"forecast {want['forecast_id']} came back other than it was exported")
            steps += got["steps"]
        return {"forecasts": len(forecasts), "steps": steps}
    except KeyError as exc:
        raise Damaged(f"{exc.args[0]} is not in the restored database") from exc
    finally:
        repo.close()


# --- archive: writing ------------------------------------------------------------------------------
class _Writer:
    def __init__(self, path: Path):
        self.path, self.zip, self.entries = path, zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED), {}

    def add(self, name: str, parts: Iterable[bytes]) -> None:
        if name in self.entries:  # a trace or a model that several forecasts share
            return
        seen, size = hashlib.sha256(), 0
        info = zipfile.ZipInfo(name)
        info.compress_type = zipfile.ZIP_DEFLATED
        with self.zip.open(info, "w", force_zip64=True) as f:
            for part in parts:
                f.write(part)
                seen.update(part)
                size += len(part)
        self.entries[name] = {"sha256": seen.hexdigest(), "bytes": size}

    def finish(self, manifest: Mapping[str, Any]) -> None:
        info = zipfile.ZipInfo("manifest.json")
        info.compress_type = zipfile.ZIP_DEFLATED
        self.zip.writestr(info, json.dumps({**manifest, "entries": self.entries}, indent=1))
        self.zip.comment = b"0" * OUTER
        self.zip.close()
        inner = _outer(self.path)[0]
        with self.path.open("r+b") as f:
            f.seek(-OUTER, os.SEEK_END)
            f.write(inner.encode())
        sync_file(self.path)


# --- the store of a server, or of the command line -------------------------------------------------
class _Attached(SqliteRepository):
    """The run database without what a server does at its start, which would mark the runs of another process as lost."""

    def __init__(self, path: Path, write: bool = False):
        if not path.is_file():
            raise StoreError(f"there is no run database at {path}")
        self.lock, self.path = threading.RLock(), str(path)
        self.db = sqlite3.connect(f"{path.resolve().as_uri()}?mode={'rw' if write else 'ro'}", uri=True, timeout=30, check_same_thread=False, isolation_level=None)


class Keeper:
    """Everything about room for traces and forecasts. `revisions` is the model store, whose candidates protect their forecasts."""

    def __init__(self, repo: Any, revisions: Any, folder: Path | None = None, *, create: bool = True, fault: Callable[[str], None] | None = None):
        self.repo, self.revisions, self.fault = repo, revisions, fault or (lambda _: None)
        self.path = None if getattr(repo, "path", ":memory:") == ":memory:" else Path(repo.path).resolve()
        named = os.environ.get("TWIN_ARCHIVE_DIR", "").strip()
        self.folder = folder or (Path(named).resolve() if named else self.path.parent / "archives" if self.path else None)
        if create:
            with repo._transaction():
                for sql in ("CREATE TABLE IF NOT EXISTS storage_policy (version INTEGER PRIMARY KEY, created_at TEXT, doc TEXT)",
                            "CREATE TABLE IF NOT EXISTS storage_archives (archive_id TEXT PRIMARY KEY, created_at TEXT, doc TEXT)",
                            "CREATE TABLE IF NOT EXISTS storage_tombstones (kind TEXT, id TEXT, created_at TEXT, doc TEXT, PRIMARY KEY (kind, id))",
                            *(f"CREATE TRIGGER IF NOT EXISTS {table}_{what.lower()} BEFORE {what} ON {table} BEGIN SELECT RAISE(ABORT, 'this record is only added to'); END"
                              for table in ("storage_policy", "storage_tombstones") for what in ("UPDATE", "DELETE"))):
                    repo.db.execute(sql)

    def _tables(self) -> set[str]:
        return {t for (t,) in self.repo._all("SELECT name FROM sqlite_master WHERE type = 'table'")}

    def _rows(self, table: str, sql: str, args: Iterable = ()) -> list[tuple]:
        """A database of an older version, or one that never saw a forecast, lacks tables."""
        return self.repo._all(sql, args) if table in self._tables() else []

    # --- report ----------------------------------------------------------------------------------
    def _by_day(self) -> dict[str, int]:
        """Bytes that count towards the limit, by the day on which they were stored, also those that were archived since."""
        days: dict[str, int] = {}
        for table, sql in (("traces", "SELECT SUBSTR(created_at, 1, 10), SUM(LENGTH(body) + LENGTH(doc)) FROM traces GROUP BY 1"),
                           ("forecasts", "SELECT SUBSTR(created_at, 1, 10), SUM(LENGTH(doc)) FROM forecasts GROUP BY 1"),
                           ("forecasts", "SELECT SUBSTR(day, 1, 10), SUM(size) FROM (SELECT MIN(f.created_at) AS day, (SELECT LENGTH(data) FROM forecast_files WHERE sha256 = n.value) AS size FROM forecasts f, json_each(f.doc, '$.files') n GROUP BY n.value) GROUP BY 1"),
                           ("forecast_steps", "SELECT SUBSTR(stored_at, 1, 10), SUM(LENGTH(doc)) FROM forecast_steps GROUP BY 1"),
                           ("storage_tombstones", "SELECT d.key, SUM(d.value) FROM storage_tombstones t, json_each(t.doc, '$.bytes_by_day') d GROUP BY 1")):
            for day, size in self._rows(table, sql):
                if day:
                    days[day] = days.get(day, 0) + (size or 0)
        return dict(sorted(days.items()))

    def _growth(self, now: dt.datetime) -> dict[str, Any]:
        days = self._by_day()
        midnight = lambda day: dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc)
        begin = max(midnight(min(days)), midnight(now.date().isoformat()) - (GROWTH_DAYS - 1) * DAY) if days else now
        used = {d: b for d, b in days.items() if midnight(d) >= begin}
        span = (now - begin) / DAY
        if span < LEAST_DAYS or len(used) < LEAST_DAYS:
            return {"bytes_per_day": None, "basis": f"not known: rows were stored on {len(used)} days within {max(0.0, span):.1f} days; at least {LEAST_DAYS} days of both are needed"}
        total = sum(used.values())
        return {"bytes_per_day": round(total / span), "basis": f"{total} bytes stored from {begin.date()} until now, {span:.1f} days, with rows on {len(used)} of them. Rows that were archived since are counted. It says what happens if this goes on, and no more",
                "from": begin.date().isoformat(), "days": round(span, 2), "bytes": total}

    @staticmethod
    def _when(left: float, growth: Mapping[str, Any], now: dt.datetime) -> str | None:
        rate = growth["bytes_per_day"]
        if left <= 0:
            return now.date().isoformat()
        if not rate or left / rate > 36500:
            return None
        return (now + left / rate * DAY).date().isoformat()

    def _inboxes(self, now: dt.datetime) -> list[dict[str, Any]]:
        from . import inbox
        out = []
        try:
            paths = recovery.inbox_files()
        except StoreError as exc:  # the rest of the report is right without them
            return [{"name": "TWIN_INBOX", "present": False, "error": str(exc)}]
        for path in paths:
            row: dict[str, Any] = {"name": path.name, "present": path.is_file(), "limit_bytes": inbox.MAX_BYTES}
            if row["present"]:
                try:
                    with inbox.Inbox(path, readonly=True) as box:
                        first, last = (box.db.execute(f"SELECT json_extract(doc, '$.ingested_at') FROM log WHERE kind != 'header' ORDER BY seq {way} LIMIT 1").fetchone() for way in ("", "DESC"))
                        size = box.db.execute("PRAGMA page_count").fetchone()[0] * box.db.execute("PRAGMA page_size").fetchone()[0]
                        row |= {"rows": box.head()[0], "readings": box.count(), "bytes": size}
                    span = (_time(last[0]) - _time(first[0])) / DAY if first else 0.0
                    row["growth_per_day"] = round(size / span) if span >= LEAST_DAYS else None
                    row["basis"] = f"file size over {span:.1f} days between the first and the last entry" if span >= LEAST_DAYS else f"not known: the entries span {span:.1f} days; at least {LEAST_DAYS} are needed"
                    row["limit_reached_on"] = self._when(inbox.MAX_BYTES - size, {"bytes_per_day": row["growth_per_day"]}, now)
                except (sqlite3.Error, ValueError, TypeError) as exc:
                    row["error"] = f"it can not be read: {exc}"
            out.append(row)
        return out

    def report(self, now: dt.datetime | None = None) -> dict[str, Any]:
        now = now or dt.datetime.now(dt.timezone.utc)
        kinds = {}
        for kind, (table, columns, counts) in KINDS.items():
            size = " + ".join(f"COALESCE(LENGTH({c}), 0)" for c in columns)
            rows, used = (self._rows(table, f"SELECT COUNT(*), COALESCE(SUM({size}), 0) FROM {table}") or [(0, 0)])[0]
            kinds[kind] = {"rows": rows, "bytes": used, "counts_towards_limit": counts}
        used, limit, growth = sum(k["bytes"] for k in kinds.values() if k["counts_towards_limit"]), int(forecast.MAX_STORED_MB * 1_000_000), self._growth(now)
        disk = None
        if self.path:
            pages, free, size = (self.repo._all(f"PRAGMA {p}")[0][0] for p in ("page_count", "freelist_count", "page_size"))
            left = shutil.disk_usage(self.path.parent).free
            disk = {"free_bytes": left, "database_bytes": pages * size, "reusable_bytes": free * size, "full_on": self._when(left + free * size, growth, now),
                    "note": "The database file does not become smaller after a cleanup. SQLite uses the reusable part again. Other users of the disk are not counted."}
        reached = self._when(limit - used, growth, now)
        return {"at": now.isoformat(), "kinds": kinds, "inboxes": self._inboxes(now), "limit": {"bytes": limit, "used_bytes": used, "left_bytes": max(0, limit - used), "share": round(used / limit, 4), "full": used > limit},
                "disk": disk, "growth": growth, "limit_reached_on": reached or "not known", "policy": self.policy(), "archives": len(self.archives()), "unlisted_archive_files": self.unlisted()}

    # --- policy ----------------------------------------------------------------------------------
    def policy(self) -> dict[str, Any]:
        rows = self._rows("storage_policy", "SELECT doc FROM storage_policy ORDER BY version DESC LIMIT 1")
        return json.loads(rows[0][0]) if rows else dict(DEFAULT)

    def policies(self) -> list[dict[str, Any]]:
        return [json.loads(d) for (d,) in self._rows("storage_policy", "SELECT doc FROM storage_policy ORDER BY version")]

    def set_policy(self, expected_version: int, keep: str, older_than_days: int | None, keep_newest: int, by: str) -> dict[str, Any]:
        """A policy only says what a plan may list. It never deletes anything."""
        if keep not in ("everything", "recent") or (keep == "recent") != (older_than_days is not None):
            raise ValueError("keep is 'everything', or 'recent' together with older_than_days")
        with self.repo._transaction():
            if (now := self.policy()["version"]) != expected_version:
                raise Refused(f"the policy is version {now}, not {expected_version}; read it again")
            doc = {"version": now + 1, "keep": keep, "older_than_days": older_than_days, "keep_newest": keep_newest, "created_at": utc_now(), "by": by}
            self.repo.db.execute("INSERT INTO storage_policy VALUES (?, ?, ?)", (doc["version"], doc["created_at"], json.dumps(doc)))
        return doc

    # --- what is stored about one forecast ---------------------------------------------------------
    def _parts(self, key: str) -> dict[str, Any]:
        with self.repo.lock:
            rows = self.repo._all("SELECT created_at, state, doc FROM forecasts WHERE forecast_id = ?", (key,))
            if not rows:
                gone = self.tombstone("forecast", key)
                raise KeyError(f"forecast {key} is archived in {gone['archive']['name']}" if gone else f"no such forecast: {key}")
            created, state, text = rows[0]
            attempts = self._rows("forecast_attempts", "SELECT attempt_id, began_at, ended_at, cancel FROM forecast_attempts WHERE forecast_id = ? ORDER BY rowid", (key,))
            answers = self.repo._all("SELECT key, body, answer FROM answers WHERE scope = 'forecasts' AND json_extract(answer, '$.forecast_id') = ? ORDER BY key", (key,))
            steps, last = self.repo._all("SELECT COUNT(*), MAX(stored_at) FROM forecast_steps WHERE forecast_id = ?", (key,))[0]
            head = self.repo._all("SELECT chain FROM forecast_steps WHERE forecast_id = ? ORDER BY k DESC LIMIT 1", (key,))
        head = head[0][0] if head else None
        return {"created_at": created, "state": state, "text": text, "doc": json.loads(text), "attempts": attempts, "answers": answers, "steps": steps, "head": head, "last": max(filter(None, (created, last)), key=_time),
                "open": state in UNFINISHED or any(a[2] is None for a in attempts), "signature": signature(created, state, text, attempts, answers, steps, head)}

    def _busy(self) -> list[str]:
        """Forecasts that wait or run."""
        return [k for (k,) in self._rows("forecasts", "SELECT forecast_id FROM forecasts WHERE state IN ('queued', 'running')")] + \
               [k for (k,) in self._rows("forecast_attempts", "SELECT forecast_id FROM forecast_attempts WHERE ended_at IS NULL")]

    # --- archives --------------------------------------------------------------------------------
    @property
    def copies(self) -> Path | None:
        from . import second_copy
        return second_copy.folder("forecasts")

    def _copy_missing(self, archive: Mapping[str, Any], check: Callable[[Path], dict[str, Any]] | None = None) -> str:
        from . import second_copy
        return second_copy.why_not(archive, self.copies, [self.folder, *([self.path.parent] if self.path else [])], check)

    def copy_archive(self, archive_id: str, where: str, by: str) -> dict[str, Any]:
        """A second copy on another disk, and a test that every forecast can be had back from it."""
        from . import second_copy
        row = next((a for a in self.archives() if a["archive_id"] == archive_id), None)
        if row is None:
            raise KeyError("no such archive")
        with self._alone() as folder:
            return second_copy.make(row, folder, self.copies, [self.path.parent] if self.path else [], where=where, by=by, now=utc_now(), verify=verify, restore=lambda path, work: exercise(path, work, row["forecasts"]))

    def archives(self) -> list[dict[str, Any]]:
        out = [json.loads(d) for (d,) in self._rows("storage_archives", "SELECT doc FROM storage_archives ORDER BY created_at, archive_id")]
        from . import second_copy
        return [{**a, "present": bool(self.folder and (self.folder / a["name"]).is_file()), "second_copy": second_copy.short(a, self.copies)} for a in out]

    def unlisted(self) -> list[dict[str, Any]]:
        """Files in the archive folder that no list names: from an export that failed or was killed, or put there by somebody. None is ever deleted."""
        if self.folder is None or not self.folder.is_dir():
            return []
        known = {a["name"] for a in self.archives()}
        found = [p for pattern in ("*.zip", ".export-*/*", ".forecasts-*.part") for p in self.folder.glob(pattern) if p.is_file() and p.name not in known or p.parent != self.folder]
        return [{"name": p.relative_to(self.folder).as_posix(), "bytes": p.stat().st_size} for p in sorted(found) if p.is_file()]

    def tombstone(self, kind: str, key: str) -> dict[str, Any] | None:
        rows = self._rows("storage_tombstones", "SELECT doc FROM storage_tombstones WHERE kind = ? AND id = ?", (kind, key))
        return json.loads(rows[0][0]) if rows else None

    def tombstones(self) -> list[dict[str, Any]]:
        return [json.loads(d) for (d,) in self._rows("storage_tombstones", "SELECT doc FROM storage_tombstones ORDER BY created_at, kind, id")]

    @contextlib.contextmanager
    def _alone(self) -> Iterator[Path]:
        """One export or cleanup at a time, also between processes."""
        if self.folder is None:
            raise Refused("the runs are only kept in memory; set TWIN_DB, or TWIN_ARCHIVE_DIR for a folder for archives")
        try:
            lock = recovery.StoreLock(self.folder / "archives", exclusive=True, busy="busy")
        except StoreError as exc:
            raise Refused("another export or cleanup is running") from exc
        with lock:
            yield self.folder

    def export(self, keys: Iterable[str], now: dt.datetime | None = None) -> dict[str, Any]:
        """Write the forecasts with all they came from, read the file again, and only then give it its name and list it."""
        keys = list(dict.fromkeys(keys))
        if not 1 <= len(keys) <= MOST_IN_ONE:
            raise ValueError(f"name 1 to {MOST_IN_ONE} forecasts")
        for key in keys:
            if self._parts(key)["open"]:
                raise Refused(f"forecast {key} is waiting or running; export it when it has ended")
        with self._alone() as folder:
            marks = ",".join("?" * len(keys))
            need = self.repo._all(f"SELECT COALESCE(SUM(LENGTH(doc)), 0) FROM forecast_steps WHERE forecast_id IN ({marks})", keys)[0][0] + \
                self.repo._all(f"SELECT COALESCE(SUM(LENGTH(body)), 0) FROM traces WHERE trace_id IN (SELECT json_extract(doc, '$.trace_id') FROM forecasts WHERE forecast_id IN ({marks}))", keys)[0][0]
            if (free := shutil.disk_usage(folder).free) < need + SPARE_BYTES:
                raise forecast.Overfull(f"the archive may need {need} bytes, and {SPARE_BYTES} must stay free; the disk has {free}")
            began, archive_id, created = time.perf_counter(), str(uuid.uuid4()), (now or dt.datetime.now(dt.timezone.utc)).isoformat()
            name = f"forecasts-{created[:10].replace('-', '')}-{archive_id[:8]}.zip"
            final = folder / name
            work = Path(tempfile.mkdtemp(prefix=".export-", dir=folder))  # only this export works in here
            draft, made, tried = work / name, False, False

            def left() -> str:
                """What a failure leaves. A file that has its name stays: nobody can check and delete it in one step."""
                return f"{final.name} is in the archive folder and not listed. It was kept. Look at it with 'verify', and export again" if tried and os.path.lexists(final) else "nothing was kept of it"

            try:
                try:
                    out = _Writer(draft)
                except FileExistsError as exc:
                    raise Refused(f"another program has made {draft.name}; it stays as it is, try again") from exc
                made = True
                try:
                    rows = [self._write(out, key) for key in keys]
                    out.finish({"format": FORMAT, "archive_id": archive_id, "created_at": created, "forecast_format": forecast.FORMAT, "model_store_id": self.revisions.store_id() if self.revisions else None, "forecasts": rows})
                finally:
                    if out.zip.fp:
                        with contextlib.suppress(OSError, ValueError):
                            out.zip.close()
                self.fault("written")
                wrote, began = time.perf_counter() - began, time.perf_counter()
                seen = verify(draft)
                if [f["signature"] for f in seen["forecasts"]] != [self._parts(key)["signature"] for key in keys]:
                    raise Refused("a forecast changed while it was exported; nothing was kept")
                self.fault("verified")
                tried = True
                try:
                    _place_new(draft, final)
                except FileExistsError as exc:
                    tried = False
                    raise Refused(f"another program has made {final.name}; it stays as it is, try again") from exc
                doc = {"archive_id": archive_id, "name": name, "sha256": seen["sha256"], "bytes": seen["bytes"], "format": FORMAT, "created_at": created, "verified_at": utc_now(), "forecasts": seen["forecasts"],
                       "write_s": round(wrote, 3), "verify_s": round(time.perf_counter() - began, 3)}
                self.repo._all("INSERT INTO storage_archives VALUES (?, ?, ?)", (archive_id, created, json.dumps(doc)))
            except (OSError, sqlite3.OperationalError) as exc:
                raise forecast.Overfull(f"the archive could not be written ({_plain(exc)}); {left()}. No forecast was deleted") from exc
            finally:
                with contextlib.suppress(OSError):
                    if made:
                        draft.unlink(missing_ok=True)
                    work.rmdir()  # stays when somebody else put something in it
        return doc

    def _entries(self, key: str, p: Mapping[str, Any]) -> Iterator[tuple[str, Callable[[], Iterable[bytes]]]]:
        """Everything that is stored about a forecast, as the entries of an archive. Writing and comparing both use this, so no column can be left out of one of them."""
        doc, trace_id = p["doc"], p["doc"]["trace_id"]
        traces = self.repo._all("SELECT created_at, doc, body FROM traces WHERE trace_id = ?", (trace_id,))
        if not traces:
            raise Refused(f"the recording of forecast {key} is not stored any more, so an archive of it would not be complete")
        yield f"traces/{trace_id}.json", lambda: [json.dumps({"created_at": traces[0][0], "doc": traces[0][1]}).encode()]
        yield f"traces/{trace_id}.jsonl", lambda: [zlib.decompress(traces[0][2])]
        store = object.__new__(forecast.Store)
        store.repo = self.repo
        for sha in dict.fromkeys(doc["files"].values()):
            yield f"inputs/{sha}", lambda sha=sha: [store.file(sha)]
        yield f"forecasts/{key}.json", lambda: [json.dumps({"created_at": p["created_at"], "state": p["state"], "doc": p["text"], "attempts": p["attempts"], "answers": p["answers"]}).encode()]

        def steps() -> Iterator[bytes]:
            for k, target, chain, record, stored_at, step_ms in self.repo._all("SELECT k, target, chain, doc, stored_at, step_ms FROM forecast_steps WHERE forecast_id = ? ORDER BY k", (key,)):
                yield json.dumps({"k": k, "target": target, "chain": chain, "stored_at": stored_at, "step_ms": step_ms})[:-1].encode() + b', "record": ' + zlib.decompress(record) + b"}\n"
        yield f"steps/{key}.jsonl", steps
        for ref, created, text in self._references(key):
            yield f"references/{ref}.json", lambda created=created, text=text: [json.dumps({"created_at": created, "doc": text}).encode()]

    def _references(self, key: str) -> list[tuple]:
        return self._rows("diagnosis_references", "SELECT DISTINCT r.reference_id, r.created_at, r.doc FROM diagnosis_references r, json_each(r.doc, '$.forecasts') u WHERE json_extract(u.value, '$.forecast_id') = ? ORDER BY 1", (key,))

    def _held(self, key: str, p: Mapping[str, Any], archive: Mapping[str, Any], seen: dict[str, str] | None = None, stays: Iterable[str] = ()) -> bool:
        """Whether an archive holds every stored byte of a forecast as it is now. seen: hashes that are known already. stays: entries that are not going to be deleted."""
        seen, stays = {} if seen is None else seen, set(stays)
        try:
            for name, parts in self._entries(key, p):
                if name in stays:
                    continue
                if name not in seen:
                    sha = hashlib.sha256()
                    for part in parts():
                        sha.update(part)
                    seen[name] = sha.hexdigest()
                if archive["entries"].get(name, {}).get("sha256") != seen[name]:
                    return False
        except (LookupError, ValueError, TypeError, RuntimeError, zlib.error):  # what is stored can not be read, so nobody can say that it is held
            return False
        return True

    def _write(self, out: _Writer, key: str) -> dict[str, Any]:
        p = self._parts(key)
        doc, trace_id, entries = p["doc"], p["doc"]["trace_id"], dict(self._entries(key, p))
        inputs = {name: entries[f"inputs/{sha}"]()[0] for name, sha in doc["files"].items()}
        rows = self.repo._all("SELECT k, target, chain, doc FROM forecast_steps WHERE forecast_id = ? ORDER BY k LIMIT 1", (key,))
        form = json.loads(zlib.decompress(rows[0][3])).get("format") if rows else forecast.FORMAT
        start = _start(doc, inputs["model.idf"], inputs["weather.epw"], form or "")
        if rows and _step_hash(start, json.loads(zlib.decompress(rows[0][3]))) != rows[0][2]:
            raise Refused(f"the minutes of forecast {key} do not fit to its inputs, or are of a version that this one can not check; it stays as it is")
        for name, parts in entries.items():
            if name not in out.entries:  # a trace or a model that several forecasts share
                out.add(name, parts())
        return {"forecast_id": key, "references": [r[0] for r in self._references(key)], "title": doc.get("title"), "state": p["state"], "trace_id": trace_id, "steps": p["steps"], "step_format": form or "", "chain_start": start, "chain_head": p["head"] or start, "signature": p["signature"]}

    # --- plan ------------------------------------------------------------------------------------
    def _links(self) -> dict[str, list[str]]:
        """Ids that something else in the run database or the model store names, and what names them."""
        out: dict[str, list[str]] = {}

        def found(text: Any, why: str) -> None:
            for key in set(UUID.findall(text)) if isinstance(text, str) else ():
                if why not in out.setdefault(key, []):
                    out[key].append(why)
        for table in sorted(self._tables() - NO_LINKS):
            columns = [f'"{c[1]}"' for c in self.repo._all(f'PRAGMA table_info("{table}")') if c[2].upper() != "BLOB"]
            for row in self.repo._all(f'SELECT {", ".join(columns)} FROM "{table}"') if columns else ():
                why = f"the reference for diagnosis {row[0]} was learned from it" if table == "diagnosis_references" else f"it is named in {table}"
                for value in row:
                    found(value, why)
        if self.revisions:
            for c in self.revisions.candidates():
                found(json.dumps(c), f"the candidate {c['id']} names it")
            found(json.dumps(self.revisions.history()), "the history of the models names it")
            for i in self.revisions.imports():
                found(json.dumps(i), f"the import {i.get('id')} names it")
        return out

    def _files(self) -> dict[str, dict[str, Any]]:
        """Listed archives that are there and have the listed bytes, newest first, each with the hashes of its entries."""
        out = {}
        for a in reversed(self.archives()):
            path = self.folder / a["name"] if a["present"] else None
            with contextlib.suppress(OSError, Damaged):
                if path and path.stat().st_size == a["bytes"]:
                    with _opened(path) as (r, whole):
                        if whole == a["sha256"]:
                            out[a["archive_id"]] = {**a, "entries": r.manifest["entries"], "copy_missing": self._copy_missing(a)}
        return out

    def plan(self, now: dt.datetime | None = None, good: Mapping[str, dict[str, Any]] | None = None) -> dict[str, Any]:
        """A dry run. The hash covers everything that would go, everything that stays and why."""
        now = now or dt.datetime.now(dt.timezone.utc)
        good = self._files() if good is None else good
        with self.repo.lock:
            policy, links = self.policy(), self._links()
            candidates = {c["sha256"]: c["id"] for c in self.revisions.candidates()} if self.revisions else {}
            exported: dict[str, list[dict[str, Any]]] = {}
            seen: dict[str, str] = {}
            for a in good.values():
                for f in a["forecasts"]:
                    exported.setdefault(f["signature"], []).append(a)
            keys = [k for (k,) in self._rows("forecasts", "SELECT forecast_id FROM forecasts ORDER BY created_at DESC, forecast_id")]
            items, protected, users = [], [], {}
            for n, key in enumerate(keys):
                p = self._parts(key)
                doc, why = p["doc"], []
                users.setdefault(doc["trace_id"], []).append(key)
                if p["open"]:
                    why.append("it is waiting or running")
                if policy["keep"] == "everything":
                    why.append("the policy keeps everything")
                else:
                    if now - _time(p["last"]) < policy["older_than_days"] * DAY:
                        why.append(f"it is newer than {policy['older_than_days']} days")
                    if n < policy["keep_newest"]:
                        why.append(f"it is one of the newest {policy['keep_newest']}")
                why += links.get(key, [])
                if (sha := (doc.get("model") or {}).get("sha256")) in candidates:
                    why.append(f"its model is the open candidate {candidates[sha]}")
                holds = [a for a in exported.get(p["signature"], ()) if why or self._held(key, p, a, seen)]  # what stays for another reason is not compared
                archive = next((a for a in holds if not a["copy_missing"]), None)
                if not archive:
                    why.append(f"no archive with a second copy holds it: {holds[0]['copy_missing']}" if holds else "no verified archive holds it as it is now")
                row = {"forecast_id": key, "title": doc.get("title"), "state": p["state"], "created_at": p["created_at"], "steps": p["steps"], "chain_head": p["head"], "signature": p["signature"]}
                if why:
                    protected.append({"kind": "forecast", "id": key, "title": doc.get("title"), "why": why})
                else:
                    size = self.repo._all("SELECT COALESCE(SUM(LENGTH(doc)), 0) FROM forecast_steps WHERE forecast_id = ?", (key,))[0][0]
                    items.append({**row, "trace_id": doc["trace_id"], "files": sorted(set(doc["files"].values())), "keys": len(p["answers"]), "attempts": len(p["attempts"]), "bytes": size + len(p["text"]), "archive": {k: archive[k] for k in ("archive_id", "name", "sha256")}})
            items.reverse()  # the oldest goes first
            going = {i["forecast_id"] for i in items}
            traces, files = [], []
            for key, size in self._rows("traces", "SELECT trace_id, LENGTH(body) + LENGTH(doc) FROM traces ORDER BY created_at, trace_id"):
                why = list(links.get(key, []))
                if key not in users:
                    why.append("no forecast uses it, so no archive holds it")
                elif rest := [f for f in users[key] if f not in going]:
                    why.append(f"{len(rest)} forecasts that stay use it")
                (protected if why else traces).append({"kind": "trace", "id": key, "why": why} if why else {"trace_id": key, "bytes": size})
            stay = {sha for (sha,) in self._rows("forecasts", f"SELECT DISTINCT n.value FROM forecasts f, json_each(f.doc, '$.files') n WHERE f.forecast_id NOT IN (SELECT value FROM json_each(?))", (json.dumps(sorted(going)),))}
            for sha in sorted({s for i in items for s in i["files"]} - stay):
                files.append({"sha256": sha, "bytes": self.repo._all("SELECT LENGTH(data) FROM forecast_files WHERE sha256 = ?", (sha,))[0][0]})
            busy = sorted(set(self._busy()))
        content = {"policy": policy, "forecasts": items, "traces": traces, "inputs": files, "protected": protected}
        return {**content, "plan_hash": _digest(content), "confirm": f"delete {len(items)} forecasts", "bytes_gained": sum(x["bytes"] for x in (*items, *traces, *files)),
                "waiting_or_running": busy, "note": "Nothing was deleted. A cleanup can not be undone in this database; the archives stay readable with 'python -m twin_server.retention read'."}

    # --- apply -----------------------------------------------------------------------------------
    def _idle(self) -> None:
        if busy := self._busy():
            raise Refused(f"forecast {busy[0]} is waiting or running; nothing is removed meanwhile")

    def apply(self, plan_hash: str, confirm: str | None, by: str, now: dt.datetime | None = None) -> dict[str, Any]:
        """Remove what the plan with this hash lists. confirm None: the caller asked for the hash itself in another way."""
        with self._alone() as folder:
            self._idle()
            good = self._files()
            before = self.plan(now, good)
            self._same(before, plan_hash)
            if not before["forecasts"]:
                raise Refused("the plan lists nothing to delete")
            if confirm is not None and confirm != before["confirm"]:
                raise Refused(f"to confirm, send exactly: {before['confirm']}")
            from . import second_copy
            pairs: dict[str, second_copy.Pair] = {}
            for archive_id in dict.fromkeys(i["archive"]["archive_id"] for i in before["forecasts"]):
                a = good[archive_id]
                try:
                    seen = verify(folder / a["name"])
                except OSError as exc:
                    raise Refused(f"{a['name']} can not be read: {_plain(exc)}. Export its forecasts again") from exc
                except Damaged as exc:
                    raise Refused(f"{exc}. Export its forecasts again") from exc
                if (seen["sha256"], seen["forecasts"]) != (a["sha256"], a["forecasts"]):
                    raise Refused(f"{a['name']} is not the archive that was listed; export its forecasts again")
                if why := self._copy_missing(a, verify):
                    raise Refused(f"{a['name']} is not enough: {why}")
                pairs[archive_id] = second_copy.Pair(a, folder, self.copies, [self.path.parent] if self.path else [])
            self.fault("verified")
            done: list[str] = []
            with self.repo.lock:  # nobody starts, resumes or stores anything until the last transaction
                self._idle()
                self._same(self.plan(now, good), plan_hash)
                for item in before["forecasts"]:
                    try:
                        pair = pairs[item["archive"]["archive_id"]]

                        def there(ask: Callable[[], None] = pair.still) -> None:
                            try:
                                ask()
                            except Refused as exc:
                                raise sqlite3.IntegrityError(str(exc)) from exc
                        there(pair.again)
                        self._remove(item, good[item["archive"]["archive_id"]], there, {t["trace_id"] for t in before["traces"]}, plan_hash, by)
                    except (OSError, sqlite3.Error) as exc:
                        raise Partly(_plain(exc), done) from exc
                    done.append(item["forecast_id"])
                    self.fault("removed")
        return {"plan_hash": plan_hash, "removed": done, "traces": [t["trace_id"] for t in before["traces"]], "bytes_gained": before["bytes_gained"], "note": "The space is used again by this database; its file does not become smaller."}

    @staticmethod
    def _same(plan: Mapping[str, Any], plan_hash: str) -> None:
        if plan["plan_hash"] != plan_hash:
            raise Refused("something changed since this plan was made, or it was applied already; look at a new plan")

    def _remove(self, item: Mapping[str, Any], archive: Mapping[str, Any], there: Callable[[], None], traces: set[str], plan_hash: str, by: str) -> None:
        run, one = self.repo.db.execute, lambda sql, *a: self.repo.db.execute(sql, a).fetchone()
        key, trace_id = item["forecast_id"], item["trace_id"]
        with self.repo._transaction():
            p = self._parts(key)
            if p["signature"] != item["signature"]:
                raise sqlite3.IntegrityError(f"forecast {key} changed")
            # Nobody can write from here on. What the plan found is looked at once more, and every byte that goes is compared with the archive.
            if busy := self._busy():
                raise sqlite3.IntegrityError(f"forecast {busy[0]} is waiting or running")
            if why := self._links().get(key):
                raise sqlite3.IntegrityError(f"forecast {key} is needed: {why[0]}")
            used = {f"inputs/{sha}" for sha in item["files"] if one("SELECT 1 FROM forecasts f, json_each(f.doc, '$.files') n WHERE n.value = ? AND f.forecast_id != ? LIMIT 1", sha, key)}
            if trace_id not in traces or one("SELECT 1 FROM forecasts WHERE json_extract(doc, '$.trace_id') = ? AND forecast_id != ? LIMIT 1", trace_id, key):
                used |= {f"traces/{trace_id}.json", f"traces/{trace_id}.jsonl"}
            if not self._held(key, p, archive, stays=used):
                raise sqlite3.IntegrityError(f"forecast {key} is not the same as in {item['archive']['name']} any more; export it again")
            there()
            days: dict[str, int] = {}
            add = lambda day, size: days.__setitem__(day[:10], days.get(day[:10], 0) + size)
            add(p["created_at"], len(p["text"]))
            for day, size in run("SELECT SUBSTR(stored_at, 1, 10), SUM(LENGTH(doc)) FROM forecast_steps WHERE forecast_id = ? GROUP BY 1", (key,)).fetchall():
                add(day, size)
            for sql in ("DELETE FROM forecast_steps WHERE forecast_id = ?", "DELETE FROM forecast_attempts WHERE forecast_id = ?", "DELETE FROM forecasts WHERE forecast_id = ?",
                        "DELETE FROM answers WHERE scope = 'forecasts' AND json_extract(answer, '$.forecast_id') = ?"):
                run(sql, (key,))
            self.fault("deleted")
            for sha in item["files"]:
                if not one("SELECT 1 FROM forecasts f, json_each(f.doc, '$.files') n WHERE n.value = ? LIMIT 1", sha):
                    first = one("SELECT MIN(json_extract(t.doc, '$.created_at')) FROM storage_tombstones t, json_each(t.doc, '$.files') n WHERE t.kind = 'forecast' AND n.value = ?", sha)[0]
                    add(min(first or p["created_at"], p["created_at"]), one("SELECT LENGTH(data) FROM forecast_files WHERE sha256 = ?", sha)[0])  # stored with the first forecast that used it
                    run("DELETE FROM forecast_files WHERE sha256 = ?", (sha,))
            common = {"archived_at": utc_now(), "by": by, "plan_hash": plan_hash, "archive": item["archive"]}
            put = lambda kind, name, doc: run("INSERT INTO storage_tombstones VALUES (?, ?, ?, ?)", (kind, name, common["archived_at"], json.dumps({"kind": kind, "id": name, **doc, **common})))
            if trace_id in traces and not one("SELECT 1 FROM forecasts WHERE json_extract(doc, '$.trace_id') = ? LIMIT 1", trace_id):
                created, text, size = one("SELECT created_at, doc, LENGTH(body) + LENGTH(doc) FROM traces WHERE trace_id = ?", trace_id)
                run("DELETE FROM traces WHERE trace_id = ?", (trace_id,))
                put("trace", trace_id, {"title": json.loads(text).get("name"), "created_at": created, "file_sha256": json.loads(text)["file_sha256"], "bytes_by_day": {created[:10]: size}})
            put("forecast", key, {"title": p["doc"].get("title"), "created_at": p["created_at"], "state": p["state"], "steps": p["steps"], "chain_head": p["head"], "signature": p["signature"], "trace_id": trace_id, "trace_sha256": p["doc"]["trace_sha256"], "files": p["doc"]["files"], "bytes_by_day": days})
            self.fault("tombstone")
            there()  # both copies once more, right before the commit


# --- command line ------------------------------------------------------------------------------------
@contextlib.contextmanager
def _at_hand(write: bool = False, alone: bool = False) -> Iterator[Keeper]:
    store, run_db = model_workspace.store_path(), model_workspace.run_db_path()
    if run_db is None:
        raise StoreError("set TWIN_DB to the run database file")
    if not store.is_file():
        raise StoreError(f"there is no model store at {store}; without it nobody knows which forecasts its candidates protect")
    with recovery.alone(store, run_db) if alone else recovery.StoreLock(store):
        recovery.require_finished(store, run_db)
        repo = _Attached(run_db, write)
        try:
            yield Keeper(repo, ModelStore(store), create=write)
        finally:
            repo.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m twin_server.retention", description="Room for traces and forecasts: report, export, verify, plan. TWIN_DB and TWIN_MODEL_DB name the databases.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("report", help="what is used, how fast it grows, and when the limit is reached")
    sub.add_parser("export", help="write a checked archive").add_argument("forecast_ids", nargs="+")
    sub.add_parser("verify", help="read an archive and check every hash and chain").add_argument("archive", type=Path)
    back = sub.add_parser("read", help="read an archive into a new run database")
    back.add_argument("archive", type=Path)
    back.add_argument("--into", type=Path, required=True)
    copy = sub.add_parser("copy", help="put a second copy on another disk (TWIN_ARCHIVE_COPY_DIR) and restore it for a test")
    copy.add_argument("archive_id")
    copy.add_argument("--where", required=True, help="where that disk is, in words")
    sub.add_parser("plan", help="what a cleanup would delete, and what it would not")
    sub.add_parser("apply", help="delete what a plan listed; the server must be stopped").add_argument("--yes-delete", required=True, metavar="PLAN_HASH")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "verify":
            doc = verify(args.archive)
        elif args.cmd == "read":
            doc = read_back(args.archive, args.into)
        else:
            with _at_hand(write=args.cmd in ("export", "copy", "apply"), alone=args.cmd == "apply") as keeper:
                doc = {"report": keeper.report, "plan": keeper.plan, "export": lambda: keeper.export(args.forecast_ids), "copy": lambda: keeper.copy_archive(args.archive_id, args.where, "command line"), "apply": lambda: keeper.apply(args.yes_delete, None, "command line")}[args.cmd]()
        print(json.dumps(doc, indent=2))
        return 0
    except (Refused, Damaged, Partly, forecast.Overfull, StoreError, KeyError, ValueError, OSError, sqlite3.Error) as exc:
        print(json.dumps({"ok": False, "error": type(exc).__name__, "detail": str(exc).strip("'\"")}, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
