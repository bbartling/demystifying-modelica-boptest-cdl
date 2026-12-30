"""A second copy of an archive on another disk, read back and restored, before anything that it holds may be deleted.

    make    copies the archive, checks the copy where it lies, restores it into a new store and compares that store, then writes a receipt
    why_not  '' when the copy is there, is the same archive, was restored, and lies on another disk; else what is missing

TWIN_ARCHIVE_COPY_DIR names the folder. It has to exist: when a disk is not plugged in, its folder is missing or lies on the first disk, and
both are refused. A folder on the same volume or on the same physical disk is refused.

Where the disks can not be told apart (a network drive, a volume of a container, a virtual disk) a copy may be made and restored for a test, and
the receipt keeps the words of the person who says where it lies. Words are no proof, so such a copy never lets anything be deleted.

    Pair    the archive and its second copy, bound for one cleanup: both are read once, and right before every deletion it is asked again
            whether they are the same files, still there, and still on two disks
"""
from __future__ import annotations

import contextlib
import ctypes
import json
import os
import shutil
import sys
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from . import retention
from .model_store import _place_new, sync_file
from .retention import Damaged, Refused

FORMAT = "twin-second-copy/v1"
SPARE_BYTES = retention.SPARE_BYTES
ANSWER_S = 5.0  # a disk that needs longer to say whether a file is there counts as not there. Readings wait for this answer
SHARED_BUSES = {8: "RAID", 9: "iSCSI", 14: "virtual", 15: "a file", 16: "storage pool"}  # STORAGE_BUS_TYPE. Two of them can lie on one disk


def folder(sub: str) -> Path | None:
    named = os.environ.get("TWIN_ARCHIVE_COPY_DIR", "").strip()
    return Path(named).resolve() / sub if named else None


# --- which disk ------------------------------------------------------------------------------------
def plain_disk(bus: int, product: bytes) -> bool:
    """Whether a disk is one piece of hardware as far as it says. A virtual disk has a number of its own and still lies on another disk."""
    return bus not in SHARED_BUSES and not any(word in product.lower() for word in (b"virtual", b"qemu", b"vmware", b"vbox", b"msft"))


def _windows_disk(path: Path) -> int | None:
    """The number of the physical disk, asked without any right to it. None for a network drive and for everything that is no plain disk."""
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    root = ctypes.create_unicode_buffer(260)
    if not k.GetVolumePathNameW(str(path), root, 260) or k.GetDriveTypeW(root.value) not in (2, 3):  # removable or fixed
        return None
    name = ctypes.create_unicode_buffer(60)
    if not k.GetVolumeNameForVolumeMountPointW(root.value, name, 60):
        return None
    k.CreateFileW.restype = wintypes.HANDLE
    handle = k.CreateFileW(name.value.rstrip("\\"), 0, 3, None, 3, 0, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        return None
    try:
        out, got = (wintypes.DWORD * 3)(), wintypes.DWORD()
        ok = k.DeviceIoControl(wintypes.HANDLE(handle), 0x2D1080, None, 0, out, ctypes.sizeof(out), ctypes.byref(got), None)  # IOCTL_STORAGE_GET_DEVICE_NUMBER
        if not ok or out[0] != 7:  # 7: a disk
            return None
        ask, told = (wintypes.DWORD * 3)(), ctypes.create_string_buffer(1024)
        if not k.DeviceIoControl(wintypes.HANDLE(handle), 0x2D1400, ask, ctypes.sizeof(ask), told, len(told), ctypes.byref(got), None):  # IOCTL_STORAGE_QUERY_PROPERTY
            return None
        at = lambda n: int.from_bytes(told.raw[n:n + 4], "little")
        names = b" ".join(told.raw[at(n):].split(b"\0")[0] for n in (12, 16) if at(n))  # maker and product
        return int(out[1]) if plain_disk(at(28), names) else None
    finally:
        k.CloseHandle(wintypes.HANDLE(handle))


def _linux_disks(device: int) -> frozenset[str] | None:
    def under(node: Path) -> set[str]:
        slaves = list((node / "slaves").iterdir()) if (node / "slaves").is_dir() else []
        if slaves:  # an encrypted disk, a volume group or a RAID
            return set().union(*(under(s.resolve()) for s in slaves))
        return {node.parent.name if (node / "partition").exists() else node.name}
    node = Path(f"/sys/dev/block/{os.major(device)}:{os.minor(device)}")
    if not node.exists():
        return None
    found = under(node.resolve())
    for name in found:
        about = Path("/sys/block") / name / "device"  # a loop, network or memory device has none, a disk of a virtual machine says so or has no maker
        words = b" ".join((about / n).read_bytes() for n in ("vendor", "model") if (about / n).is_file())
        if name.startswith(("vd", "xvd", "dm-", "loop", "nbd", "rbd", "zram", "ram")) or not words.strip() or not plain_disk(0, words):
            return None
    return frozenset(found)


def disks(path: Path) -> tuple[int, frozenset | None]:
    """The volume of a path and the physical disks under it, None when they can not be known."""
    device = path.stat().st_dev
    with contextlib.suppress(OSError, AttributeError, ValueError):
        if sys.platform == "win32":
            n = _windows_disk(path)
            return device, None if n is None else frozenset({n})
        return device, _linux_disks(device)
    return device, None


UNKNOWN = "another volume; which disk it is on can not be known here"


def apart(copy: Path, others: Iterable[Path], proven: bool = False) -> str:
    """How far the folder of the copy is from the others. Refused when it is known to be too near, and with `proven` also when nobody can know it."""
    base = copy if copy.is_dir() else copy.parent
    if not base.is_dir():
        raise Refused("the folder of TWIN_ARCHIVE_COPY_DIR is not there. Is its disk connected?")
    (volume, own), known = disks(base), True
    for other in others:
        its_volume, its = disks(other)
        if its_volume == volume:
            raise Refused("the second copy would be on the same volume as the first. Use another disk")
        if own is not None and its is not None and own & its:
            raise Refused("the second copy would be on another volume of the same physical disk. Use another disk")
        known = known and own is not None and its is not None
    if proven and not known:
        raise Refused("nobody can prove that its second copy is on another disk: it is on a network drive, a volume of a container or a virtual disk. The words in its receipt do not prove it, so nothing is deleted. The copy itself can be used")
    return "another physical disk" if known else UNKNOWN


# --- copy and check --------------------------------------------------------------------------------
def _receipt(path: Path) -> Path:
    return path.with_name(path.name + ".receipt.json")


def _sha(path: Path) -> str:
    return retention._outer(path)[2]


def make(row: Mapping[str, Any], first: Path, to: Path | None, others: Iterable[Path], *, where: str, by: str, now: str, verify: Callable[[Path], dict[str, Any]], restore: Callable[[Path, Path], dict[str, Any]]) -> dict[str, Any]:
    """row: the archive as it is listed. first: the folder with the archive. restore(copy, new folder) raises Damaged when a restored store differs."""
    if to is None:
        raise Refused("set TWIN_ARCHIVE_COPY_DIR to a folder on another disk first")
    where = " ".join(where.split())
    if len(where) < 3:
        raise ValueError("say where this copy lies, for example 'USB disk in the office'")
    distance, source = apart(to, [first, *others]), first / row["name"]
    if not source.is_file() or verify(source)["sha256"] != row["sha256"]:
        raise Damaged(f"{row['name']} is not the archive that was written; export it again")
    to.mkdir(exist_ok=True)
    size, target = source.stat().st_size, to / row["name"]
    if not target.exists():
        if (free := shutil.disk_usage(to).free) < size + SPARE_BYTES:
            raise retention.forecast.Overfull(f"the copy needs {size // 10**6} MB, and {SPARE_BYTES // 10**6} MB must stay free; that disk has {free // 10**6} MB")
        work = Path(tempfile.mkdtemp(prefix=".copy-", dir=to))
        try:
            shutil.copyfile(source, work / row["name"])
            sync_file(work / row["name"])
            _place_new(work / row["name"], target)
        except FileExistsError as exc:
            raise Refused(f"another program has made {row['name']} there; it stays as it is") from exc
        except OSError as exc:
            raise retention.forecast.Overfull(f"the copy could not be written ({retention._plain(exc)}). Nothing was deleted") from exc
        finally:
            shutil.rmtree(work, ignore_errors=True)  # made here under a random name
    if _sha(target) != row["sha256"]:
        raise Refused(f"another {row['name']} is already in the folder of the copies; it stays as it is. Move it away, then ask again")
    seen = verify(target)  # from the second disk
    if (free := shutil.disk_usage(first).free) < 6 * size + SPARE_BYTES:
        raise retention.forecast.Overfull(f"the restore of the copy needs about {6 * size // 10**6} MB; the disk has {free // 10**6} MB")
    work = Path(tempfile.mkdtemp(prefix=".restore-", dir=first))
    try:
        restored = restore(target, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    doc = {"format": FORMAT, "archive_id": row["archive_id"], "name": row["name"], "sha256": seen["sha256"], "bytes": seen["bytes"], "where": where, "by": by, "distance": distance, "copied_at": now, "restored": {**restored, "at": now, "ok": True}}
    part = to / f".{row['name']}.{uuid.uuid4().hex[:8]}.part"
    part.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    sync_file(part)
    part.replace(_receipt(target))
    return doc


def read(row: Mapping[str, Any], to: Path | None) -> dict[str, Any] | None:
    with contextlib.suppress(OSError, ValueError):
        doc = json.loads(_receipt(to / row["name"]).read_text(encoding="utf-8")) if to else None
        return doc if isinstance(doc, dict) and doc.get("format") == FORMAT else None
    return None


def why_not(row: Mapping[str, Any], to: Path | None, others: Iterable[Path], verify: Callable[[Path], dict[str, Any]] | None = None) -> str:
    """'' when the archive has a good second copy now. With `verify` all of it is read again, else its bytes are hashed."""
    if to is None:
        return "it has no second copy on another disk (TWIN_ARCHIVE_COPY_DIR is not set)"
    try:
        apart(to, others, proven=True)
        got, path = read(row, to), to / row["name"]
        if not path.is_file():
            return "its second copy is not there"
        if got is None:
            return "its second copy was never restored for a test"
        if got.get("sha256") != row["sha256"] or not (got.get("restored") or {}).get("ok"):
            return "its second copy is of another archive"
        if (verify(path)["sha256"] if verify else _sha(path)) != row["sha256"]:
            return "its second copy was changed"
    except Refused as exc:
        return str(exc)
    except (Damaged, OSError) as exc:
        return f"its second copy can not be trusted: {retention._plain(exc)}"
    return ""


# --- during a cleanup ------------------------------------------------------------------------------
def _windows_change(path: Path) -> tuple[int, ...]:
    """The time of the last change that the file system itself keeps. The time that programs can set back is not enough."""
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = wintypes.HANDLE
    handle = k.CreateFileW(str(path), 0x80, 7, None, 3, 0, None)  # read attributes, everybody else may do everything
    if handle in (None, wintypes.HANDLE(-1).value):
        raise OSError(ctypes.get_last_error(), f"{path.name} can not be opened")
    try:
        out = (ctypes.c_longlong * 5)()
        return (out[3],) if k.GetFileInformationByHandleEx(wintypes.HANDLE(handle), 0, out, ctypes.sizeof(out)) and out[3] else ()
    finally:
        k.CloseHandle(wintypes.HANDLE(handle))


def _identity(path: Path) -> tuple[int, ...]:
    """Which file this is. Five numbers; four where the file system keeps no time of the last change (some USB sticks), and then its bytes have to be read again."""
    s = path.stat()
    change = _windows_change(path) if sys.platform == "win32" else (s.st_ctime_ns,)
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, *change)


def _in_time(ask: Callable[[], Any], what: str) -> Any:
    got: list[Any] = []

    def work() -> None:
        try:
            got.append((ask(), None))
        except BaseException as exc:
            got.append((None, exc))
    t = threading.Thread(target=work, daemon=True, name="twin-second-copy")
    t.start()
    t.join(ANSWER_S)
    if not got:
        raise Refused(f"{what} does not answer")
    if got[0][1]:
        raise got[0][1]
    return got[0][0]


class Pair:
    """An archive and its second copy, bound for one cleanup. Made: both are read whole. still(): the same two files are there, on the same two
    disks. That takes a few milliseconds, so it can be asked while readings wait. again(): like still(), and reads the bytes once more where the
    file system can not say whether a file was changed; not to be asked while somebody waits.

    A disk can still fail between the last answer and the commit of the database. Nobody can put a second disk and a database in one step."""

    def __init__(self, row: Mapping[str, Any], first: Path, to: Path | None, others: Iterable[Path], check: Callable[[Path], str] = _sha):
        self.row, self.first, self.to, self.others, self.check = row, first, to, [first, *others], check
        if to is None:
            raise Refused(f"{row['name']}: {why_not(row, to, self.others)}")
        self.files = {"its archive": first / row["name"], "its second copy": to / row["name"]}
        was = self._look()
        for what, path in self.files.items():
            try:
                same = check(path) == row["sha256"]
            except (Damaged, OSError) as exc:
                raise Refused(f"{row['name']}: {what} can not be trusted: {retention._plain(exc)}") from exc
            if not same:
                raise Refused(f"{row['name']}: {what} is not what was written")
        self.was = was
        self.still()

    def _ask(self) -> dict[str, Any]:
        apart(self.to, self.others, proven=True)
        got = read(self.row, self.to)
        if got is None or got.get("sha256") != self.row["sha256"] or not (got.get("restored") or {}).get("ok"):
            raise Refused("its second copy was never restored for a test")
        return {**{what: _identity(path) for what, path in self.files.items()}, "the receipt of its second copy": _receipt(self.files["its second copy"]).read_bytes(),
                "the disk of its second copy": disks(self.to), "the disk of its archive": disks(self.first)}

    def _look(self) -> dict[str, Any]:
        try:
            return _in_time(self._ask, "the disk of its second copy or of its archive")
        except Refused as exc:
            raise Refused(f"{self.row['name']}: {exc}") from exc
        except OSError as exc:
            raise Refused(f"{self.row['name']}: its archive or its second copy is not there any more ({retention._plain(exc)})") from exc

    def still(self) -> None:
        now = self._look()
        for what, was in self.was.items():
            if now[what] != was:
                raise Refused(f"{self.row['name']}: {what} was changed or replaced after it was read")

    def again(self) -> None:
        self.still()
        for what, path in self.files.items():
            if len(self.was[what]) == 4:
                try:
                    same = self.check(path) == self.row["sha256"]
                except (Damaged, OSError):
                    same = False
                if not same:
                    raise Refused(f"{self.row['name']}: {what} was changed after it was read")


def short(row: Mapping[str, Any], to: Path | None) -> dict[str, Any] | None:
    got = read(row, to)
    return {k: got.get(k) for k in ("where", "by", "copied_at", "distance", "sha256")} if got else None
