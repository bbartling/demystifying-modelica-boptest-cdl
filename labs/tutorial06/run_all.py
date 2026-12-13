r"""Lesson 6: Alfalfa EnergyPlus server stub (compare with Lesson 5 BOPTEST).

Exits 0 with SKIP when ALFALFA_URL is unset.

  $env:ALFALFA_URL = "http://127.0.0.1:8000"
  .\.venv\Scripts\python.exe labs\tutorial06\run_all.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from client import ENV_URL, server_url

ROOT = Path(__file__).resolve().parent
readme = ROOT / "README.md"

if not readme.is_file():
    raise SystemExit("FAIL: Lesson 6 README.md is missing")
text = readme.read_text(encoding="utf-8")
if "Alfalfa" not in text:
    raise SystemExit("FAIL: Lesson 6 README should describe Alfalfa")

print("PASS: Lesson 6 README present (Alfalfa EnergyPlus REST)")
base = server_url()
if not base:
    print(f"SKIP: no {ENV_URL} set — client stub not run against a live server")
    print("PASS: Lesson 6 complete (placeholder / skip)")
    raise SystemExit(0)

print(f"ALFALFA_URL={base}")
completed = subprocess.run([sys.executable, str(ROOT / "client.py")], cwd=ROOT)
if completed.returncode != 0:
    raise SystemExit(completed.returncode)
print("PASS: Lesson 6 complete")
