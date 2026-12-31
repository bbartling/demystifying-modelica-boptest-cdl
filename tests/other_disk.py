"""A made-up second disk for tests of second copies: every path with a folder named SECOND in it is on it. The server itself has no such way around."""
import os
from pathlib import Path
from unittest import mock

from twin_server import second_copy

SECOND = "second disk"


def disks(path):
    n = 2 if SECOND in Path(path).parts else 1
    return n, frozenset({n})


def patch():
    """For a program that a test starts."""
    second_copy.disks = disks


def connect(case, root: Path, known: bool = True) -> Path:
    """Connect it for one test, and give its folder."""
    folder = root / SECOND
    folder.mkdir(exist_ok=True)
    change = mock.patch.dict(os.environ, TWIN_ARCHIVE_COPY_DIR=str(folder))
    change.start()
    case.addCleanup(change.stop)
    change = mock.patch.object(second_copy, "disks", disks if known else lambda p: (disks(p)[0], None))
    change.start()
    case.addCleanup(change.stop)
    return folder
