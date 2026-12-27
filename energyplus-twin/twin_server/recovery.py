"""Keep the model store and the run database consistent through backup, restore and loss.

A server holds a shared lock on the model store while it runs; replacing a store needs the exclusive lock. A restore
prepares and checks complete new files first, writes down what it is about to replace, and only then replaces them. When it
is interrupted after that point, nothing opens the databases until 'model-restore --resume' has finished the job.
"""
from __future__ import annotations

import contextlib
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
from .store import RunLinks, read_run_links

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

    def __init__(self, store: Path, exclusive: bool = False):
        store.parent.mkdir(parents=True, exist_ok=True)
        self.file = open(f"{store}.lock", "a+b")
        try:
            self._take(exclusive)
        except OSError as exc:
            self.file.close()
            raise StoreError("the model store is in use; stop the server and other commands first" if exclusive
                             else "the model store is being restored; try again when that has finished") from exc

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
        info = store.backup(temp / PAIR["models"])
        links = read_run_links(temp / PAIR["runs"])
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


def _read_pair(folder: Path) -> None:
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        wrong = [name for name in PAIR.values() if _file_sha(folder / name) != manifest["sha256"][name]]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise StoreError(f"{folder} is not a complete paired backup ({type(exc).__name__}: {exc})") from exc
    if wrong:
        raise StoreError(f"{folder} is damaged: {', '.join(wrong)} does not match the manifest")


# --- replace files safely --------------------------------------------------------------------------
def _intent(store: Path) -> Path:
    return Path(f"{store}.restoring")


def require_finished(store: Path) -> None:
    if _intent(store).exists():
        raise StoreError(f"a restore of {store} was interrupted. Finish it with 'python -m twin_server.cli model-restore --resume'")


def _stamp() -> str:
    return f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}"


def _keep_aside(target: Path, stamp: str) -> list[Path]:
    """Copy the present file, with the parts of an unfinished SQLite transaction, under a name that SQLite can open."""
    kept = []
    for part in ("", "-journal", "-wal"):
        source = Path(f"{target}{part}")
        if source.exists():
            copy = Path(f"{target}.replaced-{stamp}{part}")
            shutil.copy2(source, copy)
            sync_file(copy)
            kept.append(copy)
    return kept


def _install(store: Path, files: list[tuple[Path, Path]], stamp: str) -> list[str]:
    """Put prepared files in place of the present ones, all of them or, after an interruption, on resume."""
    kept: list[Path] = []
    intent = _intent(store)
    draft = Path(f"{intent}.draft")
    try:
        for incoming, target in files:
            sync_file(incoming)
            kept += _keep_aside(target, stamp)
        draft.write_text(json.dumps({"format": 1, "files": [[str(a), str(b)] for a, b in files]}) + "\n", encoding="utf-8")
        sync_file(draft)
        for folder in {target.parent for _, target in files}:
            sync_dir(folder)
        os.replace(draft, intent)  # from here on the restore is decided
    except BaseException:
        for path in (*kept, draft):
            path.unlink(missing_ok=True)
        raise
    sync_dir(store.parent)
    _finish(store)
    return [str(p) for p in kept if not p.name.endswith(SIDE_FILES)]


def _finish(store: Path) -> None:
    intent = _intent(store)
    try:
        files = [(Path(a), Path(b)) for a, b in json.loads(intent.read_text(encoding="utf-8"))["files"]]
        for incoming, target in files:
            if incoming.exists():
                for part in SIDE_FILES:  # they belong to the old file and must never be applied to the new one
                    Path(f"{target}{part}").unlink(missing_ok=True)
                os.replace(incoming, target)
                sync_dir(target.parent)
            elif not target.exists():
                raise StoreError(f"{incoming} and {target} are both missing")
        intent.unlink()
        sync_dir(store.parent)
    except (OSError, ValueError, KeyError) as exc:
        raise StoreError(f"the restore stopped before it was complete ({exc}). Finish it with 'model-restore --resume'") from exc


def resume(store: Path) -> dict[str, Any]:
    with StoreLock(store, exclusive=True):
        if not _intent(store).exists():
            raise StoreError("no interrupted restore was found")
        _finish(store)
        return {"resumed": True, "store": ModelStore(store).verify()}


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
    with contextlib.closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        db.execute("INSERT OR REPLACE INTO meta VALUES ('model_store_id', ?)", (store_id,))
        for run_id in lost:
            doc = json.loads(db.execute("SELECT doc FROM runs WHERE run_id = ?", (run_id,)).fetchone()[0])
            db.execute("UPDATE runs SET doc = ? WHERE run_id = ?", (json.dumps({**doc, "model_missing": True}), run_id))
        db.execute("COMMIT")


def _replace(source: ModelStore, runs_source: Path | None, store: Path, run_db: Path | None, links: RunLinks | None) -> list[str]:
    """Build both files completely, check them against each other, then install them."""
    stamp = _stamp()
    targets = {"models": store, **({"runs": run_db} if run_db is not None and runs_source is not None else {})}
    for target in targets.values():  # prepared files of an attempt that was killed before it was decided
        for path in target.parent.glob(f"{target.name}.incoming-*"):
            path.unlink()
    with _incoming(targets, stamp) as new:
        source.copy_to(new["models"])
        prepared = ModelStore(new["models"], backup=True)
        store_id, available = prepared.store_id(), prepared.available()
        lost = [run_id for run_id, _ in links.missing(available)] if links else []
        if links is not None:
            prepared.begin_new_generation({r: s for r, s in links.recorded().items() if r not in lost})
        else:
            prepared.begin_new_generation(None)
        ModelStore(new["models"]).verify()
        if "runs" in targets:
            copy_database(runs_source, new["runs"])
            _adjust_runs(new["runs"], store_id, lost)
            require_agreement(read_run_links(new["runs"]), store_id, available, new["runs"])
        return _install(store, [(new[key], targets[key]) for key in targets], stamp)


def restore(source: Path, store: Path, run_db: Path | None, replace: bool = False, dry_run: bool = False, accept_loss: bool = False,
            runs: Path | None = None) -> dict[str, Any]:
    """Check a backup against every stored run, then put it in place. A refusal changes nothing.

    source is a model store file, or the folder of a paired backup. runs names the run database that goes with a single
    file, which undoes an earlier restore from its *.replaced-<time> files.
    """
    with StoreLock(store, exclusive=not dry_run):
        require_finished(store)
        folder = source.is_dir()
        pair = folder or runs is not None
        if folder and runs is not None:
            raise StoreError("a paired backup already has its run database")
        if folder:
            _read_pair(source)
        elif runs is not None and not runs.is_file():
            raise StoreError(f"no run database file {runs}")
        if pair:
            if run_db is None:
                raise StoreError("a paired backup needs TWIN_DB to name the run database file")
        origin = ModelStore(source / PAIR["models"] if folder else source, backup=True)
        if not origin.path.is_file():
            raise StoreError(f"no backup file {source}")
        info = origin.verify(mode="ro")
        runs_file = source / PAIR["runs"] if folder else runs or run_db
        links = read_run_links(runs_file) if runs_file is not None and runs_file.is_file() else None
        found = conflicts(links, info["store_id"], origin.available(mode="ro")) if links else []
        existing = [str(p) for p in ((store, run_db) if pair else (store,)) if p.exists()]
        out = {"dry_run": dry_run, "from": str(source), "to": str(store), "paired": pair, "replaces": existing, "conflicts": found,
               "runs_without_model_record": len(links.unrecorded) if links else 0, "backup": info}
        if pair and found:
            raise StoreError("the two files of this backup do not belong together: " + "; ".join(found[:5]))
        if dry_run:
            return {**out, "ok": not found or accept_loss}
        if found and not accept_loss:
            require_agreement(links, info["store_id"], origin.available(mode="ro"), source)
        if existing and not replace:
            raise StoreError(f"{' and '.join(existing)} already exist; use --replace to keep the present files aside and restore the backup")
        rewrite = runs_file if pair or found else None
        kept = _replace(origin, rewrite, store, run_db, links)
        return {**out, "ok": True, "previous_kept_as": kept, "store": ModelStore(store).verify()}


def replace_missing(fresh: ModelStore, store: Path, run_db: Path | None) -> None:
    """Start again after a lost store, on the operator's word. The caller holds the exclusive lock."""
    links = read_run_links(run_db) if run_db is not None and run_db.is_file() else None
    _replace(fresh, run_db if links else None, store, run_db, links)
