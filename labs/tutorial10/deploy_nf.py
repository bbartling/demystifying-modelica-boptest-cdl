"""Package and deploy the Lesson 10 boptest-twin app to Normal Framework, which then serves the Unity viewer.

  python deploy_nf.py --package-only          # build results/nf_app/ (hook + static Unity bundle), no NF needed
  NF_URL=http://<bosspi>:8090 python deploy_nf.py

Normal Framework serves an app's static/ folder at /api/v1/apps/static/<app-id>/ on the console origin.
Credentials come from NF_TOKEN or NF_USER / NF_PASS; nothing is stored in the repository.
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import os
import shutil
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP_DIR = HERE / "nf_app"
WEBGL = HERE.parent / "tutorial05" / "webgl"
OUT = HERE / "results" / "nf_app"
# The bridge must run before the inline script that starts loading webgl.loader.js, so it goes in <head>, not deferred.
HEAD_INJECT = '<script src="twin_points.js"></script>\n<script src="unity_bridge.js"></script>\n</head>'
INJECT = '<script src="twin_bar.js" defer></script>\n</body>'
FRAMEWORK_GZ = 'frameworkUrl: buildUrl + "/webgl.framework.js.gz"'
REVISION_LINE = "const HOOK_REVISION = 'source';"


def hook_revision(source: str) -> str:
    """SHA-256 of the tracked hook, with LF line ends so that Windows and Linux agree."""
    return hashlib.sha256(source.replace("\r\n", "\n").encode("utf-8")).hexdigest()[:12]


def package(out: Path = OUT) -> list[Path]:
    """Copy the hook, the control scripts and the Lesson 5 prebuilt WebGL viewer into one NF app folder."""
    if not (WEBGL / "index.html").is_file():
        raise SystemExit(f"FAIL: Lesson 5 viewer missing at {WEBGL}")
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(APP_DIR / "hooks", out / "hooks")
    shutil.copytree(WEBGL, out / "static")
    hook = out / "hooks" / "boptest_twin.js"
    source = hook.read_text(encoding="utf-8")
    if source.count(REVISION_LINE) != 1:
        raise SystemExit("FAIL: boptest_twin.js has no revision line to stamp")
    hook.write_text(source.replace(REVISION_LINE, f"const HOOK_REVISION = 'sha256:{hook_revision(source)}';"),
                    encoding="utf-8", newline="\n")
    for name in ("twin_points.js", "twin_bar.js", "unity_bridge.js"):
        shutil.copy2(APP_DIR / "static" / name, out / "static" / name)
    # The loader adds the framework with <script src=frameworkUrl>, which never goes through window.fetch,
    # so the in-page bridge cannot decompress it. Ship it uncompressed; .wasm.gz and .data.gz stay compressed
    # because the loader and framework fetch them, and the bridge decompresses those responses.
    framework_gz = out / "static" / "Build" / "webgl.framework.js.gz"
    framework_gz.with_suffix("").write_bytes(gzip.decompress(framework_gz.read_bytes()))
    framework_gz.unlink()
    index = out / "static" / "index.html"
    html = (WEBGL / "index.html").read_text(encoding="utf-8")
    if html.count(FRAMEWORK_GZ) != 1:
        raise SystemExit(f"FAIL: Lesson 5 index.html does not set {FRAMEWORK_GZ} exactly once")
    html = html.replace(FRAMEWORK_GZ, 'frameworkUrl: buildUrl + "/webgl.framework.js"')
    if "</head>" not in html:
        raise SystemExit("FAIL: Lesson 5 index.html has no </head> for the bridge scripts")
    index.write_text(html.replace("</head>", HEAD_INJECT, 1).replace("</body>", INJECT, 1), encoding="utf-8")
    shutil.copy2(APP_DIR / "app.json", out / "app.json")
    return sorted(p for p in out.rglob("*") if p.is_file())


def api(base: str, method: str, path: str, body=None, token: str = "", basic: str = ""):
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    if token:
        headers["Authorization"] = "Bearer " + token
    elif basic:
        headers["Authorization"] = "Basic " + base64.b64encode(basic.encode()).decode()
    req = urllib.request.Request(base.rstrip("/") + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=120) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw.strip() else {}


def deploy(base: str, token: str = "", basic: str = "") -> dict:
    files = package()
    manifest = json.loads((OUT / "app.json").read_text(encoding="utf-8"))
    app_id = manifest["id"]
    call = lambda m, p, b=None: api(base, m, p, b, token, basic)
    apps = call("GET", "/api/v1/apps").get("applications", [])
    if not any(a.get("id") == app_id for a in apps):
        call("POST", "/api/v1/apps", {k: manifest[k] for k in ("id", "name", "description", "runtime", "auth")})
        for _ in range(30):
            apps = call("GET", "/api/v1/apps").get("applications", [])
            if any(a.get("id") == app_id and a.get("status") == "STATUS_INSTALLED" for a in apps):
                break
            time.sleep(2)
    uploaded = 0
    for path in files:
        rel = path.relative_to(OUT).as_posix()
        if rel == "app.json":
            continue
        body = base64.b64encode(path.read_bytes()).decode("ascii")
        call("POST", f"/api/v1/apps/{app_id}/files/{rel}", body)
        uploaded += 1
    for hook in manifest["hooks"]:
        call("POST", f"/api/v1/apps/{app_id}/hooks", hook)
    call("PATCH", f"/api/v1/apps/{app_id}/restart", {})
    return {"app_id": app_id, "files_uploaded": uploaded,
            "viewer": f"{base.rstrip('/')}/api/v1/apps/static/{app_id}/index.html"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=os.environ.get("NF_URL", "http://127.0.0.1:8090"))
    ap.add_argument("--package-only", action="store_true")
    args = ap.parse_args()
    if args.package_only:
        files = package()
        size = sum(p.stat().st_size for p in files)
        print(f"PASS: packaged {len(files)} files ({size / 1e6:.1f} MB) into {OUT}")
        return 0
    user, pw = os.environ.get("NF_USER", ""), os.environ.get("NF_PASS", "")
    print(json.dumps(deploy(args.url, os.environ.get("NF_TOKEN", ""), f"{user}:{pw}" if user and pw else ""), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
