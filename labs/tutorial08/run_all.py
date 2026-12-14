"""Lesson 8: BOPTEST placeholder — documentation only until a client lab is added."""
from __future__ import annotations

from pathlib import Path

readme = Path(__file__).resolve().parent / "README.md"
if not readme.is_file():
    raise SystemExit("FAIL: Lesson 8 README.md is missing")
text = readme.read_text(encoding="utf-8")
if "BOPTEST" not in text:
    raise SystemExit("FAIL: Lesson 8 README should describe BOPTEST")
print("SKIP: Lesson 8 (BOPTEST) is a placeholder — no client or server code in this repository yet.")
print("See labs/tutorial08/README.md for how BOPTEST will extend the CDL pipeline later.")