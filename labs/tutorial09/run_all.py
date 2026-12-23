"""Lesson 9 runner: BOPTEST baseline vs CDL thermostat, only when a BOPTEST service is reachable.

Without BOPTEST (for example in CI) it checks the lesson files and reports SKIP with exit code 0.
Set BOPTEST_URL (default http://127.0.0.1:5000) to point at the Docker service.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from boptest_client import BoptestClient, BoptestError

REQUIRED = ["README.md", "boptest_client.py", "cdl_thermostat.py", "heat_pump_case.py", "simulate.py",
            "flask_app.py", "boptest_bar.js", "docker-compose.yml"]


def mark(status: str) -> None:
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / "runner_status.txt").write_text(status + "\n", encoding="utf-8")


def main() -> int:
    missing = [name for name in REQUIRED if not (HERE / name).is_file()]
    if missing:
        print(f"FAIL: Lesson 9 files missing: {missing}")
        return 1
    url = os.environ.get("BOPTEST_URL", "http://127.0.0.1:5000")
    try:
        version = BoptestClient(url, timeout=5).version()
    except BoptestError as exc:
        print(f"SKIP: Lesson 9 files present; no BOPTEST service at {url} ({exc}).")
        print("Start it with labs/tutorial09/docker-compose.yml, then rerun, or run simulate.py / flask_app.py.")
        mark("SKIP")
        return 0
    print(f"Lesson 9: BOPTEST {version} at {url}", flush=True)
    mark("RUNNING")
    code = subprocess.run([sys.executable, str(HERE / "simulate.py"), "--url", url, "--plot"], cwd=HERE).returncode
    mark("PASS" if code == 0 else "FAIL")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
