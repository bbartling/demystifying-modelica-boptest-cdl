"""Lesson 9: future custom CDL for functional performance testing — README only."""
from __future__ import annotations

from pathlib import Path

readme = Path(__file__).resolve().parent / "README.md"
if not readme.is_file():
    raise SystemExit("FAIL: Lesson 9 README.md is missing")
if "functional" not in readme.read_text(encoding="utf-8").lower():
    raise SystemExit("FAIL: Lesson 9 README should describe functional testing direction")
print("SKIP: Lesson 9 is a roadmap placeholder — no lab code yet.")
print("See labs/tutorial09/README.md")