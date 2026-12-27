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
import shutil
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .model_store import ModelStore, StoreError, copy_database, sync_dir, sync_file
from .store import RunLinks, check_run_db

SIDE_FILES = ("-journal", "-wal", "-shm")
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
    out += [f"run {run_id} used model {str(sha)[:12]}, which this store does not have" for run_id, sha in links.missing(available)]
    return out


def require_agreement(links: RunLinks, store_id: str, available: set[str], path: Path) -> None:
    found = conflicts(links, store_id, available)
    if found:
        more = f" (and {len(found) - 5} more)" if len(found) > 5 else ""
        raise StoreError(f"{path} does not fit the run database: {'; '.join(found[:5])}{more}. Nothing was changed. Restore the matching store or a "
                         "paired backup with 'model-restore', or accept the loss with 'model-restore <backup> --replace --accept-loss'")


# --- backup ----------------------------------------------------------------------------------------
def _file_sha(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(handle.read()).hexdigest()


def backup_pair(store: ModelStore, run_db: Path, out: Path) -> dict[str, Any]:
    """A folder with both databases that is checked to belong together. The server may be running."""
    if out.exists():
        raise FileExistsError(f"{out} already exists")
    if not run_db.is_file():
        raise StoreError(f"there is no run database at {run_db}")
    temp = Path(tempfile.mkdtemp(prefix=".twin-backup.", dir=out.parent))
    try:
        # Runs first: every run in the copy already had its model in the store, and a stored run keeps its model.
        copy_database(run_db, temp / PAIR["runs"])
        links = check_run_db(temp / PAIR["runs"])
        info = store.backup(temp / PAIR["models"])
        require_agreement(links, info["store_id"], ModelStore(temp / PAIR["models"], backup=True).available(), temp)
        manifest = {"format": 1, "created_at": info["active"]["published_at"], "store_id": info["store_id"], "active": info["active"],
                    "runs": len(links.models) + len(links.unrecorded), "sha256": {name: _file_sha(temp / name) for name in PAIR.values()}}
        (temp / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        for name in (*PAIR.values(), "manifest.json"):
            sync_file(temp / name)
        sync_dir(temp)
        os.rename(temp, out)
        sync_dir(out.parent)
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    return {**manifest, "path": str(out)}


def _read_pair(folder: Path) -> dict[str, Any]:
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        wrong = [name for name in PAIR.values() if _file_sha(folder / name) != manifest["sha256"][name]]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise StoreError(f"{folder} is not a complete paired backup ({type(exc).__name__}: {exc})") from exc
    if wrong:
        raise StoreError(f"{folder} is damaged: {', '.join(wrong)} does not match the manifest")
    return manifest


# --- replace files safely --------------------------------------------------------------------------
def _intent(store: Path) -> Path:
    return Path(f"{store}.restoring")


def require_finished(store: Path) -> None:
    if _intent(store).exists():
        raise StoreError(f"a restore of {store} was interrupted. Complete it with 'python -m twin_server.cli model-restore --resume', or put the "
                         "old files back with 'model-restore --abort'")


def _stamp() -> str:
    return f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}"


def _fingerprint(path: Path) -> dict[str, Any] | None:
    return {"size": path.stat().st_size, "sha256": _file_sha(path)} if path.is_file() else None


def _same(path: Path, expected: dict[str, Any]) -> bool:
    return path.is_file() and path.stat().st_size == expected["size"] and _file_sha(path) == expected["sha256"]


def _write_intent(store: Path, doc: dict[str, Any]) -> None:
    draft = Path(f"{_intent(store)}.draft")
    draft.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    sync_file(draft)
    os.replace(draft, _intent(store))
    sync_dir(store.parent)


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


def _install(store: Path, run_db: Path | None, files: dict[str, tuple[Path, Path]], stamp: str) -> list[str]:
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
        _write_intent(store, {"format": 2, "purpose": "restore", "run_db": str(run_db) if run_db else None, "files": entries})  # from here on it is decided
    except BaseException:
        if not _intent(store).exists():  # Ctrl-C can arrive right after the decision; then the copies belong to the record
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
        _ = doc["run_db"]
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
    out = []
    for entry in doc["files"]:
        target = Path(entry["target"])
        if doc["purpose"] == "restore":
            wanted = [("", Path(entry["incoming"]), entry)]
        else:
            wanted = [(k["part"], Path(k["copy"]), k) for k in entry["kept"]]
        old = next((k for k in entry["kept"] if not k["part"]), None)
        known = [entry, *([old] if old else [])]
        for part, source, expected in wanted:
            place = Path(f"{target}{part}")
            state = "done" if _same(place, expected) else "pending" if _same(source, expected) else \
                f"{source.name} is {'damaged' if source.exists() else 'missing'}"
            if state == "pending" and not part and place.exists() and not any(_same(place, k) for k in known):
                state = f"{place.name} is neither the old nor the new file"
            out.append({"role": entry["role"], "source": source, "place": place, "state": state, "expected": expected})
        for part in ("", *SIDE_FILES):
            place = Path(f"{target}{part}")
            if part in [w[0] for w in wanted] or not place.exists():
                continue
            # Side files are safe in the kept copies. A main file is only removed when it is the one this restore put there.
            state = "pending" if part or _same(place, entry) else f"{place.name} is not the file that this restore put there"
            out.append({"role": entry["role"], "source": None, "place": place, "state": state, "expected": None})
    return out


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
        if dry_run:
            return _preview(doc, "undo")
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
        if not _intent(targets["models"]).exists():
            for path in names.values():
                for part in ("", *SIDE_FILES):
                    Path(f"{path}{part}").unlink(missing_ok=True)


def _adjust_runs(path: Path, store_id: str, lost: list[str]) -> None:
    """In a prepared copy only: tie the runs to the store, and mark runs whose model is accepted as lost."""
    try:
        with contextlib.closing(sqlite3.connect(path, isolation_level=None)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
            db.execute("INSERT OR REPLACE INTO meta VALUES ('model_store_id', ?)", (store_id,))
            for run_id in lost:
                doc = json.loads(db.execute("SELECT doc FROM runs WHERE run_id = ?", (run_id,)).fetchone()[0])
                db.execute("UPDATE runs SET doc = ? WHERE run_id = ?", (json.dumps({**doc, "model_missing": True}), run_id))
            db.execute("COMMIT")
    except sqlite3.Error as exc:
        raise StoreError(f"cannot prepare the run database: {exc}") from exc


def _replace(source: ModelStore, runs_source: Path | None, store: Path, run_db: Path | None, links: RunLinks | None) -> list[str]:
    """Build both files completely, check them against each other, then install them."""
    stamp = _stamp()
    targets = {"models": store, **({"runs": run_db} if run_db is not None and runs_source is not None else {})}
    for target in targets.values():  # prepared files of an attempt that was killed before it was decided
        for path in target.parent.glob(f"{glob.escape(target.name)}.incoming-*"):
            path.unlink()
    with _incoming(targets, stamp) as new:
        source.copy_to(new["models"])
        prepared = ModelStore(new["models"], backup=True)
        store_id, available = prepared.store_id(), prepared.available()
        lost = [run_id for run_id, _ in links.missing(available)] if links else []
        prepared.begin_new_generation({r: s for r, s in links.recorded().items() if r not in lost} if links is not None else None)
        ModelStore(new["models"]).verify()
        if "runs" in targets:
            copy_database(runs_source, new["runs"])
            _adjust_runs(new["runs"], store_id, lost)
            copied = check_run_db(new["runs"])
            if copied.run_ids() != links.run_ids():
                raise StoreError("the run database changed while it was being copied")
            require_agreement(copied, store_id, available, new["runs"])
        return _install(store, run_db, {key: (new[key], targets[key]) for key in targets}, stamp)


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


def restore(source: Path, store: Path, run_db: Path | None, replace: bool = False, dry_run: bool = False, accept_loss: bool = False,
            runs: Path | None = None) -> dict[str, Any]:
    """Check a backup against every stored run, then put it in place. A refusal changes nothing.

    source is a model store file, or the folder of a paired backup. runs names the run database that goes with a single
    file, which undoes an earlier restore from its *.replaced-<time> files.
    """
    # Nothing in the record may depend on the folder that the command was started in.
    source, store, run_db = source.resolve(), store.resolve(), run_db.resolve() if run_db else None
    runs = runs.resolve() if runs else None
    with contextlib.nullcontext() if dry_run else alone(store, run_db):
        require_finished(store)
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
        found = conflicts(links, info["store_id"], origin.available(mode="ro")) if links else []
        existing = [str(p) for p in ((store, run_db) if pair else (store,)) if p.exists()]
        out = {"dry_run": dry_run, "from": str(source), "to": str(store), "paired": pair, "replaces": existing, "conflicts": found,
               "runs": len(links.run_ids()) if links else 0, "runs_without_model_record": len(links.unrecorded) if links else 0, "backup": info}
        if pair and found:
            raise StoreError("the two files of this backup do not belong together: " + "; ".join(found[:5]))
        if dry_run:
            return {**out, "ok": not found or accept_loss}
        if found and not accept_loss:
            require_agreement(links, info["store_id"], origin.available(mode="ro"), source)
        if existing and not replace:
            raise StoreError(f"{' and '.join(existing)} already exist; use --replace to keep the present files aside and restore the backup")
        kept = _replace(origin, runs_file if pair else run_db if found else None, store, run_db, links)
        return {**out, "ok": True, "previous_kept_as": kept, "store": ModelStore(store).verify()}


def replace_missing(fresh: ModelStore, store: Path, run_db: Path | None) -> None:
    """Start again after a lost store, on the operator's word. The caller holds the locks."""
    links = check_run_db(run_db) if run_db is not None and run_db.exists() else None
    _replace(fresh, run_db if links else None, store, run_db, links)
