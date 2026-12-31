"""Temporary folders of engine processes. A folder of a server that was killed is removed by the next one, a folder in use never."""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from .model_store import StoreError
from .recovery import StoreLock

PREFIX = "twin-work-"


class WorkDir:
    def __init__(self, purpose: str):
        self.path = Path(tempfile.mkdtemp(prefix=f"{PREFIX}{purpose}-"))
        self.lock = StoreLock(self.path / "owner", exclusive=True)

    def close(self) -> None:
        self.lock.release()
        shutil.rmtree(self.path, ignore_errors=True)

    def __enter__(self) -> Path:
        return self.path

    def __exit__(self, *_exc) -> None:
        self.close()


def sweep() -> list[str]:
    """Remove folders whose owner has ended. Only names and lock files made here count, and a link is never followed."""
    gone = []
    for path in Path(tempfile.gettempdir()).glob(PREFIX + "*"):
        if path.is_symlink() or not path.is_dir() or not (path / "owner.lock").is_file():
            continue
        if os.name != "nt" and path.stat().st_uid != os.geteuid():
            continue
        try:
            StoreLock(path / "owner", exclusive=True).release()
        except (StoreError, OSError):
            continue  # in use
        shutil.rmtree(path, ignore_errors=True)
        gone.append(path.name)
    return gone
