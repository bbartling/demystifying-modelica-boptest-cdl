"""Repo-relative paths for generated Lesson 4 artifacts.

Generated tracked files (normal_hook.js) and gitignored results must not embed
machine-absolute paths, or every Windows/Linux run dirties git.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]  # demystifying-modelica-boptest-cdl/
GRAPH_REL = "labs/tutorial04/results/HeatingThermostat.graph.jsonl"


def repo_relative(path: Path | str, fallback: str = GRAPH_REL) -> str:
    """Return path relative to the repo root with forward slashes.

    If path is outside the repo (or cannot be resolved), return fallback.
    """
    try:
        resolved = Path(path).resolve()
        rel = resolved.relative_to(REPO.resolve())
        return rel.as_posix()
    except (ValueError, OSError):
        return fallback.replace("\\", "/")
