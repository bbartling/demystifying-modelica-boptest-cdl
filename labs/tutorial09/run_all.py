"""Lesson 9: BOPTEST + nf-boptest-sdk final placeholder — documentation only until added."""
from __future__ import annotations

from pathlib import Path

readme = Path(__file__).resolve().parent / "README.md"
if not readme.is_file():
    raise SystemExit("FAIL: Lesson 9 README.md is missing")
text = readme.read_text(encoding="utf-8")
if "BOPTEST" not in text:
    raise SystemExit("FAIL: Lesson 9 README should describe BOPTEST")
print("SKIP: Lesson 9 (BOPTEST + nf-boptest-sdk) is a placeholder — no client or server code in this repository yet.")
print("See labs/tutorial09/README.md for how BOPTEST and nf-boptest-sdk will cap the CDL pipeline.")
