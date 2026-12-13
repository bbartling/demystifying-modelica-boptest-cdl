r"""Lesson 5: BOPTEST black-box REST placeholder + client stub.

Exits 0 with SKIP when BOPTEST_URL is unset (CI and machines without a server).
On Windows (PowerShell):

  $env:BOPTEST_URL = "http://127.0.0.1:80"
  .\.venv\Scripts\python.exe labs\tutorial05\run_all.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from client import ENV_URL, server_url

ROOT = Path(__file__).resolve().parent
readme = ROOT / "README.md"

if not readme.is_file():
    raise SystemExit("FAIL: Lesson 5 README.md is missing")
text = readme.read_text(encoding="utf-8")
if "BOPTEST" not in text:
    raise SystemExit("FAIL: Lesson 5 README should describe BOPTEST")

print("PASS: Lesson 5 README present (BOPTEST black-box REST)")
base = server_url()
if not base:
    print(f"SKIP: no {ENV_URL} set — client stub not run against a live server")
    print("PASS: Lesson 5 complete (placeholder / skip)")
    raise SystemExit(0)

print(f"BOPTEST_URL={base}")
completed = subprocess.run([sys.executable, str(ROOT / "client.py")], cwd=ROOT)
if completed.returncode != 0:
    raise SystemExit(completed.returncode)
print("PASS: Lesson 5 complete")
