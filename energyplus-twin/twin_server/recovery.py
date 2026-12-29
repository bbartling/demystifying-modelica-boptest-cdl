"""Keep the model store and the run database consistent through backup, restore and loss.

A server holds a shared lock on the model store and an exclusive one on its run database; replacing files needs both alone.
A restore prepares and checks complete new files, copies the present ones aside, and writes a record with the size and
SHA-256 of every file, old and new. Only then does it replace anything. While that record exists nothing opens the databases.
'--resume' completes the restore and '--abort' puts the old files back; both check all files against the record before they
change one, and the record goes only when the result matches it.
"""
from __future__ import annotations

import contextlib
import glob
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

from .model_store import ModelStore, StoreError, _place_new, _place_new_folder, copy_database, file_id, sync_dir, sync_file
from .store import RunLinks, check_run_db

SIDE_FILES = ("-journal", "-wal", "-shm")
STAMP = r"\d{8}T\d{12}Z"
PAIR = {"models": "models.db", "runs": "twin.db"}
if os.name == "nt":
    import msvcrt
else:
    import fcntl


# --- lock ------------------------------------------------------------------------------------------
class StoreLock:
    """Shared for servers and ordinary commands, exclusive for recovery. The system releases it when a process ends."""
    SLOTS = 64  # Windows has no shared lock: a user takes one byte, recovery takes all of them

    def __init__(self, database: Path, exclusive: bool = False, busy: str | None = None):
        database.parent.mkdir(parents=True, exist_ok=True)
        path = Path(f"{database}.lock")
        try:
            self.file = os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT, 0o644), "r+b")
            give_to_owner(path, database.parent)
        except PermissionError:  # made by another user; reading is enough to lock it
            self.file = open(path, "rb")
        try:
            self._take(exclusive)
        except OSError as exc:
            self.file.close()
            raise StoreError(busy or ("the model store is in use; stop the server and other commands first" if exclusive
                                      else "the model store is being restored; try again when that has finished")) from exc

    def _take(self, exclusive: bool) -> None:
        if os.name != "nt":
            fcntl.flock(self.file, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            return
        for slot in range(1 if exclusive else self.SLOTS):
            self.file.seek(slot)
            try:
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, self.SLOTS if exclusive else 1)
                return
            except OSError:
                if exclusive or slot == self.SLOTS - 1:
                    raise

    def release(self) -> None:
        self.file.close()

    def __enter__(self) -> "StoreLock":
        return self

    def __exit__(self, *_exc) -> None:
        self.release()


@contextlib.contextmanager
def alone(store: Path, run_db: Path | None) -> Iterator[None]:
    """For recovery: no server and no other command uses either database."""
    with StoreLock(store, exclusive=True):
        with StoreLock(run_db, exclusive=True, busy=f"the run database {run_db} is in use; stop the server first") if run_db else contextlib.nullcontext():
            yield


def give_to_owner(path: Path, like: Path) -> None:
    """A file made by root in someone else's data folder must stay usable for the server's own user."""
    if os.name != "nt" and os.geteuid() == 0:
        owner = like.stat()
        os.chown(path, owner.st_uid, owner.st_gid)


# --- agreement between the two databases -----------------------------------------------------------
def conflicts(links: RunLinks, store_id: str, available: set[str]) -> list[str]:
    """Why this model store can not serve these runs. Every stored run is checked."""
    out = []
    if links.store_id and links.store_id != store_id:
        out.append(f"the run database belongs to model store {links.store_id}, not {store_id}")
    out += [f"run {run_id} used {'the inputs in manifest' if sha == links.manifests.get(run_id) else 'model'} {str(sha)[:12]}, which this store does not have"
            for run_id, sha in links.missing(available)]
    return out


def require_agreement(links: RunLinks, store_id: str, available: set[str], path: Path) -> None:
    found = conflicts(links, store_id, available)
    if found:
        more = f" (and {len(found) - 5} more)" if len(found) > 5 else ""
        raise StoreError(f"{path} does not fit the run database: {'; '.join(found[:5])}{more}. Nothing was changed. Restore the matching store or a "
                         "paired backup with 'model-restore', or accept the loss with 'model-restore <backup> --replace --accept-loss'")


# --- readings of live sources ----------------------------------------------------------------------
def inbox_files() -> list[Path]:
    """The files of inbox.Inbox that belong to this server: TWIN_INBOX, separated like the folders in PATH."""
    out = [Path(p.strip()).resolve() for p in os.environ.get("TWIN_INBOX", "").split(os.pathsep) if p.strip()]
    if len({p.name.lower() for p in out}) != len(out):
        raise StoreError("two files in TWIN_INBOX have the same name; a backup needs a name for each")
    return out


def _inbox_state(path: Path, head: tuple[int, str] | None = None) -> dict[str, Any]:
    from . import inbox
    try:
        with inbox.Inbox(path, readonly=True) as box:
            return box.verify(head)
    except (RuntimeError, ValueError, TypeError, AttributeError, sqlite3.Error) as exc:
        raise StoreError(f"the inbox {path}: {exc}") from exc


def _backup_inboxes(folder: Path) -> list[dict[str, Any]]:
    out = []
    for path in inbox_files():
        if not path.is_file():
            raise StoreError(f"TWIN_INBOX names {path}, which does not exist")
        (folder / "inbox").mkdir(exist_ok=True)
        copy = folder / "inbox" / path.name
        copy_database(path, copy)
        out.append({"name": path.name, **_inbox_state(copy), "sha256": _file_sha(copy)})
        sync_file(copy)
    if out:
        sync_dir(folder / "inbox")
    return out


def _plan_inboxes(source: Path, manifest: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Where each inbox of a backup goes. An inbox is only added to, so one that is here is never replaced: it stays when it holds
    everything of the backup, and otherwise the restore is refused."""
    out, here = [], {p.name: p for p in inbox_files()}
    for row in (manifest or {}).get("inboxes", []):
        target = here.get(row["name"])
        if target is None:
            raise StoreError(f"the backup holds the inbox {row['name']}; set TWIN_INBOX to the path where it belongs")
        copy = source / "inbox" / row["name"]
        if _inbox_state(copy) != {"entries": row["entries"], "head": row["head"]}:
            raise StoreError(f"{source} is damaged: the inbox {row['name']} is not the one in the manifest")
        if target.exists():
            try:
                _inbox_state(target, (row["entries"], row["head"]))
            except StoreError as exc:
                raise StoreError(f"{exc}. It does not go on from the one in the backup; move it to another folder first, then restore again") from exc
        elif left := [p for p in (Path(f"{target}{s}") for s in SIDE_FILES) if p.exists()]:
            raise StoreError(f"{left[0]} is left over from a lost inbox; move it to another folder first")
        out.append({"name": row["name"], "from": str(copy), "to": str(target), "action": "kept, it holds everything of the backup" if target.exists() else "restored"})
    return out


@contextlib.contextmanager
def _with_inboxes(plan: list[dict[str, Any]], store: Path) -> Iterator[None]:
    """Missing inboxes go in place first; they disappear again when the restore of the databases was not decided.

    From before that until the end nobody else can open such an inbox for writing: a program that collects readings holds the same lock as long
    as it runs. A program of an older version does not, so an inbox that is not exactly the copy any more is never deleted.
    """
    made: list[tuple[Path, str, tuple[int, int] | None]] = []
    locks: list[StoreLock] = []
    try:
        for row in plan:
            if row["action"] == "restored":
                target = Path(row["to"])
                locks.append(StoreLock(target, exclusive=True, busy=f"a program that collects readings has the inbox {target} open; stop it first"))
                if left := [p for p in (Path(f"{target}{s}") for s in ("", *SIDE_FILES)) if os.path.lexists(p)]:
                    raise StoreError(f"{left[0]} was made while the restore began; try again")
                draft = Path(f"{target}.incoming-{_stamp()}")
                try:
                    shutil.copyfile(row["from"], draft)
                    give_to_owner(draft, target.parent)
                    sync_file(draft)
                    copied = _file_sha(draft)
                    made.append((target, copied, file_id(draft)))  # before it has its name: an error can also come right after that
                    try:
                        _place_new(draft, target)
                    except FileExistsError as exc:
                        made.pop()
                        raise StoreError(f"{target} was made while the restore began; try again") from exc
                finally:
                    draft.unlink(missing_ok=True)
        yield
    except BaseException as exc:
        kept = []
        if not _intent(store).exists():
            for path, copied, which in made:
                if not os.path.lexists(path):
                    continue
                now = file_id(path)
                if which is None or now is None:  # two unknown numbers say nothing, also not that they are equal
                    kept.append(f"{path} was kept, because on this disk it can not be told whether it is still the same file")
                elif now != which or not _take_back(path, copied):
                    kept.append(f"{path} changed meanwhile, for example by new readings, so it was kept with all of them")
        if kept and isinstance(exc, Exception):
            raise StoreError(f"{exc}. The databases were not restored. The inbox {'; the inbox '.join(kept)}. Restore again: an inbox that holds everything of the backup stays") from exc
        raise
    finally:
        for lock in locks:
            lock.release()


def _take_back(path: Path, copied: str) -> bool:
    """Delete an inbox that was just put in place, unless it is not that file any more or somebody has it open."""
    try:
        if any(Path(f"{path}{s}").exists() for s in SIDE_FILES) or _file_sha(path) != copied:
            return False
        path.unlink()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


# --- backup ----------------------------------------------------------------------------------------
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _file_sha(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(handle.read()).hexdigest()


def backup_pair(store: ModelStore, run_db: Path, out: Path) -> dict[str, Any]:
    """A folder with both databases that is checked to belong together. The server may be running."""
    if out.exists():
        raise FileExistsError(f"{out} already exists")
    if not run_db.is_file():
        raise StoreError(f"there is no run database at {run_db}")
    taken = _now()  # when the copy began; the publication time of the model is in "active"
    temp = Path(tempfile.mkdtemp(prefix=".twin-backup.", dir=out.parent))
    try:
        # Runs first: every run in the copy already had its model in the store, and a stored run keeps its model.
        copy_database(run_db, temp / PAIR["runs"])
        links = check_run_db(temp / PAIR["runs"])
        info = store.backup(temp / PAIR["models"])
        if links.store_id is None:  # written by an older version and not yet used by this one
            _adjust_runs(temp / PAIR["runs"], info["store_id"])
        require_agreement(links, info["store_id"], ModelStore(temp / PAIR["models"], backup=True).available(), temp)
        inboxes = _backup_inboxes(temp)
        manifest = {"format": 1, "created_at": taken.isoformat(), "store_id": info["store_id"], "active": info["active"],
                    "runs": len(links.models) + len(links.unrecorded), "sha256": {name: _file_sha(temp / name) for name in PAIR.values()},
                    **({"inboxes": inboxes} if inboxes else {})}
        (temp / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        for name in (*PAIR.values(), "manifest.json"):
            sync_file(temp / name)
        sync_dir(temp)
        _place_new_folder(temp, out)
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    return {**manifest, "path": str(out)}


def _read_pair(folder: Path) -> dict[str, Any]:
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        wrong = [name for name in PAIR.values() if _file_sha(folder / name) != manifest["sha256"][name]]
        for row in manifest.get("inboxes", []):  # a backup of an older version has none
            if Path(row["name"]).name != row["name"]:
                raise ValueError("an inbox is not a plain file name")
            if _file_sha(folder / "inbox" / row["name"]) != row["sha256"]:
                wrong.append(row["name"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise StoreError(f"{folder} is not a complete paired backup ({type(exc).__name__}: {exc})") from exc
    if wrong:
        raise StoreError(f"{folder} is damaged: {', '.join(wrong)} does not match the manifest")
    return manifest


# --- replace files safely --------------------------------------------------------------------------
def _intent(store: Path) -> Path:
    return Path(f"{store}.restoring")


def require_finished(store: Path, run_db: Path | None = None) -> None:
    """Refuse while a restore is unfinished, also one of another model store that is about to replace this run database."""
    if run_db is not None and _intent(run_db).is_file():
        other = Path(_intent(run_db).read_text(encoding="utf-8").strip() or ".")
        try:
            theirs = json.loads(_intent(other).read_text(encoding="utf-8")).get("run_db") == str(run_db)
        except FileNotFoundError:
            theirs = False  # without that record the mark is a left over
        except (OSError, ValueError, AttributeError):
            theirs = True
        if other != store and theirs:
            raise StoreError(f"the run database {run_db} belongs to an interrupted restore of {other}. Complete or abort that one first")
    if _intent(store).exists():
        raise StoreError(f"a restore of {store} was interrupted. Complete it with 'python -m twin_server.cli model-restore --resume', or put the "
                         "old files back with 'model-restore --abort'")


def _stamp() -> str:
    return f"{_now():%Y%m%dT%H%M%S%fZ}"


def _fingerprint(path: Path) -> dict[str, Any] | None:
    return {"size": path.stat().st_size, "sha256": _file_sha(path)} if path.is_file() else None


def _same(path: Path, expected: dict[str, Any]) -> bool:
    return path.is_file() and path.stat().st_size == expected["size"] and _file_sha(path) == expected["sha256"]


def _decided(store: Path, stamp: str) -> bool:
    """Whether the record on disk is the one of this attempt."""
    try:
        return json.loads(_intent(store).read_text(encoding="utf-8"))["id"] == stamp
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _write_intent(store: Path, doc: dict[str, Any]) -> None:
    if doc["run_db"]:  # first a mark beside the run database, for a server with another model store
        _write_whole(_intent(Path(doc["run_db"])), f"{store}\n")
    _write_whole(_intent(store), json.dumps(doc, indent=1) + "\n")


def _write_whole(path: Path, text: str) -> None:
    draft = Path(f"{path}.draft")
    draft.write_text(text, encoding="utf-8")
    draft.chmod(0o644)
    give_to_owner(draft, path.parent)
    sync_file(draft)
    os.replace(draft, path)
    sync_dir(path.parent)


def _keep_aside(target: Path, stamp: str, made: list[Path]) -> list[dict[str, Any]]:
    """Copy the present file, with the parts of an unfinished SQLite transaction, under a name that SQLite can open."""
    kept = []
    for part in ("", "-journal", "-wal"):
        source, copy = Path(f"{target}{part}"), Path(f"{target}.replaced-{stamp}{part}")
        before = _fingerprint(source)
        if before is None:
            continue
        made.append(copy)
        shutil.copy2(source, copy)
        give_to_owner(copy, source)
        sync_file(copy)
        if not _same(copy, before):
            raise StoreError(f"the safety copy {copy} does not match {source}")
        kept.append({"part": part, "copy": str(copy), **before})
    return kept


def _install(store: Path, run_db: Path | None, files: dict[str, tuple[Path, Path]], stamp: str, set_aside: list[str]) -> list[str]:
    """Record the restore durably, then carry it out. files: role -> (prepared file, target)."""
    made: list[Path] = []
    try:
        entries = []
        for role, (incoming, target) in files.items():
            if target.exists():
                shutil.copymode(target, incoming)
            give_to_owner(incoming, target if target.exists() else target.parent)
            sync_file(incoming)
            entries.append({"role": role, "target": str(target), "incoming": str(incoming), **_fingerprint(incoming), "kept": _keep_aside(target, stamp, made)})
        for folder in {target.parent for _, target in files.values()}:
            sync_dir(folder)
        doc = {"format": 2, "id": stamp, "purpose": "restore", "run_db": str(run_db) if run_db else None, "files": entries, "set_aside": set_aside}
        bad = [m["state"] for m in _moves(doc) if m["state"] not in ("done", "pending")]
        if bad:
            raise StoreError(f"the restore can not be carried out: {'; '.join(bad)}. Nothing was changed")
        _write_intent(store, doc)  # from here on it is decided
    except BaseException:
        if not _decided(store, stamp):  # Ctrl-C can arrive right after the decision; then the copies belong to the record
            for path in (*made, Path(f"{_intent(store)}.draft")):
                path.unlink(missing_ok=True)
        raise
    _carry_out(store, _read_intent(store))
    return [kept["copy"] for entry in entries for kept in entry["kept"] if not kept["part"]]


def _read_intent(store: Path) -> dict[str, Any]:
    path = _intent(store)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc["format"] != 2 or doc["purpose"] not in ("restore", "undo"):
            raise ValueError("unknown format")
        _ = doc["run_db"], doc["id"], doc["set_aside"]
        for entry in doc["files"]:
            if entry["role"] not in PAIR or not Path(entry["target"]).is_absolute() or not Path(entry["incoming"]).is_absolute():
                raise ValueError("a file entry is not valid")
            _ = entry["size"], entry["sha256"], [(k["part"], k["copy"], k["size"], k["sha256"]) for k in entry["kept"]]
        if [e["target"] for e in doc["files"] if e["role"] == "models"] != [str(store)]:
            raise ValueError("it describes another model store")
        return doc
    except FileNotFoundError:
        raise StoreError("no interrupted restore was found") from None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise StoreError(f"the record of the interrupted restore, {path}, can not be used ({exc}). Nothing was changed; see 'When a restore can not be "
                         "completed' in the README") from exc


def _moves(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Every file operation, with its state now: done, pending, or why it can not be done. Reads only."""
    undo, out = doc["purpose"] == "undo", []
    for entry in doc["files"]:
        kept = {k["part"]: k for k in entry["kept"]}
        for part in ("", *SIDE_FILES):
            place = Path(f"{entry['target']}{part}")
            if undo:
                expected = kept.get(part)
                source = Path(expected["copy"]) if expected else None
            else:
                expected = None if part else entry
                source = None if part else Path(entry["incoming"])
            if expected is None and not os.path.lexists(place):
                continue
            if expected is not None and _same(place, expected):
                state = "done"
            elif expected is not None and not _same(source, expected):
                state = f"{source.name} is {'damaged' if source.exists() else 'missing'}"
            else:
                state = _may_go(place, part, entry, kept.get(part), undo)
            out.append({"source": source, "place": place, "state": state})
    return out


def _may_go(place: Path, part: str, entry: dict[str, Any], kept: dict[str, Any] | None, undo: bool) -> str:
    """A file is only replaced or removed when nothing is lost: it is safe in its copy, or this restore put it there."""
    if not os.path.lexists(place):
        return "pending"
    if not place.is_file() or place.is_symlink():
        return f"{place.name} is not an ordinary file"
    if part == "-shm" or (part and not place.stat().st_size):  # an index, or the empty log that reading leaves behind
        return "pending"
    if kept is not None and _same(place, kept):
        return "pending" if _same(Path(kept["copy"]), kept) else f"{Path(kept['copy']).name}, the safety copy of {place.name}, is damaged or missing"
    if undo and not part and _same(place, entry):
        return "pending"
    return f"{place.name} is neither the old nor the new file; something changed it after the restore began"


def _carry_out(store: Path, doc: dict[str, Any]) -> None:
    """Bring every file to its recorded state. All files are checked first; the record stays until the result is right."""
    other = "" if doc["purpose"] == "undo" else " Put the old files back with 'model-restore --abort', or repair the files and use '--resume'."
    moves = _moves(doc)
    bad = [m["state"] for m in moves if m["state"] not in ("done", "pending")]
    if bad:
        raise StoreError(f"the {'restore' if doc['purpose'] == 'restore' else 'way back'} can not be completed: {'; '.join(bad)}. Nothing was changed.{other}")
    try:
        # Side files go first: they belong to the old file and must never be applied to a new one.
        for move in sorted(moves, key=lambda m: m["source"] is not None):
            if move["state"] == "done":
                continue
            if move["source"] is None:
                move["place"].unlink(missing_ok=True)
            else:
                os.replace(move["source"], move["place"])
            sync_dir(move["place"].parent)
        wrong = [m["place"].name for m in _moves(doc) if m["state"] != "done"]
        if wrong:
            raise StoreError(f"{', '.join(wrong)} changed while it was being replaced")
        if doc["purpose"] == "restore":
            _check_result(store, doc)
        # Only now is the record no longer needed. Copies that are still in their first place are left overs.
        for entry in doc["files"]:
            for path in ([Path(entry["incoming"])] if doc["purpose"] == "restore" else [Path(entry["incoming"]), *(Path(k["copy"]) for k in entry["kept"])]):
                path.unlink(missing_ok=True)
        _intent(store).unlink()
        sync_dir(store.parent)
        if doc["run_db"]:
            _intent(Path(doc["run_db"])).unlink(missing_ok=True)
    except OSError as exc:
        raise StoreError(f"it stopped before it was complete ({exc}); the record is kept, so it can be repeated.{other}") from exc


def _check_result(store: Path, doc: dict[str, Any]) -> None:
    """The two databases as they are now must work together, whether both were replaced or only the models."""
    models = ModelStore(store)
    info = models.verify(mode="ro")
    run_db = Path(doc["run_db"]) if doc["run_db"] else None
    if run_db is not None and run_db.exists():
        require_agreement(check_run_db(run_db), info["store_id"], models.available(mode="ro"), store)


def _require_same_place(doc: dict[str, Any], run_db: Path | None) -> None:
    if doc["run_db"] != (str(run_db) if run_db else None):
        raise StoreError(f"the interrupted restore belongs to the run database {doc['run_db']}, but TWIN_DB is {run_db or 'not set'}. Nothing was changed")


def _preview(doc: dict[str, Any], purpose: str) -> dict[str, Any]:
    states = [{"file": str(m["place"]), "action": "remove" if m["source"] is None else "replace", "state": m["state"]} for m in _moves({**doc, "purpose": purpose})]
    return {"ok": all(s["state"] in ("done", "pending") for s in states), "dry_run": True, "purpose": purpose, "files": states}


def resume(store: Path, run_db: Path | None, dry_run: bool = False) -> dict[str, Any]:
    """Complete an interrupted restore, or an interrupted --abort."""
    store, run_db = store.resolve(), run_db.resolve() if run_db else None
    with contextlib.nullcontext() if dry_run else alone(store, run_db):
        doc = _read_intent(store)
        _require_same_place(doc, run_db)
        if dry_run:
            return _preview(doc, doc["purpose"])
        _carry_out(store, doc)
        return {"ok": True, "completed": doc["purpose"]}


def abort(store: Path, run_db: Path | None, dry_run: bool = False) -> dict[str, Any]:
    """Put back exactly the files that were there before the interrupted restore, also when they were damaged."""
    store, run_db = store.resolve(), run_db.resolve() if run_db else None
    with contextlib.nullcontext() if dry_run else alone(store, run_db):
        doc = _read_intent(store)
        _require_same_place(doc, run_db)
        if dry_run and not doc["set_aside"]:
            return _preview(doc, "undo")
        if doc["set_aside"]:
            raise StoreError(f"the files from before were set aside in {', '.join(doc['set_aside'])}, so there is nothing to go back to here. Use '--resume', "
                             "or restore a backup with '--set-aside' again")
        undo = {**doc, "purpose": "undo"}
        bad = [m["state"] for m in _moves(undo) if m["state"] not in ("done", "pending")]
        if bad:
            raise StoreError(f"the old files can not be put back: {'; '.join(bad)}. Nothing was changed; see 'When a restore can not be completed' in the README")
        _write_intent(store, undo)  # from here on --resume continues the way back as well
        _carry_out(store, undo)
        return {"ok": True, "completed": "undo"}


# --- restore ---------------------------------------------------------------------------------------
@contextlib.contextmanager
def _incoming(targets: dict[str, Path], stamp: str) -> Iterator[dict[str, Path]]:
    """Names beside the targets for prepared files; removed again unless the restore was decided."""
    names = {key: Path(f"{target}.incoming-{stamp}") for key, target in targets.items()}
    try:
        yield names
    finally:
        if not _decided(targets["models"], stamp):
            for path in names.values():
                for part in ("", *SIDE_FILES):
                    Path(f"{path}{part}").unlink(missing_ok=True)


def _adjust_runs(path: Path, store_id: str, lost: Iterable[str] = (), found: Iterable[str] = ()) -> None:
    """In a prepared copy only: tie the runs to the store, mark runs whose model is accepted as lost, and unmark those that have it again."""
    try:
        with contextlib.closing(sqlite3.connect(path, isolation_level=None)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
            db.execute("INSERT OR REPLACE INTO meta VALUES ('model_store_id', ?)", (store_id,))
            for run_id, missing in [*((r, True) for r in lost), *((r, False) for r in found)]:
                doc = json.loads(db.execute("SELECT doc FROM runs WHERE run_id = ?", (run_id,)).fetchone()[0])
                doc.pop("model_missing", None)
                db.execute("UPDATE runs SET doc = ? WHERE run_id = ?", (json.dumps({**doc, **({"model_missing": True} if missing else {})}), run_id))
            db.execute("COMMIT")
    except sqlite3.Error as exc:
        raise StoreError(f"cannot prepare the run database: {exc}") from exc


def _replace(source: ModelStore, runs_source: Path | None, store: Path, run_db: Path | None, links: RunLinks | None,
             keep: Iterable[Path] = (), set_aside: list[str] | None = None) -> list[str]:
    """Build both files completely, check them against each other, then install them."""
    stamp = _stamp()
    targets = {"models": store, **({"runs": run_db} if run_db is not None and runs_source is not None else {})}
    for target in targets.values():  # prepared files of an attempt that was killed before it was decided
        for path in target.parent.iterdir():
            if re.fullmatch(rf"{re.escape(target.name)}\.incoming-{STAMP}(-journal|-wal|-shm)?", path.name) and path not in keep:
                path.unlink()
    with _incoming(targets, stamp) as new:
        source.copy_to(new["models"])
        prepared = ModelStore(new["models"], backup=True)
        store_id, available = prepared.store_id(), prepared.available()
        lost = [run_id for run_id, _ in links.missing(available)] if links else []
        # With a run database setting but no file there are no runs here, so pins of runs elsewhere go. Without the setting they stay.
        prepared.begin_new_generation(links.with_model(available) if links is not None else {} if run_db is not None else None,
                                      links.with_manifest(available) if links is not None else None)
        ModelStore(new["models"]).verify()
        if "runs" in targets:
            copy_database(runs_source, new["runs"])
            _adjust_runs(new["runs"], store_id, lost, links.accepted & set(links.with_model(available)))
            copied = check_run_db(new["runs"])
            if copied.run_ids() != links.run_ids():
                raise StoreError("the run database changed while it was being copied")
            require_agreement(copied, store_id, available, new["runs"])
        return _install(store, run_db, {key: (new[key], targets[key]) for key in targets}, stamp, set_aside or [])


def _require_distinct(paths: dict[str, Path | None]) -> None:
    """No file may play two parts, also not through a link."""
    seen: list[tuple[str, Path]] = []
    for name, path in paths.items():
        if path is None:
            continue
        for other, earlier in seen:
            if path.resolve() == earlier.resolve() or (path.exists() and earlier.exists() and os.path.samefile(path, earlier)):
                raise StoreError(f"{name} and {other} are the same file, {path}")
        seen.append((name, path))


def _settled(path: Path | None, scratch: Path) -> Path | None:
    """A kept file can come with the open transaction of a process that was killed. SQLite completes it in a copy."""
    if path is None or not any(Path(f"{path}{part}").is_file() and Path(f"{path}{part}").stat().st_size for part in ("-journal", "-wal")):
        return path
    for part in ("", "-journal", "-wal"):
        if Path(f"{path}{part}").is_file():
            shutil.copyfile(f"{path}{part}", f"{scratch}{part}")
    try:
        with contextlib.closing(sqlite3.connect(scratch, isolation_level=None)) as db:
            db.execute("PRAGMA journal_mode=DELETE").fetchall()
            db.execute("SELECT count(*) FROM sqlite_master").fetchall()
    except sqlite3.Error as exc:
        raise StoreError(f"{path} can not be read with its unfinished transaction: {exc}") from exc
    return scratch


def lost_runs(path: Path) -> str:
    return (f"the run database {path} is {'empty' if path.exists() else 'missing'}, but the model store knows runs. Nothing was changed. Restore a paired "
            "backup, or start without the earlier runs with 'model-init --discard-runs'")


def _knows_runs(store: Path) -> bool:
    try:
        return store.is_file() and ModelStore(store).verify()["pinned_runs"] > 0
    except StoreError:
        return False  # too damaged to tell; replacing it is the point of a restore


def require_no_left_over(path: Path) -> None:
    """A transaction file without its database holds committed work, and SQLite would drop it or apply it to a new file."""
    left = [f"{path.name}{part}" for part in ("-wal", "-journal") if Path(f"{path}{part}").is_file() and Path(f"{path}{part}").stat().st_size]
    if not path.exists() and left:
        raise StoreError(f"{path} is missing, but {', '.join(left)} is still there and can hold work of it. Nothing was changed. Put the file back, "
                         "restore a paired backup, or for the runs use 'model-init --discard-runs', which keeps all parts")


def _all_files(store: Path, run_db: Path | None) -> list[Path]:
    """Both databases with the files that this module and SQLite make for them. Not the locks, and never a folder."""
    ours = rf"(\.(incoming|replaced)-{STAMP})?(-journal|-wal|-shm)?|\.restoring(\.draft)?"
    return [p for base in (store, run_db) if base is not None and base.parent.is_dir() for p in sorted(base.parent.iterdir())
            if p.is_file() and p.name.startswith(base.name) and re.fullmatch(ours, p.name[len(base.name):])]


def move_aside(files: list[Path], name: str) -> list[str]:
    """Move files to a folder of this name beside each of them, never over an earlier file."""
    folders: dict[Path, Path] = {}
    for path in files:
        folder = folders.setdefault(path.parent, path.parent / name)
        folder.mkdir(exist_ok=True)
        give_to_owner(folder, path.parent)
        # A repeated attempt can find a name taken. The same content is needed once; anything else gets a number.
        target, number = folder / path.name, 1
        while target.exists() and not _same(target, _fingerprint(path)):
            number += 1
            target = folder / f"{path.name}.{number}"
        os.replace(path, target)
    for parent, folder in folders.items():
        sync_dir(folder)
        sync_dir(parent)
    return [str(f) for f in folders.values()]


def aside_name() -> str:
    return f"set-aside-{_stamp()}"


def _set_aside(store: Path, run_db: Path | None) -> list[str]:
    """Move all files away. The old record stays, so that a crash here still blocks every start; its copy tells which folder is unfinished."""
    record = _intent(store)
    name = next((f.parent.name for f in sorted(store.parent.glob(f"set-aside-*/{record.name}"))
                 if f.read_bytes() == record.read_bytes()), aside_name()) if not glob.has_magic(record.name) else aside_name()
    folder = store.parent / name
    folder.mkdir(exist_ok=True)
    give_to_owner(folder, store.parent)
    if not (folder / record.name).exists():
        draft = folder / f"{record.name}.draft"
        shutil.copyfile(record, draft)
        give_to_owner(draft, store.parent)
        sync_file(draft)
        os.replace(draft, folder / record.name)
        sync_dir(folder)
    move_aside([p for p in _all_files(store, run_db) if p != record], name)
    return [str(parent / name) for parent in dict.fromkeys((store.parent, *([run_db.parent] if run_db else []))) if (parent / name).is_dir()]


def restore(source: Path, store: Path, run_db: Path | None, replace: bool = False, dry_run: bool = False, accept_loss: bool = False,
            runs: Path | None = None, set_aside: bool = False) -> dict[str, Any]:
    """Check a backup against every stored run, then put it in place. A refusal changes nothing.

    source is a model store file, or the folder of a paired backup. runs names the run database that goes with a single
    file, which undoes an earlier restore from its *.replaced-<time> files. set_aside is the way out of an interrupted
    restore that can be neither completed nor aborted: every present file moves to a folder, then the backup is restored.
    """
    # Nothing in the record may depend on the folder that the command was started in.
    source, store, run_db = source.resolve(), store.resolve(), run_db.resolve() if run_db else None
    runs = runs.resolve() if runs else None
    with contextlib.nullcontext() if dry_run else alone(store, run_db), tempfile.TemporaryDirectory(prefix="twin-restore-") as scratch:
        if not set_aside:
            require_finished(store, run_db)
        elif not _intent(store).exists():
            raise StoreError("--set-aside is only for an interrupted restore, and there is none")
        else:
            try:
                record = _read_intent(store)
            except StoreError:
                record = None  # unreadable, which is one of the reasons to be here
            if record is not None:
                _require_same_place(record, run_db)
        folder = source.is_dir()
        pair = folder or runs is not None
        if folder and runs is not None:
            raise StoreError("a paired backup already has its run database")
        if pair and run_db is None:
            raise StoreError("a backup with runs needs TWIN_DB to name the run database file")
        manifest = _read_pair(source) if folder else None
        models_file, runs_file = (source / PAIR["models"], source / PAIR["runs"]) if folder else (source, runs)
        for path in (models_file, runs_file):
            if path is not None and not path.is_file():
                raise StoreError(f"no backup file {path}")
        _require_distinct({"the backup of the models": models_file, "the backup of the runs": runs_file, "the model store": store, "the run database": run_db})
        if set_aside and not pair:
            raise StoreError("--set-aside needs a backup of both databases")
        for path in (store, run_db):
            if path is not None and os.path.lexists(path) and not path.is_file():
                raise StoreError(f"{path} is not an ordinary file")
        named = {p for p in (source, models_file, runs_file) if p is not None}
        if set_aside and named & set(_all_files(store, run_db)):
            raise StoreError("the backup is one of the files that would be set aside; move it to another folder first")
        models_file, runs_file = _settled(models_file, Path(scratch) / "models"), _settled(runs_file, Path(scratch) / "runs")
        origin = ModelStore(models_file, backup=True)
        info = origin.verify(mode="ro")
        if manifest is not None and manifest.get("store_id") != info["store_id"]:
            raise StoreError(f"{source} is damaged: its manifest names another model store")
        if pair:
            links = check_run_db(runs_file)
            if folder and links.store_id is None:
                raise StoreError(f"{runs_file} does not say which model store it belongs to")
        else:
            links = check_run_db(run_db) if run_db is not None and run_db.exists() else None
            if links is None and run_db is not None and _knows_runs(store):
                raise StoreError(lost_runs(run_db))
        found = conflicts(links, info["store_id"], origin.available(mode="ro")) if links else []
        found_again = links.accepted & set(links.with_model(origin.available(mode="ro"))) if links else set()
        existing = [str(p) for p in ((store, run_db) if pair else (store,)) if p.exists()]
        inboxes = _plan_inboxes(source, manifest)
        out = {"dry_run": dry_run, "from": str(source), "to": str(store), "paired": pair, "replaces": existing, "conflicts": found,
               "runs": len(links.run_ids()) if links else None if run_db is None else 0, "runs_without_model_record": len(links.unrecorded) if links else 0, "backup": info, **({"inboxes": inboxes} if inboxes else {})}
        if pair and found:
            raise StoreError("the two files of this backup do not belong together: " + "; ".join(found[:5]))
        if dry_run:
            return {**out, "ok": not found or accept_loss}
        if found and not accept_loss:
            require_agreement(links, info["store_id"], origin.available(mode="ro"), source)
        if set_aside:
            folders = _set_aside(store, run_db)
            with _with_inboxes(inboxes, store):
                _replace(origin, runs_file, store, run_db, links, named, folders)
            return {**out, "ok": True, "set_aside": folders, "store": ModelStore(store).verify()}
        if existing and not replace:
            raise StoreError(f"{' and '.join(existing)} already exist; use --replace to keep the present files aside and restore the backup")
        with _with_inboxes(inboxes, store):
            kept = _replace(origin, runs_file if pair else run_db if found or found_again else None, store, run_db, links, named)
        return {**out, "ok": True, "previous_kept_as": kept, "store": ModelStore(store).verify()}


def replace_missing(fresh: ModelStore, store: Path, run_db: Path | None) -> None:
    """Start again after a lost store, on the operator's word. The caller holds the locks."""
    links = check_run_db(run_db) if run_db is not None and run_db.exists() else None
    _replace(fresh, run_db if links else None, store, run_db, links)
