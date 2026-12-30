"""Read and change EnergyPlus input text by object and field, not by pattern.

The text stays the source: a change replaces exactly the characters of one field, so comments, order and layout survive. Field names,
order, defaults and limits come from Energy+.schema.epJSON of the installed EnergyPlus, never from a list in this file.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Iterator

_TOKEN = re.compile(r"[,;!]")
NUMBER = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eEdD][+-]?\d+)?")


@dataclass
class Item:
    """One object. fields excludes the type; spans are the places of the stripped values in the text."""
    kind: str
    fields: list[str]
    spans: list[tuple[int, int]]
    start: int
    end: int  # just after the semicolon
    line: int

    def get(self, index: int, default: str = "") -> str:
        return self.fields[index] if 0 <= index < len(self.fields) and self.fields[index] != "" else default


def parse(text: str) -> list[Item]:
    """All objects in order. An object without its semicolon is an error, because EnergyPlus would join it with the next one."""
    out: list[Item] = []
    pos, begin, parts, first = 0, 0, [], None
    row, counted = 1, 0  # line number of the text before counted
    clean: list[tuple[int, int]] = []  # pieces of the present field outside comments

    def close(at: int) -> None:
        nonlocal clean
        clean.append((begin, at))
        value = " ".join(p for p in (text[a:b].strip() for a, b in clean) if p)
        inside = [(a, b) for a, b in clean if text[a:b].strip()]
        if inside:
            a, b = inside[0][0], inside[-1][1]
            a += len(text[a:b]) - len(text[a:b].lstrip())
            b -= len(text[a:b]) - len(text[a:b].rstrip())
        else:
            a = b = at
        parts.append((value, (a, b)))
        clean = []

    while True:
        found = _TOKEN.search(text, pos)
        if found is None:
            break
        at, mark = found.start(), found.group()
        if mark == "!":
            clean.append((begin, at))
            end = text.find("\n", at)
            pos = begin = len(text) if end < 0 else end + 1
            continue
        close(at)
        if first is None:
            first = parts[0][1][0]
        pos = begin = at + 1
        if mark == ";":
            kind, *rest = parts
            if not kind[0]:
                raise ValueError(f"line {text.count(chr(10), 0, at) + 1}: an object without a type")
            row, counted = row + text.count("\n", counted, first), first
            out.append(Item(kind[0], [v for v, _ in rest], [s for _, s in rest], first, at + 1, row))
            parts, first = [], None
    clean.append((begin, len(text)))
    rest = " ".join(text[a:b].strip() for a, b in clean).strip()
    if parts or rest:
        line = text.count("\n", 0, first if first is not None else len(text.rstrip())) + 1
        raise ValueError(f"line {line}: the object {(parts[0][0] if parts else rest)[:60]!r} has no semicolon at its end")
    return out


def fingerprint(items: Iterable[Item]) -> str:
    """Equal for two texts with the same objects, whatever their comments, spaces, case of the types and trailing blanks."""
    rows = []
    for item in items:
        fields = list(item.fields)
        while fields and fields[-1] == "":
            fields.pop()
        rows.append([item.kind.casefold(), *fields])
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode("utf-8")).hexdigest()


# --- schema ----------------------------------------------------------------------------------------
class Schema:
    def __init__(self, path: Path):
        raw = path.read_bytes()
        self.sha256 = hashlib.sha256(raw).hexdigest()
        doc = json.loads(raw)
        self.objects: dict[str, dict] = doc["properties"]
        self.required: list[str] = doc.get("required", [])
        self.names = {name.casefold(): name for name in self.objects}

    @property
    def version(self) -> str:
        return str(self.props("Version")["version_identifier"].get("default"))

    def name(self, kind: str) -> str | None:
        return self.names.get(kind.casefold())

    def body(self, kind: str) -> dict:
        return next(iter(self.objects[self.name(kind)]["patternProperties"].values()))

    def props(self, kind: str) -> dict[str, dict]:
        return self.body(kind).get("properties", {})

    def field_at(self, kind: str, index: int) -> tuple[str, dict, int | None] | None:
        """(field key, its schema, repeat number) for a position after the type. None: the object has no such field."""
        spec = self.objects[self.name(kind)]
        idd = spec["legacy_idd"]
        fixed = idd["fields"]
        if index < len(fixed):
            key = fixed[index]
            if key == "name" and "name" in spec and key not in self.props(kind):
                return key, spec["name"], None
            return key, self.props(kind).get(key, {}), None
        repeat = idd.get("extensibles")
        if not repeat:
            return None
        group, offset = divmod(index - len(fixed), len(repeat))
        items = self.props(kind)[idd["extension"]]["items"]["properties"]
        return repeat[offset], items.get(repeat[offset], {}), group

    def index_of(self, kind: str, key: str) -> int:
        return self.objects[self.name(kind)]["legacy_idd"]["fields"].index(key)

    def label(self, kind: str, key: str) -> str:
        return self.objects[self.name(kind)]["legacy_idd"]["field_info"].get(key, {}).get("field_name", key)


@lru_cache(maxsize=2)
def _load(path: str, _stamp: float) -> Schema:
    return Schema(Path(path))


def schema(root: Path) -> Schema | None:
    """The schema of this EnergyPlus, or None when it is not installed with one."""
    path = root / "Energy+.schema.epJSON"
    return _load(str(path), path.stat().st_mtime) if path.is_file() else None


# --- values ----------------------------------------------------------------------------------------
def number(text: str) -> float | None:
    return float(re.sub("[dD]", "e", text)) if NUMBER.fullmatch(text) else None


def variants(spec: dict) -> list[dict]:
    return spec.get("anyOf") or [spec]


def is_numeric(spec: dict) -> bool:
    return any(v.get("type") in ("number", "integer") for v in variants(spec))


def convert(text: str, spec: dict) -> Any:
    """The epJSON value of a field."""
    if is_numeric(spec) and (n := number(text)) is not None:
        return int(n) if n == int(n) and "." not in text and "e" not in text.lower() else n
    for choice in (c for v in variants(spec) for c in v.get("enum", ())):
        if isinstance(choice, str) and choice.casefold() == text.casefold():
            return choice
    return text


def to_epjson(items: Iterable[Item], sch: Schema) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for item in items:
        kind = sch.name(item.kind)
        if kind is None:
            raise ValueError(f"line {item.line}: unknown object {item.kind}")
        spec, body, name = sch.objects[kind], {}, None
        extension = spec["legacy_idd"].get("extension")
        for i, text in enumerate(item.fields):
            place = sch.field_at(kind, i)
            if place is None:
                raise ValueError(f"line {item.line}: {kind} has more fields than EnergyPlus knows")
            key, fs, group = place
            if group is None and key == "name" and "name" in spec and i == 0:
                name = text
            elif text == "" and group is None:
                continue
            elif group is None:
                body[key] = convert(text, fs)
            else:
                rows = body.setdefault(extension, [])
                while len(rows) <= group:
                    rows.append({})
                if text != "":
                    rows[group][key] = convert(text, fs)
        for rows in [body.get(extension)] if extension else []:
            while rows and not rows[-1]:
                rows.pop()
        group_of = out.setdefault(kind, {})
        group_of[name if name else f"{kind} {len(group_of) + 1}"] = body
    return out


def render(kind: str, fields: Iterable[Any]) -> str:
    return ",\n  ".join([kind, *("" if v is None else str(v) for v in fields)]) + ";\n"


def from_epjson(doc: dict, sch: Schema) -> str:
    """IDF text of an epJSON document. Keys that EnergyPlus does not know are refused, not dropped."""
    if not isinstance(doc, dict) or not all(isinstance(v, dict) for v in doc.values()):
        raise ValueError("epJSON must be an object of objects")
    out = []
    order = sorted(doc, key=lambda k: (k.casefold() != "version", list(doc).index(k)))
    for given in order:
        kind = sch.name(given)
        if kind is None:
            raise ValueError(f"unknown object {given}")
        spec, idd = sch.objects[kind], sch.objects[kind]["legacy_idd"]
        extension = idd.get("extension")
        for name, body in doc[given].items():
            unknown = set(body) - set(idd["fields"]) - {extension, "idf_order", "idf_max_fields", "idf_max_extensible_fields"}
            if unknown:
                raise ValueError(f"{kind} {name}: unknown fields {', '.join(sorted(unknown))}")
            fields = [name if key == "name" and "name" in spec and key not in body else body.get(key) for key in idd["fields"]]
            for row in body.get(extension, []) if extension else []:
                extra = set(row) - set(idd["extensibles"])
                if extra:
                    raise ValueError(f"{kind} {name}: unknown fields {', '.join(sorted(extra))}")
                fields += [row.get(key) for key in idd["extensibles"]]
            while fields and fields[-1] is None:
                fields.pop()
            for value in fields:
                if isinstance(value, float) and not math.isfinite(value) or isinstance(value, str) and re.search(r"[,;!\n]", value):
                    raise ValueError(f"{kind} {name}: the value {value!r} can not be written in an IDF")
            out.append(render(kind, fields))
    return "\n".join(out)


# --- model -----------------------------------------------------------------------------------------
@lru_cache(maxsize=4)
def _read(text: str) -> tuple[tuple[Item, ...], dict[str, tuple[Item, ...]]]:
    """The objects of a text and the same by kind. One answer reads a text many times. Nobody changes an Item."""
    items, kinds = tuple(parse(text)), {}
    for item in items:
        kinds.setdefault(item.kind.casefold(), []).append(item)
    return items, {k: tuple(v) for k, v in kinds.items()}


@dataclass
class Model:
    """A text with its objects. Changes give a new Model; the old one stays valid."""
    text: str
    sch: Schema | None = None
    items: list[Item] = field(default_factory=list)

    def __post_init__(self):
        items, self._kinds = _read(self.text)
        self.items = list(items)

    def all(self, *kinds: str) -> Iterator[Item]:
        found = [self._kinds.get(k, ()) for k in {k.casefold() for k in kinds}]
        return iter(found[0] if len(found) == 1 else sorted((i for part in found for i in part), key=lambda i: i.start))

    def one(self, kind: str, name: str | None = None) -> Item | None:
        for item in self.all(kind):
            if name is None or item.get(0).casefold() == name.casefold():
                return item
        return None

    def value(self, item: Item, key: str, default: str = "") -> str:
        return item.get(self.sch.index_of(item.kind, key), default)

    def row(self, item: Item) -> dict[str, str]:
        """Fixed fields by key; repeated ones as a list under the name of their group."""
        idd = self.sch.objects[self.sch.name(item.kind)]["legacy_idd"]
        fixed, repeat = idd["fields"], idd.get("extensibles") or []
        out: dict[str, Any] = {key: item.get(i) for i, key in enumerate(fixed)}
        if repeat:
            rest = item.fields[len(fixed):]
            out[idd["extension"]] = [dict(zip(repeat, rest[i:i + len(repeat)])) for i in range(0, len(rest), len(repeat))]
        return out

    def splice(self, start: int, end: int, new: str) -> "Model":
        return Model(self.text[:start] + new + self.text[end:], self.sch)

    def set(self, item: Item, index: int, value: Any) -> "Model":
        value = str(value)
        if re.search(r"[,;!\n]", value):
            raise ValueError(f"{value!r} can not be written in an IDF field")
        if index < len(item.fields):
            return self.splice(*item.spans[index], value)
        blank = ", " * (index - len(item.fields) + 1)
        return self.splice(item.end - 1, item.end - 1, blank + value)

    def append(self, kind: str, fields: Iterable[Any]) -> "Model":
        return Model(self.text.rstrip("\n") + "\n\n" + render(kind, fields), self.sch)

    def without(self, *kinds: str) -> "Model":
        text = self.text
        for item in reversed(list(self.all(*kinds))):
            text = text[:item.start] + text[item.end:]
        return Model(text, self.sch)
