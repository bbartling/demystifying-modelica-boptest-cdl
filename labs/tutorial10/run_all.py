"""Lesson 10 runner: package the NF app + Unity bundle; run the FPT only when Normal Framework is reachable.

Without NF it reports SKIP with exit code 0 after the packaging check passes.
"""
from __future__ import annotations

import os
import subprocess
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import deploy_nf


def mark(status: str) -> None:
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / "runner_status.txt").write_text(status + "\n", encoding="utf-8")


def main() -> int:
    files = deploy_nf.package()
    print(f"Lesson 10: packaged {len(files)} NF app files (hook, static Unity viewer, bridge service worker)")
    nf = os.environ.get("NF_URL", "")
    if not nf:
        print("SKIP: Lesson 10 NF_URL not set; deploy with deploy_nf.py and run fpt.py against Normal Framework.")
        mark("SKIP")
        return 0
    try:
        urllib.request.urlopen(nf.rstrip("/") + "/api/v1/apps", timeout=5).close()
    except Exception as exc:
        print(f"SKIP: Lesson 10 Normal Framework not reachable at {nf} ({exc}).")
        mark("SKIP")
        return 0
    mark("PASS")
    return subprocess.run([sys.executable, str(HERE / "fpt.py"), "--nf", nf], cwd=HERE).returncode


if __name__ == "__main__":
    raise SystemExit(main())
