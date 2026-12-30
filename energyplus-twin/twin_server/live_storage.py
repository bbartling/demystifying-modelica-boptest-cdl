"""How much room the live predictions take, what happens when it runs out, and the only way to delete some of them.

    budget and free disk    a warning first; then predictions stop, and go on by themselves when there is room again
    export                  finished segments with their readings, model and weather in one checked archive
    plan, apply             deletes exactly what a plan listed, after a person allowed it and typed the hash of the plan

Nothing is deleted by default and nothing here runs by itself. A segment is the smallest part, because its predictions are one chain and its
readings one file. It is only removed when a listed archive, read again, holds it exactly as it is now.

  python -m twin_server.live_storage verify <archive>
  python -m twin_server.live_storage read <archive> --into <new folder>     a second server with TWIN_LIVE_DIR on it shows the same series
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import uuid
import zlib
from pathlib import Path
from typing import Any, Iterable, Iterator

from . import inbox, retention
from .model_store import StoreError, _place_new, _place_new_folder, copy_database, sync_file
from .retention import Damaged, Refused

FORMAT = "twin-live-archive/v1"
MB = 1_000_000
DEFAULT = {"version": 0, "budget_mb": 20_000, "warn_share": 0.8, "pause_free_mb": 1000, "warn_free_mb": 5000, "keep": "everything", "older_than_days": None, "at": None, "by": None}
RESUME = 0.95  # of the budget; and 1.1 of the free disk. Without a gap it would stop and start around the limit
OVER = 1.05  # readings are still taken up to here, so that a short pause leaves no hole in the warm-up
MOST_IN_ONE = 100  # segments in one archive
MOST_LISTED = 100
DAY = dt.timedelta(days=1)
SIDES = ("", "-wal", "-shm", ".lock")
TABLES = {"steps": "k", "truths": "id"}


class Full(Exception):
    """There is no room for more readings."""


def _sha(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def _file_sha(path: Path) -> str:
    seen = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            seen.update(block)
    return seen.hexdigest()


def _rows(db: Any, segment: str) -> Iterator[tuple[str, tuple]]:
    for table, order in TABLES.items():
        after, column = -1, order
        while got := db(f"SELECT {column}, * FROM {table} WHERE segment = ? AND {column} > ? ORDER BY {column} LIMIT 200", segment, after):
            for row in got:
                yield table, row[1:]
            after = got[-1][0]


def signature(db: Any, segment: str) -> dict[str, Any]:
    """Counts and one hash over every column of every row of a segment. `db` runs a query and gives all rows."""
    seen, counts, last = hashlib.sha256(), dict.fromkeys(TABLES, 0), None
    head = db("SELECT segment, began_at, doc FROM segments WHERE segment = ?", segment)
    if not head:
        raise KeyError(f"no segment {segment}")
    seen.update(json.dumps(head[0]).encode())
    for table, row in _rows(db, segment):
        seen.update(json.dumps([table, *(_sha(v) if isinstance(v, bytes) else v for v in row)]).encode())
        counts[table] += 1
        last = row[3] if table == "steps" else last
    return {"segment": segment, **counts, "last_target": last, "sha256": seen.hexdigest()}


def _box_state(path: Path) -> dict[str, Any]:
    """How many entries an inbox has and the end of its chain."""
    with contextlib.closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)) as db:
        row = db.execute("SELECT seq, hash FROM log ORDER BY seq DESC LIMIT 1").fetchone()
    return {"name": path.name, "entries": row[0] if row else 0, "head": row[1] if row else None}


def _reader(path: Path) -> Any:
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    return db, lambda sql, *args: db.execute(sql, args).fetchall()


class Room:
    """Belongs to a live.Live. The book must be open for everything except the state of the disk."""

    def __init__(self, live: Any, archives: Path | None = None):
        self.live, self._archives, self.paused = live, archives, False

    @property
    def archives_folder(self) -> Path | None:
        named = os.environ.get("TWIN_ARCHIVE_DIR", "").strip()
        base = self._archives or (Path(named).resolve() if named else self.live.folder.parent / "archives" if self.live.folder else None)
        return base / "live" if base else None  # apart from the archives of forecasts, which list what lies beside them

    # --- how full it is ---------------------------------------------------------------------------
    def policy(self) -> dict[str, Any]:
        rows = self.live.book.rows("SELECT doc FROM policies ORDER BY version DESC LIMIT 1") if self.live.book else []
        return {**DEFAULT, **json.loads(rows[0][0])} if rows else dict(DEFAULT)

    def _free(self) -> int:
        return shutil.disk_usage(self.live.folder).free

    def usage(self) -> dict[str, int]:
        """Bytes of the live folder. What a cleanup freed inside the database file is used again first, so it does not count."""
        files = {}
        for p in self.live.folder.iterdir() if self.live.folder and self.live.folder.is_dir() else ():
            with contextlib.suppress(OSError):
                if p.is_file():
                    files[p.name] = p.stat().st_size
        spare = 0
        if self.live.book:
            pages, size = (self.live.book.rows(f"PRAGMA {p}")[0][0] for p in ("freelist_count", "page_size"))
            spare = pages * size
        book = sum(v for k, v in files.items() if k.startswith("live.db"))
        boxes = sum(v for k, v in files.items() if k.startswith("inbox-"))
        return {"files_bytes": sum(files.values()), "used_bytes": max(0, sum(files.values()) - spare), "reusable_bytes": spare, "predictions_bytes": book, "readings_bytes": boxes}

    def state(self) -> dict[str, Any]:
        """ok, warning or paused, and why. A pause ends only when there is clearly room again."""
        if self.live.folder is None or not self.live.folder.is_dir():
            return {"level": "ok", "why": [], "resume_when": None}
        p, use = self.policy(), self.usage()
        free, budget, why = self._free() + use["reusable_bytes"], p["budget_mb"] and p["budget_mb"] * MB, []
        gap = (RESUME, 1.1) if self.paused else (1.0, 1.0)
        full = bool(budget and use["used_bytes"] >= budget * gap[0])
        low = free < p["pause_free_mb"] * MB * gap[1]
        if full:
            why.append(f"live predictions use {use['used_bytes'] // MB} MB of the {p['budget_mb']} MB they may have")
        if low:
            why.append(f"only {free // MB} MB are free on the disk, and {p['pause_free_mb']} MB have to stay free")
        self.paused = full or low
        level = "paused" if self.paused else "ok"
        if not self.paused:
            if budget and use["used_bytes"] >= budget * p["warn_share"]:
                why.append(f"live predictions use {use['used_bytes'] // MB} MB of the {p['budget_mb']} MB they may have")
            if free < p["warn_free_mb"] * MB:
                why.append(f"{free // MB} MB are free on the disk; predictions stop at {p['pause_free_mb']} MB")
            level = "warning" if why else "ok"
        return {"level": level, "why": why, **use, "free_bytes": free, "budget_bytes": budget or None, "readings_taken": not self._no_readings(p, use, free),
                "resume_when": f"less than {int(p['budget_mb'] * RESUME)} MB are used and more than {int(p['pause_free_mb'] * 1.1)} MB are free" if self.paused and budget else f"more than {int(p['pause_free_mb'] * 1.1)} MB are free" if self.paused else None}

    @staticmethod
    def _no_readings(p: dict[str, Any], use: dict[str, int], free: int) -> bool:
        return bool(p["budget_mb"] and use["used_bytes"] >= p["budget_mb"] * MB * OVER) or free < p["pause_free_mb"] * MB / 2

    def take_readings(self) -> None:
        """Readings are refused later than predictions stop. Full says why; the sender may send them again."""
        s = self.state()
        if not s.get("readings_taken", True):
            raise Full("; ".join(s["why"]) + ". Readings are not taken until there is room")

    def growth(self) -> dict[str, Any]:
        """Bytes a day, from the segments of the last week as they are stored: predictions with comparisons, and the files of readings."""
        rows = self.live.book.rows("SELECT segment, began_at, doc FROM segments ORDER BY began_at DESC LIMIT 8") if self.live.book else []
        got = []
        for segment, began, doc in rows[1:]:  # the newest one is not finished
            n, size = self.live.book.rows("SELECT COUNT(*), COALESCE(SUM(LENGTH(doc) + LENGTH(chain) + 160), 0) FROM steps WHERE segment = ? AND status != 'lead-in'", segment)[0]
            whole = self.live.book.rows("SELECT COALESCE(SUM(LENGTH(doc) + LENGTH(chain) + 160), 0) FROM steps WHERE segment = ?", segment)[0][0]
            judged = self.live.book.rows("SELECT COALESCE(SUM(LENGTH(event) + LENGTH(receipt) + LENGTH(point) + 200), 0) FROM truths WHERE segment = ?", segment)[0][0]
            path = self.live.folder / json.loads(doc)["inbox"]
            files = sum(q.stat().st_size for s in SIDES if (q := Path(f"{path}{s}")).is_file())
            got.append((n, whole + judged + len(doc), files, size))
        minutes = sum(g[0] for g in got)
        if minutes < 1440:
            return {"bytes_per_day": None, "basis": f"not known: finished segments have {minutes} minutes, and a day is needed"}
        per = lambda i: round(sum(g[i] for g in got) / minutes * 1440)
        return {"bytes_per_day": per(1) + per(2), "predictions_bytes_per_day": per(1), "readings_bytes_per_day": per(2), "basis": f"{len(got)} finished segments with {minutes} minutes, lead-in included"}

    def report(self) -> dict[str, Any]:
        s, p = self.state(), self.policy()
        if self.live.book is None:
            return {**s, "policy": p, "segments": 0, "growth": {"bytes_per_day": None, "basis": "live predictions were never switched on"}, "full_on": None, "archives": [], "note": "Nothing is deleted by itself"}
        grow = self.growth()
        days = None
        if rate := grow["bytes_per_day"]:
            left = [s["free_bytes"] - p["pause_free_mb"] * MB, *([s["budget_bytes"] - s["used_bytes"]] if s["budget_bytes"] else [])]
            days = max(0, min(left)) / rate
        when = (self.live.base.now() + days * DAY).isoformat() if days is not None and days < 36500 else None
        named = {n for (n,) in self.live.book.rows("SELECT json_extract(doc, '$.inbox') FROM segments")} | {self.live.box.name if self.live.box else ""} | {f["name"] for f in self._left_over()}
        unused = [p.name for p in self.live.folder.glob("inbox-*.db") if p.name not in named]
        return {**s, "policy": p, "segments": self.live.book.rows("SELECT COUNT(*) FROM segments")[0][0], "unused_reading_files": {"files": len(unused), "bytes": sum(self._box_bytes(n) for n in unused), "note": "from starts that ended before a prediction. No cleanup lists them"}, "growth": grow, "full_on": when, "archives": self.archives(), "archive_folder_set": self.archives_folder is not None, "note": "Nothing is deleted by itself"}

    def set_policy(self, expected_version: int, by: str, **values: Any) -> dict[str, Any]:
        self._open()
        doc = {**{k: DEFAULT[k] for k in DEFAULT}, **values}
        if doc["keep"] not in ("everything", "recent") or (doc["keep"] == "recent") != (doc["older_than_days"] is not None):
            raise ValueError("keep is 'everything', or 'recent' together with older_than_days")
        if doc["warn_free_mb"] < doc["pause_free_mb"]:
            raise ValueError("warn_free_mb is below pause_free_mb, so there would be no warning before the pause")
        book = self.live.book
        with book.lock:
            if (now := self.policy()["version"]) != expected_version:
                raise Refused(f"the policy is version {now}, not {expected_version}; read it again")
            doc |= {"version": now + 1, "at": self.live.base.now().isoformat(), "by": by}
            book.add("policies", doc["version"], json.dumps(doc))
        return doc

    # --- what there is ----------------------------------------------------------------------------
    def _open(self) -> None:
        if self.live.book is None:
            raise Refused("live predictions were never switched on, so nothing is stored")

    def segments(self, before: str | None = None, limit: int = 50) -> dict[str, Any]:
        """Newest first, a page at a time."""
        self._open()
        rows = self.live.book.rows("SELECT segment, began_at, doc FROM segments WHERE began_at < ? ORDER BY began_at DESC, rowid DESC LIMIT ?", before or "9999", min(limit, MOST_LISTED))
        out = []
        for segment, began, text in rows:
            doc = json.loads(text)
            n, last = self.live.book.rows("SELECT COUNT(*), MAX(target) FROM steps WHERE segment = ?", segment)[0]
            out.append({"segment": segment, "began_at": began, "setup": doc.get("setup"), "model": doc.get("model"), "minutes": n, "last_target": last, "running": self._running(segment)})
        return {"segments": out, "before": out[-1]["began_at"] if len(out) == min(limit, MOST_LISTED) else None, "removed": self.live.book.rows("SELECT COUNT(*) FROM tombstones")[0][0]}

    def archives(self) -> list[dict[str, Any]]:
        folder = self.archives_folder
        return [{**d, "present": bool(folder and (folder / d["name"]).is_file())} for (t,) in self.live.book.rows("SELECT doc FROM archives ORDER BY rowid") for d in (json.loads(t),)] if self.live.book else []

    def _state_of(self, segment: str) -> dict[str, Any]:
        doc = json.loads((self.live.book.rows("SELECT doc FROM segments WHERE segment = ?", segment) or [(None,)])[0][0] or "null")
        if doc is None:
            gone = self.live.book.rows("SELECT doc FROM tombstones WHERE segment = ?", segment)
            raise KeyError(f"segment {segment} was archived in {json.loads(gone[0][0])['archive']['name']}" if gone else f"no segment {segment}")
        path = self.live.folder / doc["inbox"]
        return {**signature(self.live.book.rows, segment), "setup": doc.get("setup"), "model": doc["model"], "inbox": _box_state(path) if path.is_file() else {"name": doc["inbox"], "entries": None, "head": None}}

    def _running(self, segment: str) -> bool:
        return segment == self.live.segment and self.live.thread is not None and self.live.thread.is_alive()

    def _busy(self, segment: str, last_target: str | None) -> str | None:
        from . import live
        if self._running(segment):
            return "it is running"
        if last_target and self.live.base.now() - dt.datetime.fromisoformat(last_target) < live.REVISE + DAY / 24:
            return "readings that arrive now can still change what it is compared with"
        return None

    # --- export -----------------------------------------------------------------------------------
    def export(self, segments: Iterable[str]) -> dict[str, Any]:
        """Write whole segments, read the file again, and only then give it its name and list it."""
        self._open()
        keys, folder = list(dict.fromkeys(segments)), self.archives_folder
        if not 1 <= len(keys) <= MOST_IN_ONE:
            raise ValueError(f"name 1 to {MOST_IN_ONE} segments")
        found = [self._state_of(k) for k in keys]
        for f in found:
            if why := self._busy(f["segment"], f["last_target"]):
                raise Refused(f"segment {f['segment']} can not be exported yet: {why}")
        folder.mkdir(parents=True, exist_ok=True)
        boxes = [self.live.folder / f["inbox"]["name"] for f in found if f["inbox"]["entries"] is not None]
        inputs = sorted({name for f in found for name in (f"model-{f['model']['sha256'][:16]}.idf", f"weather-{f['model']['weather_sha256'][:16]}.epw")})
        marks = ",".join("?" * len(keys))
        need = 2 * (sum(p.stat().st_size for p in boxes) + sum((self.live.folder / n).stat().st_size for n in inputs) + self.live.book.rows(f"SELECT COALESCE(SUM(LENGTH(doc) + 400), 0) FROM steps WHERE segment IN ({marks})", *keys)[0][0])
        if (free := shutil.disk_usage(folder).free) < need + retention.SPARE_BYTES:
            raise retention.forecast.Overfull(f"the archive and its check may need {need // MB} MB, and {retention.SPARE_BYTES // MB} MB must stay free; the disk has {free // MB} MB. Set TWIN_ARCHIVE_DIR to another disk")
        archive_id, created = str(uuid.uuid4()), self.live.base.now().isoformat()
        name = f"live-{created[:10].replace('-', '')}-{archive_id[:8]}.zip"
        work = Path(tempfile.mkdtemp(prefix=".export-", dir=folder))
        try:
            copy = _new_book(work / "live.db")
            try:
                copy.execute("BEGIN")
                for key in keys:
                    copy.execute("INSERT INTO segments VALUES (?, ?, ?)", self.live.book.rows("SELECT segment, began_at, doc FROM segments WHERE segment = ?", key)[0])
                    for table, row in _rows(self.live.book.rows, key):
                        copy.execute(f"INSERT INTO {table} VALUES ({','.join('?' * len(row))})", row)
                copy.execute("COMMIT")
            finally:
                copy.close()
            out = retention._Writer(work / name)
            try:
                out.add("live.db", _blocks(work / "live.db"))
                for path in boxes:
                    copy_database(path, work / path.name)
                    out.add(f"inbox/{path.name}", _blocks(work / path.name))
                for n in inputs:
                    out.add(f"inputs/{n}", _blocks(self.live.folder / n))
                out.finish({"format": FORMAT, "archive_id": archive_id, "created_at": created, "segments": found})
            finally:
                if out.zip.fp:
                    with contextlib.suppress(OSError, ValueError):
                        out.zip.close()
            seen = verify(work / name)
            if [self._state_of(k) for k in keys] != found:
                raise Refused("a segment changed while it was exported; nothing was kept")
            try:
                _place_new(work / name, folder / name)
            except FileExistsError as exc:
                raise Refused(f"another program has made {name}; it stays as it is, try again") from exc
            doc = {"archive_id": archive_id, "name": name, "sha256": seen["sha256"], "bytes": seen["bytes"], "format": FORMAT, "created_at": created, "segments": found}
            self.live.book.add("archives", archive_id, json.dumps(doc))
            return {**doc, "present": True}
        except (OSError, sqlite3.OperationalError, StoreError) as exc:
            raise retention.forecast.Overfull(f"the archive could not be written ({retention._plain(exc)}). Nothing was deleted") from exc
        finally:
            shutil.rmtree(work, ignore_errors=True)  # made by this export under a random name

    def verify_archive(self, archive_id: str) -> dict[str, Any]:
        self._open()
        row = next((a for a in self.archives() if a["archive_id"] == archive_id), None)
        if row is None:
            raise KeyError("no such archive")
        if not row["present"]:
            raise Damaged(f"{row['name']} is not in the archive folder")
        seen = verify(self.archives_folder / row["name"])
        if seen["sha256"] != row["sha256"]:
            raise Damaged(f"{row['name']} is another archive than the one that was written")
        return seen

    # --- deleting ---------------------------------------------------------------------------------
    def plan(self) -> dict[str, Any]:
        """What the policy lets go, what stays and why. The hash covers all of it."""
        self._open()
        p, book, go, stay = self.policy(), self.live.book, [], []
        held = {s["segment"]: (a, s) for a in self.archives() if a["present"] for s in a["segments"]}
        checked: dict[str, str] = {}
        now = self.live.base.now()
        for segment, began, text in book.rows("SELECT segment, began_at, doc FROM segments ORDER BY began_at"):
            last = book.rows("SELECT MAX(target) FROM steps WHERE segment = ?", segment)[0][0]
            why = self._busy(segment, last)
            if not why and p["keep"] == "everything":
                why = "the policy keeps everything"
            if not why and now - dt.datetime.fromisoformat(last or began) < p["older_than_days"] * DAY:
                why = f"it is newer than {p['older_than_days']} days"
            if not why and segment not in held:
                why = "no archive that is present holds it"
            if not why:
                archive, then = held[segment]
                if archive["archive_id"] not in checked:
                    try:
                        self.verify_archive(archive["archive_id"])
                        checked[archive["archive_id"]] = ""
                    except (Damaged, OSError) as exc:
                        checked[archive["archive_id"]] = f"its archive can not be trusted: {retention._plain(exc)}"
                why = checked[archive["archive_id"]] or ("" if self._state_of(segment) == then else "it is not in the archive exactly as it is now")
            if why:
                stay.append({"segment": segment, "began_at": began, "why": why})
            else:
                size = book.rows("SELECT COALESCE(SUM(LENGTH(doc) + LENGTH(chain) + 160), 0) FROM steps WHERE segment = ?", segment)[0][0]
                go.append({"segment": segment, "began_at": began, "last_target": last, "bytes": size + self._box_bytes(json.loads(text)["inbox"]), "inbox": json.loads(text)["inbox"], "archive": {k: held[segment][0][k] for k in ("archive_id", "name", "sha256")}})
        left = self._left_over()
        doc = {"policy_version": p["version"], "segments": go, "left_over_files": left, "bytes": sum(g["bytes"] for g in go) + sum(f["bytes"] for f in left)}
        found = _sha(json.dumps(doc, sort_keys=True))
        return {**doc, "stays": len(stay), "stays_because": _count(s["why"] for s in stay), "stays_first": stay[:MOST_LISTED], "plan_hash": found, "confirm": f"delete {len(go)} segments and {len(left)} left over files",
                "note": "This can not be undone here. The archives hold the segments; copy them to another disk first"}

    def _box_bytes(self, name: str) -> int:
        return sum(q.stat().st_size for s in SIDES if (q := Path(f"{self.live.folder / name}{s}")).is_file())

    def _left_over(self) -> list[dict[str, Any]]:
        """Files of readings whose segment was already removed after an archive held it: the server stopped between the two. No other file is ever listed."""
        gone = {json.loads(t)["inbox"] for (t,) in self.live.book.rows("SELECT doc FROM tombstones")}
        used = {n for (n,) in self.live.book.rows("SELECT json_extract(doc, '$.inbox') FROM segments")} | {self.live.box.name if self.live.box else ""}
        return [{"name": n, "bytes": self._box_bytes(n)} for n in sorted(gone - used) if (self.live.folder / n).is_file()]

    def apply(self, plan_hash: str, confirm: str, by: str) -> dict[str, Any]:
        """Delete what the plan with this hash lists, one segment in one transaction with its tombstone."""
        plan = self.plan()
        if plan["plan_hash"] != plan_hash:
            raise Refused("something changed since this plan; nothing was deleted. Make a new plan")
        if confirm != plan["confirm"]:
            raise Refused(f"type exactly: {plan['confirm']}")
        if not plan["segments"] and not plan["left_over_files"]:
            raise Refused("the plan lists nothing to delete")
        book, done, kept, boxes = self.live.book, [], [], [f["name"] for f in plan["left_over_files"]]
        for row in plan["segments"]:
            stone = {"segment": row["segment"], "removed_at": self.live.base.now().isoformat(), "by": by, "plan_hash": plan_hash, "archive": row["archive"], "inbox": row["inbox"], "began_at": row["began_at"], "last_target": row["last_target"]}
            with book.lock:
                book.db.execute("BEGIN IMMEDIATE")
                try:
                    stone["setup"] = json.loads(book.db.execute("SELECT doc FROM segments WHERE segment = ?", (row["segment"],)).fetchone()[0]).get("setup")
                    book.db.execute("INSERT INTO tombstones VALUES (?, ?)", (row["segment"], json.dumps(stone)))  # the triggers let only such rows go
                    for table in ("truths", "steps", "segments"):
                        book.db.execute(f"DELETE FROM {table} WHERE segment = ?", (row["segment"],))
                    book.db.execute("COMMIT")
                except BaseException:
                    book.db.execute("ROLLBACK")
                    raise
            done.append(row["segment"])
            boxes.append(row["inbox"])
        used = {n for (n,) in book.rows("SELECT json_extract(doc, '$.inbox') FROM segments")} | {self.live.box.name if self.live.box else ""}
        for name in boxes:
            if name in used:
                kept.append(name)  # the newest readings begin the next segment
                continue
            for side in (*SIDES[1:], ""):
                try:
                    Path(f"{self.live.folder / name}{side}").unlink(missing_ok=True)
                except OSError:
                    kept.append(name + side)  # somebody reads it now; the next plan lists it
        with contextlib.suppress(sqlite3.Error):
            book.rows("PRAGMA wal_checkpoint(TRUNCATE)")
        return {"removed": done, "files_kept": kept, "state": self.state()}


def _count(words: Iterable[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for w in words:
        out[w] = out.get(w, 0) + 1
    return out


def _blocks(path: Path) -> Iterator[bytes]:
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            yield block


def _new_book(path: Path) -> sqlite3.Connection:
    from . import live
    db = sqlite3.connect(path, isolation_level=None)
    live.create(db)
    return db


@contextlib.contextmanager
def _unpacked(path: Path, folder: Path | None = None) -> Iterator[tuple[dict[str, Any], str, Path]]:
    """Manifest, hash of the file, and a folder with every entry, each checked while it was written."""
    path = Path(path)
    inner, end, whole = retention._outer(path)
    if inner != end:
        raise Damaged(f"{path.name} was changed or is not complete")
    import zipfile
    work = Path(tempfile.mkdtemp(prefix=".check-", dir=folder or path.parent))
    try:
        with zipfile.ZipFile(path) as z:
            manifest = json.loads(z.read("manifest.json"))
            if manifest.get("format") != FORMAT:
                raise Damaged(f"the format is {manifest.get('format')!r}; this reads {FORMAT}")
            if sorted(z.namelist()) != sorted([*manifest["entries"], "manifest.json"]):
                raise Damaged("the archive holds other entries than its manifest names")
            for name, want in manifest["entries"].items():
                parts = name.split("/")
                if len(parts) > 2 or any(p in ("", ".", "..") or "\\" in p or ":" in p for p in parts):
                    raise Damaged("the archive names a file outside itself")
                target = work / parts[-1]
                seen, size = hashlib.sha256(), 0
                with z.open(name) as f, target.open("xb") as out:
                    while block := f.read(1 << 20):
                        size += len(block)
                        if size > want["bytes"]:
                            raise Damaged(f"{name} is longer than its manifest says")
                        seen.update(block)
                        out.write(block)
                if (seen.hexdigest(), size) != (want["sha256"], want["bytes"]):
                    raise Damaged(f"{name} is not what its manifest says")
        yield manifest, whole, work
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _check(manifest: dict[str, Any], work: Path) -> None:
    """Every segment has the rows, the chain and the readings that its line in the manifest promises."""
    db, ask = _reader(work / "live.db")
    try:
        if sorted(s for (s,) in ask("SELECT segment FROM segments")) != sorted(s["segment"] for s in manifest["segments"]):
            raise Damaged("the archive holds other segments than its manifest names")
        for want in manifest["segments"]:
            got = signature(ask, want["segment"])
            if any(got[k] != want[k] for k in got):
                raise Damaged(f"segment {want['segment']} is not what the manifest says")
            before = None
            for k, chain, doc in ask("SELECT k, chain, doc FROM steps WHERE segment = ? ORDER BY k", want["segment"]):
                if before is not None and (k != before[0] + 1 or retention._step_hash(before[1], json.loads(zlib.decompress(doc))) != chain):
                    raise Damaged(f"minute {k} of segment {want['segment']} does not follow from the one before it")
                before = k, chain
            for name, sha in ((f"model-{want['model']['sha256'][:16]}.idf", want["model"]["sha256"]), (f"weather-{want['model']['weather_sha256'][:16]}.epw", want["model"]["weather_sha256"])):
                if not (work / name).is_file() or _file_sha(work / name) != sha:
                    raise Damaged(f"{name} is not the file that segment {want['segment']} used")
            if want["inbox"]["entries"] is not None:
                box = work / want["inbox"]["name"]
                with contextlib.closing(sqlite3.connect(box.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as b:
                    before_hash = ""
                    n = 0
                    for n, (seq, kind, key, doc, stored) in enumerate(b.execute("SELECT seq, kind, key, doc, hash FROM log ORDER BY seq"), 1):
                        if seq != n or inbox._hash(before_hash, seq, kind, key, doc) != stored:
                            raise Damaged(f"entry {n} of {box.name} does not follow from the one before it")
                        before_hash = stored
                    if (n, before_hash) != (want["inbox"]["entries"], want["inbox"]["head"]):
                        raise Damaged(f"{box.name} ends somewhere else than the manifest says")
    finally:
        db.close()


def verify(path: Path) -> dict[str, Any]:
    """Read a whole archive: outer hash, every entry, every row, both kinds of chain. Raises Damaged."""
    path = Path(path)
    try:
        with _unpacked(path) as (manifest, whole, work):
            _check(manifest, work)
            return {"ok": True, "archive": path.name, "sha256": whole, "bytes": path.stat().st_size, "format": FORMAT, "created_at": manifest["created_at"], "segments": manifest["segments"]}
    except Damaged:
        raise
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, zlib.error) as exc:
        raise Damaged(f"{path.name} can not be read: {type(exc).__name__}") from exc
    except Exception as exc:  # zipfile has errors of its own
        raise Damaged(f"{path.name} is no archive: {type(exc).__name__}") from exc


def read_back(path: Path, target: Path) -> dict[str, Any]:
    """The archive as a live folder, switched off. Never into a folder that exists."""
    target = Path(target).resolve()
    if os.path.lexists(target):
        raise Refused(f"{target} already exists; an archive is only read into a new folder")
    target.parent.mkdir(parents=True, exist_ok=True)
    seen = verify(path)
    with _unpacked(Path(path), target.parent) as (manifest, whole, work):
        if whole != seen["sha256"]:
            raise Damaged("it changed while it was read")
        with contextlib.closing(sqlite3.connect(work / "live.db")) as db:
            last = json.loads(db.execute("SELECT doc FROM segments ORDER BY began_at DESC, rowid DESC LIMIT 1").fetchone()[0])
            at = db.execute("SELECT MAX(target) FROM steps").fetchone()[0]
        settings = {"on": False, "by": f"read from {Path(path).name}", "at": at, "header": last["header"], "options": last["options"], "model": last["model"]}
        (work / "live.json").write_text(json.dumps(settings, indent=1), encoding="utf-8")
        for p in work.iterdir():
            sync_file(p)
        try:
            _place_new_folder(work, target)
        except FileExistsError as exc:
            raise Refused(f"{target} was made by somebody else meanwhile; it stays as it is") from exc
    return {"folder": str(target), "segments": len(manifest["segments"]), "last_target": at}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check an archive of live predictions, or read it into a new folder")
    ways = parser.add_subparsers(dest="way", required=True)
    ways.add_parser("verify").add_argument("archive", type=Path)
    back = ways.add_parser("read")
    back.add_argument("archive", type=Path)
    back.add_argument("--into", type=Path, required=True)
    a = parser.parse_args(argv)
    try:
        print(json.dumps(verify(a.archive) if a.way == "verify" else read_back(a.archive, a.into), indent=1))
        return 0
    except (Damaged, Refused, OSError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
