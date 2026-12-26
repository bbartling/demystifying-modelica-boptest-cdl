#!/usr/bin/env python3
"""Lesson 14: smoke the root EnergyPlus twin when Docker is up; otherwise SKIP."""
from __future__ import annotations

import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SMOKE = REPO / "energyplus-twin" / "examples" / "smoke.py"
URL = "http://127.0.0.1:5010"


def main() -> int:
    try:
        with urllib.request.urlopen(URL + "/health", timeout=2) as resp:
            if resp.status != 200:
                print("SKIP: twin health not ok")
                return 0
    except (OSError, urllib.error.URLError):
        print("SKIP: start docker compose -f energyplus-twin/docker-compose.yml up --build")
        return 0
    return subprocess.run([sys.executable, str(SMOKE), URL], check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())