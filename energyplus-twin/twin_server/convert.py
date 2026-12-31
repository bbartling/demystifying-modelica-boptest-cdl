"""Bring a model of an older EnergyPlus to the version of this service, with the converters that come with EnergyPlus.

One converter knows one step, for example 25.1 to 25.2, so an old model passes several. Only programs with the names below are started, only
from the folder of the installed EnergyPlus, and only in a scratch folder of this job. The text that came is never written to. Each result is
checked before it goes into the next step, and the last one is a proposal: a person makes a candidate of it and publishes it.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from . import idf, validate
from .model_store import utc
from .workdir import WorkDir

VERSIONS = ("9.0", "9.1", "9.2", "9.3", "9.4", "9.5", "9.6", "22.1", "22.2", "23.1", "23.2", "24.1", "24.2", "25.1", "25.2", "26.1")
STEP_SECONDS = 180.0
MAX_TEXT = 60_000_000  # bytes of one result
FREE_DISK = 500_000_000
MAX_LISTED = 200
MOVED = 0.0005  # m, more than the converters lose when they write a number
GEOMETRY = ("buildingsurface:detailed", "wall:detailed", "roofceiling:detailed", "floor:detailed", "fenestrationsurface:detailed", "shading:site:detailed",
            "shading:building:detailed", "shading:zone:detailed", "zone", "globalgeometryrules")


class Stopped(RuntimeError):
    """A person stopped the conversion."""


class Failed(ValueError):
    """The conversion can not go on. The message says at which step and why."""


def version_of(text: str) -> str | None:
    """Major and minor version a text states, found without reading its other fields by any schema."""
    found = [i for i in idf.parse(text) if i.kind.casefold() == "version"]
    if len(found) != 1:
        return None
    m = re.fullmatch(r"(\d+)\.(\d+)(?:\.\d+)*", found[0].get(0).strip())
    return f"{int(m[1])}.{int(m[2])}" if m else None


# --- the input definition of each version -------------------------------------------------------
class Definition:
    """Objects and fields of one Energy+.idd: enough to say whether a text was written for it."""

    def __init__(self, path: Path):
        self.objects: dict[str, dict[str, Any]] = {}
        row: dict[str, Any] | None = None
        field: dict[str, Any] | None = None
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            code, _, note = line.split("!", 1)[0].partition("\\")
            code, note = code.strip(), note.strip()
            if code:
                parts = [p.strip() for p in re.split(r"[,;]", code) if p.strip()]
                if all(re.fullmatch(r"[AN]\d+", p) for p in parts):
                    for part in parts if row is not None else ():
                        field = {"name": part, "numeric": part[0] == "N", "keys": set(), "required": False, "words": set()}
                        row["fields"].append(field)
                elif len(parts) == 1:
                    row, field = {"name": parts[0], "fields": [], "repeat": 0}, None
                    self.objects[parts[0].casefold()] = row
            if not note or row is None:
                continue
            word, _, rest = note.partition(" ")
            word, rest = word.casefold(), rest.strip()
            if field is None:
                if m := re.match(r"extensible:(\d+)", word):
                    row["repeat"] = int(m[1])
            elif word == "field":
                field["name"] = rest
            elif word == "key":
                field["keys"].add(rest.casefold())
            elif word == "required-field":
                field["required"] = True
            elif word in ("autosizable", "autocalculatable"):
                field["words"].add({"autosizable": "autosize", "autocalculatable": "autocalculate"}[word])

    def field(self, kind: str, index: int) -> dict[str, Any] | None:
        row = self.objects.get(kind.casefold())
        if row is None:
            return None
        fields, repeat = row["fields"], row["repeat"]
        if index < len(fields):
            return fields[index]
        return fields[len(fields) - repeat + (index - len(fields)) % repeat] if 0 < repeat <= len(fields) else None

    def named(self, item: idf.Item) -> dict[str, str]:
        out: dict[str, str] = {}
        for i, value in enumerate(item.fields):
            spec = self.field(item.kind, i)
            name = re.sub(r"\s*\{.*?\}|\s+", " ", spec["name"]).strip() if spec else f"field {i + 1}"
            out[name if name not in out else f"{name} ({i + 1})"] = value
        return out

    def points(self, item: idf.Item) -> list[tuple[float, float, float]] | None:
        """Vertices of a detailed surface, or None when its list is not whole."""
        row = self.objects.get(item.kind.casefold())
        at = next((i for i, f in enumerate(row["fields"]) if f["name"].casefold().startswith("vertex 1 x")), None) if row else None
        if at is None:
            return None
        numbers = [idf.number(v) for v in item.fields[at:]]
        while numbers and numbers[-1] is None:
            numbers.pop()
        if len(numbers) % 3 or None in numbers or len(numbers) < 9:
            return None
        return [tuple(numbers[i:i + 3]) for i in range(0, len(numbers), 3)]  # type: ignore[misc]


@lru_cache(maxsize=4)
def definition(path: Path) -> Definition:
    return Definition(path)


def misfits(items: Iterable[idf.Item], rules: Definition) -> list[dict[str, Any]]:
    """Where a text does not fit the version it states. A shifted field gives numbers that look right, so geometry is read strictly."""
    out: list[dict[str, Any]] = []
    for item in items:
        kind = item.kind.casefold()
        row = rules.objects.get(kind)
        add = lambda why, item=item, kind=kind: out.append({"object": item.kind, "name": item.get(0), "line": item.line, "why": why, "geometry": kind in GEOMETRY})
        if row is None:
            add("this version has no such object")
            continue
        for i in range(max(len(item.fields), len(row["fields"]) if kind in GEOMETRY else 0)):
            spec, value = rules.field(item.kind, i), item.get(i).strip()
            if spec is None:
                add(f"it has {len(item.fields)} fields and this version knows {len(row['fields'])}")
                break
            if not value:
                if spec["required"] and kind in GEOMETRY and not spec["name"].casefold().startswith("vertex"):
                    add(f"{spec['name']} is empty and this version needs it")
                    break
                continue
            if spec["numeric"] and idf.number(value) is None and value.casefold() not in spec["words"] | {"autosize", "autocalculate"}:
                add(f"{spec['name']} is {value[:40]!r}, not a number")
                break
            if spec["keys"] and not spec["numeric"] and value.casefold() not in spec["keys"]:
                add(f"{spec['name']} is {value[:40]!r}, which this version does not know")
                break
        else:
            if kind in GEOMETRY and "detailed" in kind:
                points = rules.points(item)
                count = next((idf.number(item.get(i)) for i, f in enumerate(row["fields"]) if f["name"].casefold() == "number of vertices"), None)
                if points is None:
                    add("its vertices are not whole groups of x, y and z")
                elif count is not None and int(count) != len(points):
                    add(f"it states {count:g} vertices and lists {len(points)}")
    return out


# --- the chain ----------------------------------------------------------------------------------
def folder(root: Path | None) -> Path | None:
    place = Path(root) / "PreProcess" / "IDFVersionUpdater" if root else None
    return place if place is not None and place.is_dir() else None


def _dash(version: str) -> str:
    return version.replace(".", "-") + "-0"


def plan(found: str | None, wanted: str, root: Path | None) -> dict[str, Any]:
    """Which steps lead from one version to the other, and what is missing here. Starts nothing."""
    doc: dict[str, Any] = {"from": found, "to": wanted, "steps": [], "missing": [], "possible": False, "why": None}
    if found == wanted:
        return {**doc, "why": "the model is of this version already"}
    if found is None:
        return {**doc, "why": "the text does not state one version, so no converter can be chosen. Do not guess it: ask who made the model"}
    if found not in VERSIONS or wanted not in VERSIONS or VERSIONS.index(found) > VERSIONS.index(wanted):
        newer = tuple(map(int, found.split("."))) > tuple(map(int, wanted.split(".")))
        return {**doc, "why": f"the model is of EnergyPlus {found}, " + ("newer than this service. Converters only go forward" if newer else
                f"and the converters start at {VERSIONS[0]}. Bring it to {VERSIONS[0]} with an older EnergyPlus first")}
    place = folder(root)
    for a, b in zip(VERSIONS[VERSIONS.index(found):VERSIONS.index(wanted)], VERSIONS[VERSIONS.index(found) + 1:]):
        tool = f"Transition-V{_dash(a)}-to-V{_dash(b)}" + (".exe" if os.name == "nt" else "")
        needs = (tool, f"V{_dash(a)}-Energy+.idd", f"V{_dash(b)}-Energy+.idd")
        lost = [n for n in needs if place is None or not (place / n).is_file() or (place / n).is_symlink()]
        doc["steps"].append({"from": a, "to": b, "tool": tool, "ready": not lost})
        doc["missing"] += [n for n in lost if n not in doc["missing"]]
    if doc["missing"]:
        return {**doc, "why": ("this installation has no IDFVersionUpdater folder" if place is None else f"not installed here: {', '.join(doc['missing'][:4])}")
                + f". Install the complete EnergyPlus {wanted}, or convert the model elsewhere and bring the result"}
    return {**doc, "possible": True}


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _step(text: str, step: dict[str, Any], place: Path, work: Path, stop: threading.Event) -> tuple[str, dict[str, Any]]:
    a, b = step["from"], step["to"]
    label = f"step {a} to {b}"
    if shutil.disk_usage(work).free < FREE_DISK:
        raise Failed(f"{label}: less than {FREE_DISK // 1_000_000} MB are free for temporary files")
    names = f"Report Variables {_dash(a)} to {_dash(b)}.csv"
    for name in (f"V{_dash(a)}-Energy+.idd", f"V{_dash(b)}-Energy+.idd", names):
        if (place / name).is_file():
            shutil.copyfile(place / name, work / name)
    data = text.encode("utf-8")
    (work / "model.idf").write_bytes(data)
    began, env = time.monotonic(), {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "WINDIR", "PATH", "LANG")}
    with open(work / "said.txt", "wb") as said:
        child = subprocess.Popen([str(place / step["tool"]), "model.idf"], cwd=work, env={**env, "TEMP": str(work), "TMP": str(work)}, stdin=subprocess.DEVNULL, stdout=said,
                                 stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        why = None
        try:
            while child.poll() is None:
                size = max((p.stat().st_size for p in work.iterdir() if p.is_file()), default=0)
                why = "stopped" if stop.is_set() else "time" if time.monotonic() - began > STEP_SECONDS else "size" if size > MAX_TEXT else None
                if why:
                    break
                time.sleep(0.05)
        finally:
            if child.poll() is None:
                child.kill()
            child.wait()
    if why == "stopped":
        raise Stopped(f"{label}: stopped")
    if why:
        raise Failed(f"{label}: the converter " + (f"did not end within {STEP_SECONDS:g} s" if why == "time" else f"wrote more than {MAX_TEXT // 1_000_000} MB"))
    printed = (work / "said.txt").read_text(encoding="utf-8", errors="replace")[-200_000:]
    # The line with the counts appears only when there was something to count, so the end of the objects is the sign that it finished.
    done, severe = "Processing idf objects complete" in printed, re.search(r";\s*(\d+) Severe", printed)
    new = work / "model.idfnew"
    if child.returncode or not done or (severe and int(severe[1])) or not new.is_file():
        said_so = next((s.strip(" *") for s in printed.splitlines() if "severe" in s.casefold() or "fatal" in s.casefold()), "")
        raise Failed(f"{label}: the converter did not finish (exit code {child.returncode}). {said_so[:300]}".strip())
    out = new.read_bytes()
    if len(out) > MAX_TEXT:
        raise Failed(f"{label}: the result has more than {MAX_TEXT // 1_000_000} MB")
    notes = [s.strip(" *") for s in printed.splitlines() if s.lstrip().startswith("**")]
    warnings = [" ".join([n, *(m.replace("~~~", "").strip(" *") for m in notes[i + 1:i + 2] if m.startswith("~~~"))]) for i, n in enumerate(notes) if n.startswith("Warning")]
    if not (work / names).is_file():
        warnings.append(f"{names} is not installed, so renamed output variables keep their old names")
    try:
        result = out.decode("utf-8")
    except UnicodeDecodeError:
        result = out.decode("cp1252", errors="replace")
        warnings.append("the result was not UTF-8; it was read as Windows-1252")
    return result.replace("\r\n", "\n"), {**{k: step[k] for k in ("from", "to", "tool")}, "tool_sha256": _hash((place / step["tool"]).read_bytes()), "input_sha256": _hash(data), "result_sha256": _hash(out),
                                         "seconds": round(time.monotonic() - began, 2), "warnings": warnings[:MAX_LISTED], "warning_count": len(warnings)}


def _moved(before: list[idf.Item], old: Definition, after: list[idf.Item], new: Definition) -> list[str]:
    """Surfaces whose vertices are not the same after a step. No step between these versions changes a shape."""
    shapes = lambda items, rules: {(i.kind.casefold(), i.get(0).strip().casefold()): rules.points(i) for i in items if i.kind.casefold() in GEOMETRY and "detailed" in i.kind.casefold()}
    a, b = shapes(before, old), shapes(after, new)
    differs = lambda p, q: p is None or q is None or len(p) != len(q) or any(abs(x - y) > MOVED for u, v in zip(p, q) for x, y in zip(u, v))
    return [name for (kind, name) in a.keys() | b.keys() if (kind, name) not in a or (kind, name) not in b or differs(a[kind, name], b[kind, name])]


def compare(before: str, old: Definition, after: str, new: Definition) -> dict[str, Any]:
    """What differs, by object and by the name of the field. Comments and the order of fields do not count."""
    def rows(text: str, rules: Definition) -> dict[tuple[str, str, int], tuple[idf.Item, dict[str, str]]]:
        out: dict[tuple[str, str, int], tuple[idf.Item, dict[str, str]]] = {}
        for item in idf.parse(text):
            n = 0
            while (key := (item.kind.casefold(), item.get(0).strip().casefold(), n)) in out:
                n += 1
            out[key] = item, {k: v.strip() for k, v in rules.named(item).items()}
        return out

    same = lambda x, y: x.casefold() == y.casefold() or (idf.number(x) is not None and idf.number(x) == idf.number(y))
    a, b = rows(before, old), rows(after, new)
    alone, new_ones = [k for k in a if k not in b], [k for k in b if k not in a]
    for kind in {k[0] for k in alone}:  # an object without a name has a value in its first field, which may be written differently
        left, right = [k for k in alone if k[0] == kind], [k for k in new_ones if k[0] == kind]
        if len(left) == len(right):
            for x, y in zip(left, right):
                b[x] = b.pop(y)
    label = lambda item: {"object": item.kind, "name": item.get(0)}
    changed, relabelled = [], 0
    for key in a:
        if key not in b or key[0] == "version":
            continue
        fields = [{"field": f, "before": a[key][1].get(f) or None, "after": b[key][1].get(f) or None} for f in {**a[key][1], **b[key][1]}
                  if not same(a[key][1].get(f) or "", b[key][1].get(f) or "")]
        filled = lambda values: [v.casefold() for v in values.values() if v]
        if fields and filled(a[key][1]) == filled(b[key][1]):
            relabelled += 1  # the same values in the same order; only the version calls a field differently
        elif fields:
            changed.append({**label(b[key][0]), "fields": fields[:20], "field_count": len(fields)})
    gone, added = [label(a[k][0]) for k in a if k not in b], [label(b[k][0]) for k in b if k not in a]
    return {"objects_before": len(a), "objects_after": len(b), "changed": changed[:MAX_LISTED], "removed": gone[:MAX_LISTED], "added": added[:MAX_LISTED],
            "counts": {"changed": len(changed), "removed": len(gone), "added": len(added), "relabelled": relabelled}}


def chain(text: str, wanted: str, root: Path | None, stop: threading.Event | None = None, tell: Any = None) -> tuple[str, dict[str, Any]]:
    """The converted text and the record of it. Raises Failed or Stopped, and then nothing of the result is kept."""
    stop = stop or threading.Event()
    validate.require_safe(text)
    way = plan(version_of(text), wanted, root)
    if not way["possible"]:
        raise Failed(way["why"])
    place = folder(root)
    assert place is not None
    rules_of = lambda version: definition(place / f"V{_dash(version)}-Energy+.idd")
    first, now, steps, items, rules = text, text, [], idf.parse(text), rules_of(way["from"])

    def fits(items: list[idf.Item], rules: Definition, version: str, whose: str) -> list[dict[str, Any]]:
        wrong = misfits(items, rules)
        if shape := [w for w in wrong if w["geometry"]]:
            w = shape[0]
            raise Failed(f"{whose} says EnergyPlus {version} and is not written for it: {w['object']} {w['name']!r} in line {w['line']}: {w['why']}"
                         + (f", and {len(shape) - 1} more. " if len(shape) > 1 else ". ") + "With the wrong version the vertices would be read from the wrong fields.")
        return wrong

    odd = fits(items, rules, way["from"], "the model")
    for number, step in enumerate(way["steps"]):
        if tell:
            tell(number, len(way["steps"]), step)
        with WorkDir("convert") as work:
            now, row = _step(now, step, place, work, stop)
        label = f"step {step['from']} to {step['to']}"
        validate.require_safe(now)
        if version_of(now) != step["to"]:
            raise Failed(f"{label}: the result states version {version_of(now)}")
        after, next_rules = idf.parse(now), rules_of(step["to"])
        fits(after, next_rules, step["to"], f"the result of {label}")
        if moved := _moved(items, rules, after, next_rules):
            raise Failed(f"{label}: the vertices of {moved[0]!r} are not the same as before" + (f", and of {len(moved) - 1} more" if len(moved) > 1 else ""))
        items, rules = after, next_rules
        steps.append(row)
    return now, {"from": way["from"], "to": wanted, "steps": steps, "seconds": round(sum(s["seconds"] for s in steps), 2), "input_sha256": _hash(first.encode()), "result_sha256": _hash(now.encode()),
                 "does_not_fit": odd[:MAX_LISTED], "diff": compare(first, rules_of(way["from"]), now, rules)}


# --- jobs ---------------------------------------------------------------------------------------
class Jobs:
    """At most one conversion at a time. A job lives in this process; what it leaves is in the import record."""

    def __init__(self, closing: threading.Event | None = None):
        self.lock = threading.Lock()
        self.jobs: dict[str, dict[str, Any]] = {}
        self.closing = closing

    def start(self, key: str, work: Any) -> dict[str, Any]:
        """`work(stop, tell)` runs in a thread and stores its own result."""
        with self.lock:
            if any(j["state"] == "running" for j in self.jobs.values()):
                raise Busy("another conversion is running; wait for it or stop it")
            job = {"id": str(uuid.uuid4()), "state": "running", "started_at": utc(), "step": 0, "steps": 0, "at": None, "error": None, "stop": threading.Event()}
            self.jobs[key] = job
            job["thread"] = threading.Thread(target=self._run, args=(job, work), daemon=True, name="convert")
        job["thread"].start()
        return self.public(job)

    def _run(self, job: dict[str, Any], work: Any) -> None:
        def tell(number: int, total: int, step: dict[str, Any]) -> None:
            job.update(step=number + 1, steps=total, at=f"{step['from']} to {step['to']}")

        state, error = "done", None
        try:
            work(job["stop"], tell)
        except Stopped as exc:
            state, error = "stopped", str(exc)
        except (ValueError, KeyError) as exc:
            state, error = "failed", str(exc).strip("'\"")
        except Exception as exc:  # noqa: BLE001 - a thread must say how it ended
            state, error = "failed", f"{type(exc).__name__} during the conversion"
        with self.lock:
            job.update(state=state, error=error, ended_at=utc())

    def of(self, key: str) -> dict[str, Any] | None:
        with self.lock:
            return self.public(self.jobs[key]) if key in self.jobs else None

    def stop(self, key: str) -> None:
        with self.lock:
            if key in self.jobs:
                self.jobs[key]["stop"].set()

    def close(self) -> None:
        """Stop what runs and wait for it, so that no converter outlives the service."""
        with self.lock:
            running = [j for j in self.jobs.values() if j["state"] == "running"]
            for job in running:
                job["stop"].set()
        for job in running:
            job["thread"].join(10)

    @staticmethod
    def public(job: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in job.items() if k not in ("stop", "thread")}


class Busy(RuntimeError):
    pass
