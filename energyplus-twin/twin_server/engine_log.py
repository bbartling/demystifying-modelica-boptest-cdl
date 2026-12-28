"""Messages of EnergyPlus (eplusout.err) as data."""
from __future__ import annotations

import re
from typing import Any

_LINE = re.compile(r"\s*\*\*\s*(Warning|Severe|Fatal|~~~)\s*\*\*\s?(.*)")
QUIET = ("No reporting elements have been requested",)  # values are read through the API instead


def engine_log(text: str, limit: int = 40) -> dict[str, Any] | None:
    """Counts and the first messages. None without a log."""
    if not text:
        return None
    messages: list[dict[str, str]] = []
    for line in text.splitlines():
        if found := _LINE.match(line):
            kind, words = found.groups()
            if kind == "~~~" and messages:
                messages[-1]["message"] += " " + words.strip(". ")
            elif kind != "~~~":
                messages.append({"severity": kind.casefold(), "message": words.strip()})
    messages = [m for m in messages if not m["message"].startswith(QUIET)]
    count = {k: sum(m["severity"] == k for m in messages) for k in ("warning", "severe", "fatal")}
    messages.sort(key=lambda m: ("fatal", "severe", "warning").index(m["severity"]))
    return {**count, "messages": [{**m, "message": m["message"][:600]} for m in messages[:limit]]}
