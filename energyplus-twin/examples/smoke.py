"""Check a running twin server: health, pages, Guideline 14 and one fast day. Standard library only.

  python energyplus-twin/examples/smoke.py http://127.0.0.1:5010
"""
import json
import sys
import time
import urllib.error
import urllib.request


def call(url: str, body: dict | None = None) -> bytes:
    data = None if body is None else json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data, {"Content-Type": "application/json"}), timeout=30) as r:
        return r.read()


def main() -> int:
    base = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5010").rstrip("/")
    for attempt in range(30):
        try:
            health = json.loads(call(base + "/health"))
            break
        except (OSError, urllib.error.URLError):
            time.sleep(1)
    else:
        print("FAIL: no answer from", base)
        return 1
    print("health", health)
    for page in ("/", "/docs", "/viewer/"):
        print(page, len(call(base + page)), "bytes")
    scores = json.loads(call(base + "/api/calibration/guideline14"))["monthly"]
    print("Guideline 14 monthly", scores)
    began = time.perf_counter()
    run = json.loads(call(base + "/api/runs", {"clock_mode": "batch", "step_seconds": 60, "duration_s": 86400,
                                               "config": {"start_at": "01-15", "steps_per_second": 120}}))["run_id"]
    while not (doc := json.loads(call(f"{base}/api/runs/{run}")))["finished"] and doc["status"] != "failed" and time.perf_counter() - began < 120:
        time.sleep(0.05)
    print(f"fast day: {doc['step_index']} steps in {time.perf_counter() - began:.2f} s, EnergyPlus {doc['step_ms']} ms a step")
    ok = health["ok"] and scores["pass"] and doc["step_index"] == 1440
    print("PASS" if ok else f"FAIL: {doc['error_text']}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
