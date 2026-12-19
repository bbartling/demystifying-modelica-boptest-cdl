"""Row parsing helpers shared by SQL merge, plots, and validation."""
from __future__ import annotations

import math


class CosimCheckError(RuntimeError):
    """A co-simulation table failed a check. The message says which one."""


def _fnum(row, key):
    raw = row.get(key, "")
    if raw is None or raw == "":
        raise CosimCheckError(f"Missing {key}")
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise CosimCheckError(f"{key} is not a number: {raw!r}") from exc
    if not math.isfinite(value):
        raise CosimCheckError(f"{key} is not finite")
    return value


def _flag(row, key):
    raw = str(row.get(key, "")).strip()
    if raw in ("1", "1.0", "True", "true"):
        return True
    if raw in ("0", "0.0", "False", "false"):
        return False
    raise CosimCheckError(f"{key} command is not 0 or 1: {raw!r}")