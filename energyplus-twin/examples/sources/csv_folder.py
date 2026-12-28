"""A folder of CSV files that grows, read only.

Each file starts with the line `point,event,receipt,value,quality,revision` (receipt, quality and revision may be empty or left out).
Files are written one after another in the order of their names, and only the newest one grows. A line is read when it is complete.
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Mapping

from twin_server import inbox


class CsvFolderSource:
    def __init__(self, folder: Path, header: Mapping[str, Any], max_line: int = 10_000):
        self.header, self._folder, self._max_line = dict(header), Path(folder), max_line

    def poll(self, after_cursor: Any, limit: int) -> dict[str, Any]:
        names = sorted(p.name for p in self._folder.glob("*.csv"))
        name, offset = str(after_cursor).rsplit("|", 1) if after_cursor is not None else (names[0] if names else "", "0")
        offset, rows = int(offset), []
        if after_cursor is not None and (name not in names or (self._folder / name).stat().st_size < offset):
            raise inbox.CursorLost(f"{name} is gone or shorter than before")
        while name:
            with (self._folder / name).open("rb") as f:
                head = f.readline(self._max_line)
                if head.endswith(b"\n"):
                    columns = next(csv.reader([head.decode("utf-8-sig")]))
                    offset = max(offset, len(head))
                    f.seek(offset)
                    while len(rows) < limit:
                        line = f.readline(self._max_line)
                        if not line.endswith(b"\n"):
                            if len(line) >= self._max_line:
                                raise inbox.SourceFailed(f"{name} has a line of more than {self._max_line} bytes")
                            break
                        offset += len(line)
                        if line.strip():
                            rows.append(self._row(columns, line))
            following = next((n for n in names if n > name), None)
            if len(rows) >= limit or following is None:
                break
            name, offset = following, 0
        more = bool(name) and len(rows) >= limit
        return {"readings": rows, "cursor": f"{name}|{offset}" if name else None, "more": more, "source_time": None}

    @staticmethod
    def _row(columns: list[str], line: bytes) -> dict[str, Any]:
        cells = next(csv.reader([line.decode("utf-8", "replace")]))
        row: dict[str, Any] = {k: v for k, v in zip(columns, cells) if v != ""}
        row.setdefault("value", None)
        for key, kind in (("value", float), ("revision", int)):
            if row.get(key) is not None:
                try:
                    row[key] = kind(row[key])
                except ValueError:
                    pass  # kept as text, so that it is seen to be no number
        return row
