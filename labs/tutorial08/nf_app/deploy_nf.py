"""Deploy the tiny Lesson 8 CDL FPT demo app to a Normal Framework 3.10.x console.

Usage (no hardcoded secrets — pass via environment or flags):
  NF_URL=http://127.0.0.1:8090 python labs/tutorial08/nf_app/deploy_nf.py --test
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent


def api_call(base_url: str, method: str, path: str, body=None, token: str = "", basic: str = ""):
    url = base_url.rstrip("/") + path
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    elif basic:
        headers["Authorization"] = "Basic " + base64.b64encode(basic.encode()).decode()
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw.strip() else {}


def deploy(base_url: str, token: str = "", basic: str = "", run_test: bool = False) -> dict:
    manifest = json.loads((HERE / "app.json").read_text(encoding="utf-8"))
    app_id = manifest["id"]
    apps = api_call(base_url, "GET", "/api/v1/apps", token=token, basic=basic).get("applications", [])
    existing = next((a for a in apps if a.get("id") == app_id), None)

    if not existing:
        spec = {
            "id": app_id,
            "name": manifest["name"],
            "description": manifest["description"],
            "runtime": manifest["runtime"],
            "auth": manifest["auth"],
        }
        api_call(base_url, "POST", "/api/v1/apps", spec, token=token, basic=basic)
        for _ in range(30):
            apps = api_call(base_url, "GET", "/api/v1/apps", token=token, basic=basic).get("applications", [])
            if any(a.get("id") == app_id and a.get("status") == "STATUS_INSTALLED" for a in apps):
                break
            time.sleep(2)
    else:
        api_call(
            base_url,
            "PATCH",
            f"/api/v1/apps/{app_id}",
            {"id": app_id, "auth": manifest["auth"], "updateMask": ["auth"]},
            token=token,
            basic=basic,
        )

    for nf_path, rel in manifest["files"].items():
        raw = (HERE / rel).read_bytes()
        b64 = base64.b64encode(raw).decode("ascii")
        api_call(base_url, "POST", f"/api/v1/apps/{app_id}/files{nf_path}", b64, token=token, basic=basic)

    for hook in manifest["hooks"]:
        api_call(base_url, "POST", f"/api/v1/apps/{app_id}/hooks", hook, token=token, basic=basic)

    api_call(base_url, "PATCH", f"/api/v1/apps/{app_id}/restart", {}, token=token, basic=basic)
    out = {"app_id": app_id, "deployed": True, "url": base_url.rstrip("/")}

    if run_test:
        time.sleep(1)
        hook_id = manifest["hooks"][0]["id"]
        trig = api_call(
            base_url,
            "POST",
            f"/api/v1/apps/{app_id}/hooks/{hook_id}",
            {"mode": "heat", "elapsed": "3600", "zone_temp_c": "20"},
            token=token,
            basic=basic,
        )
        time.sleep(2)
        runs = api_call(
            base_url,
            "GET",
            f"/api/v1/apps/{app_id}/hooks/{hook_id}/runs?page_size=1&include_results=true",
            token=token,
            basic=basic,
        )
        out["trigger"] = trig
        out["latest_run"] = (runs.get("runs") or [None])[0]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default=os.environ.get("NF_URL", "http://127.0.0.1:8090"))
    ap.add_argument("--test", action="store_true", help="Trigger one heat-mode test run after deploy")
    args = ap.parse_args()
    token = os.environ.get("NF_TOKEN", "")
    user, pw = os.environ.get("NF_USER", ""), os.environ.get("NF_PASS", "")
    basic = f"{user}:{pw}" if user and pw else ""
    result = deploy(args.url, token=token, basic=basic, run_test=args.test)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
