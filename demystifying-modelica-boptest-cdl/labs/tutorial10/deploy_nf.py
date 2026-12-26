"""Package and deploy the EnergyPlus twin app to Normal Framework (app id energyplus-twin, React viewer + eplus-twin hook).

  python deploy_nf.py --package-only          # build results/nf_app/ (hook + viewer), no NF needed
  NF_URL=http://<edge>:8090 python deploy_nf.py --twin http://<twin-host>:5010 --zone-temp ai.12
  python deploy_nf.py --package-only --engine legacy-boptest   # Lesson 10 BOPTEST + Unity package for teaching

The EnergyPlus settings are kept in static/twin_config.json on Normal Framework and stay at the next deploy.

Normal Framework serves an app's static/ folder at /api/v1/apps/static/<app-id>/ on the console origin.
Credentials come from NF_TOKEN or NF_USER / NF_PASS; nothing is stored in the repository.

A redeploy first stops the simulation of the running hooks, then uploads only the files that changed. Short
Normal Framework errors are retried, every uploaded static file is checked by size, and files that an earlier
version left behind are deleted.
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent.parent
APP_DIR = HERE / "nf_app"
WEBGL = HERE.parent / "tutorial05" / "webgl"
TWIN = REPO / "energyplus-twin" / "viewer"
SHARED_UI = HERE.parent / "tutorial09" / "twin_ui.js"  # overlay on the legacy Unity viewer only
UNITY_DIR = "unity"  # static/unity/ — Lesson 5 WebGL + twin_ui + bridge (learning path)
OUT = HERE / "results" / "nf_app"
# The bridge must run before the inline script that starts loading webgl.loader.js, so it goes in <head>, not deferred.
# {v} is a hash of the three scripts, so a browser never keeps an older one after a redeploy.
PAGE_SCRIPTS = ("twin_ui.js", "twin_points.js", "unity_bridge.js", "twin_bar.js")
HEAD_INJECT = '<script src="twin_points.js?v={v}"></script>\n<script src="unity_bridge.js?v={v}"></script>\n</head>'
INJECT = '<script src="twin_ui.js?v={v}" defer></script>\n<script src="twin_bar.js?v={v}" defer></script>\n</body>'
MANIFEST = "static/deployed_files.json"  # file -> sha256 of the version on Normal Framework, written last
# Files of the first Lesson 10 releases, which kept no list.
LEFTOVERS = (
    "static/Build/webgl.framework.js.gz",
    "static/unity_bridge_sw.js",
    "static/twin_ui.js",
    "static/twin_bar.js",
    "static/twin_points.js",
    "static/unity_bridge.js",
    "static/Build/webgl.framework.js",
    "static/Build/webgl.wasm.gz",
    "static/Build/webgl.data.gz",
    "static/Build/webgl.loader.js",
)
RETRIES = 3
RETRY_S = 2.0
FRAMEWORK_GZ = 'frameworkUrl: buildUrl + "/webgl.framework.js.gz"'
# Unity asks the framework for the page address and refuses its own web requests when that is plain http on anything
# but localhost ("Insecure connection not allowed", player setting insecureHttpOption). See unityUrl in unity_bridge.js.
DOCUMENT_URL = "document.URL"
UNITY_URL = "TwinUnityUrl(document.URL)"
STREAMING = 'streamingAssetsUrl: "StreamingAssets"'
LEGACY_MANIFEST = APP_DIR / "app.legacy-boptest.json"
LEGACY_APP = "boptest-twin"
EPLUS_APP, BOPTEST_HOOK, TWIN_HOOK = "energyplus-twin", "boptest-twin", "eplus-twin"
EPLUS_APP_SLUG_MISTAKE = "energyplus-digital-twin"  # NF 3.10.9 derived this from the old display name
POINT_FLAGS = {"zoneTemp": "zone_temp", "ductTemp": "supply_air_temp", "heatRelay": "heat_call", "coolRelay": "cool_call"}  # flag -> id in energyplus-twin/bindings
CONFIG = "twin_config.json"  # settings of the EnergyPlus page, so that its plain address works
REVISION_LINE = "const HOOK_REVISION = 'source';"
CONTROLLER = REPO / "energyplus-twin" / "controller" / "thermostat_core.js"  # the one copy of the CDL thermostat
CONTROLLER_BEGIN, CONTROLLER_END = "// SHARED_CONTROLLER_BEGIN", "// SHARED_CONTROLLER_END"


def hook_revision(source: str) -> str:
    """SHA-256 of the tracked hook, with LF line ends so that Windows and Linux agree."""
    return hashlib.sha256(source.replace("\r\n", "\n").encode("utf-8")).hexdigest()[:12]


def script_version(unity_static: Path) -> str:
    """Hash of the control scripts of the Unity page, for the ?v= part of their addresses."""
    text = "".join((unity_static / name).read_text(encoding="utf-8") for name in PAGE_SCRIPTS)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def bundle_controller(hook: Path) -> None:
    """Put thermostat_core.js into the packaged hook in place of its require, so Normal Framework gets one self-contained file."""
    source = hook.read_text(encoding="utf-8").replace("\r\n", "\n")
    if source.count(CONTROLLER_BEGIN) != 1 or source.count(CONTROLLER_END) != 1:
        raise SystemExit("FAIL: eplus_twin.js has no shared controller markers")
    start, stop = source.index(CONTROLLER_BEGIN), source.index(CONTROLLER_END) + len(CONTROLLER_END)
    core = CONTROLLER.read_text(encoding="utf-8").replace("\r\n", "\n")
    bundled = (f"{CONTROLLER_BEGIN}: bundled from energyplus-twin/controller/thermostat_core.js by deploy_nf.py. Do not edit here.\n"
               "const {\n  BAND_K, MARGIN_K, LIMITS_C, MINUTES_TO_PROVE, POWER_ON_W, POWER_OFF_W, thermostat, commands, proveResponse,\n"
               "} = (function () {\n  const module = { exports: {} };\n" + core.rstrip("\n") + "\n  return module.exports;\n})();\n"
               + CONTROLLER_END)
    hook.write_text(source[:start] + bundled + source[stop:], encoding="utf-8", newline="\n")


def point_settings(old: dict, given: dict, bindings: dict | None = None) -> dict:
    """Settings of the page with every device point under "bindings". Later wins: earlier deploy, bindings file, flags.

    Files of earlier versions name zoneTemp, heatRelay and coolRelay at the top; they are moved into the list.
    An empty flag takes a point out.
    """
    rows = {POINT_FLAGS[k]: {"id": POINT_FLAGS[k], "real_point": v} for k, v in old.items() if k in POINT_FLAGS and v}
    if old.get("zoneTempUnit") and "zone_temp" in rows:
        rows["zone_temp"]["real_unit"] = old["zoneTempUnit"]
    for row in [*old.get("bindings", []), *(bindings or {}).get("bindings", [])]:
        if row.get("real_point"):
            rows[row["id"]] = {k: row[k] for k in ("id", "real_point", "real_unit") if row.get(k)}
    for flag, name in POINT_FLAGS.items():
        if given.get(flag):
            rows[name] = {"id": name, "real_point": given[flag]}
        elif flag in given:
            rows.pop(name, None)
    plain = {k: v for k, v in {**old, **given}.items() if k not in POINT_FLAGS and k not in ("bindings", "zoneTempUnit")}
    return {**plain, "bindings": list(rows.values())}


VIEWER_BUILD_INPUTS = ("index.html", "package.json", "package-lock.json", "vite.config.ts", "vite.embed.config.ts", "scripts/build.mjs")


def _viewer_source_mtime() -> float:
    """Newest mtime among viewer sources that affect dist/."""
    latest = 0.0
    for name in VIEWER_BUILD_INPUTS:
        path = TWIN / name
        if path.is_file():
            latest = max(latest, path.stat().st_mtime)
    for folder in ("src", "public"):
        root = TWIN / folder
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if path.is_file() and not path.name.startswith("."):
                latest = max(latest, path.stat().st_mtime)
    return latest


def twin_viewer_dist_stale(dist: Path | None = None) -> bool:
    """True when dist/index.html is missing or older than energyplus-twin/viewer sources."""
    dist = dist or (TWIN / "dist")
    built = dist / "index.html"
    if not built.is_file():
        return True
    return _viewer_source_mtime() > built.stat().st_mtime + 0.5


def ensure_twin_built() -> Path:
    """Build energyplus-twin/viewer when dist/ is missing or older than sources."""
    dist = TWIN / "dist"
    if not twin_viewer_dist_stale(dist):
        return dist
    stale = (dist / "index.html").is_file()
    node = shutil.which("node") or (shutil.which("node.exe") if os.name == "nt" else None)
    if not node:
        reason = "dist/ is older than viewer sources" if stale else "dist/ is missing"
        raise SystemExit(f"FAIL: node required to build energyplus-twin/viewer ({reason}; run npm run build in that folder)")
    if stale:
        print("energyplus-twin/viewer: dist/ is older than sources — rebuilding…", flush=True)
    subprocess.run([node, str(TWIN / "scripts" / "build.mjs")], check=True)
    if not (dist / "index.html").is_file():
        raise SystemExit(f"FAIL: twin viewer build did not produce {dist / 'index.html'}")
    if twin_viewer_dist_stale(dist):
        raise SystemExit("FAIL: viewer dist/ is still older than sources after build (check npm run build in energyplus-twin/viewer)")
    return dist


def package(out: Path = OUT, engine: str = "energyplus", settings: dict | None = None) -> list[Path]:
    """Package the R3F page (static/) and hooks. Default is EnergyPlus only; legacy-boptest adds BOPTEST + Unity (Lesson 10 teaching)."""
    if engine == "legacy-boptest" and not (WEBGL / "index.html").is_file():
        raise SystemExit(f"FAIL: Lesson 5 viewer missing at {WEBGL}")
    twin_dist = ensure_twin_built()
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(APP_DIR / "hooks", out / "hooks")
    bundle_controller(out / "hooks" / "eplus_twin.js")
    shutil.copytree(twin_dist, out / "static")
    twin_index = out / "static" / "index.html"
    html = twin_index.read_text(encoding="utf-8")
    html = html.replace('name="twin-backend" content="flask"', 'name="twin-backend" content="nf"')
    twin_index.write_text(html, encoding="utf-8", newline="\n")
    (out / "static" / CONFIG).write_text(json.dumps(settings or {}, indent=1) + "\n", encoding="utf-8", newline="\n")
    if engine == "energyplus":
        shutil.copy2(APP_DIR / "app.json", out / "app.json")
        (out / "hooks" / "boptest_twin.js").unlink(missing_ok=True)
        return sorted(p for p in out.rglob("*") if p.is_file())
    unity_root = out / "static" / UNITY_DIR
    shutil.copytree(WEBGL, unity_root)
    hook = out / "hooks" / "boptest_twin.js"
    source = hook.read_text(encoding="utf-8")
    if source.count(REVISION_LINE) != 1:
        raise SystemExit("FAIL: boptest_twin.js has no revision line to stamp")
    hook.write_text(source.replace(REVISION_LINE, f"const HOOK_REVISION = 'sha256:{hook_revision(source)}';"),
                    encoding="utf-8", newline="\n")
    for name in PAGE_SCRIPTS:
        src = SHARED_UI if name == "twin_ui.js" else APP_DIR / "static" / name
        shutil.copy2(src, unity_root / name)
    framework_gz = unity_root / "Build" / "webgl.framework.js.gz"
    framework = gzip.decompress(framework_gz.read_bytes()).decode("utf-8")
    if framework.count(DOCUMENT_URL) != 2:
        raise SystemExit("FAIL: the Unity framework does not read document.URL where expected; check a new Lesson 5 build")
    framework_gz.with_suffix("").write_bytes(framework.replace(DOCUMENT_URL, UNITY_URL).encode("utf-8"))
    framework_gz.unlink()
    unity_index = unity_root / "index.html"
    html = (WEBGL / "index.html").read_text(encoding="utf-8")
    if html.count(FRAMEWORK_GZ) != 1:
        raise SystemExit(f"FAIL: Lesson 5 index.html does not set {FRAMEWORK_GZ} exactly once")
    html = html.replace(FRAMEWORK_GZ, 'frameworkUrl: buildUrl + "/webgl.framework.js"')
    if html.count(STREAMING) != 1:
        raise SystemExit(f"FAIL: Lesson 5 index.html does not set {STREAMING} exactly once")
    html = html.replace(STREAMING, 'streamingAssetsUrl: TwinUnityUrl(new URL("StreamingAssets", document.URL).href)')
    if "</head>" not in html:
        raise SystemExit("FAIL: Lesson 5 index.html has no </head> for the bridge scripts")
    v = script_version(unity_root)
    unity_index.write_text(html.replace("</head>", HEAD_INJECT.format(v=v), 1).replace("</body>", INJECT.format(v=v), 1), encoding="utf-8")
    shutil.copy2(LEGACY_MANIFEST, out / "app.json")
    return sorted(p for p in out.rglob("*") if p.is_file())


def request(base: str, method: str, path: str, body=None, token: str = "", basic: str = "", tries: int = RETRIES):
    """One API call as (headers, bytes). 403, 5xx and connection errors are retried; every call here can be repeated."""
    headers = {"Accept": "*/*"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    if token:
        headers["Authorization"] = "Bearer " + token
    elif basic:
        headers["Authorization"] = "Basic " + base64.b64encode(basic.encode()).decode()
    for n in range(1, tries + 1):
        req = urllib.request.Request(base.rstrip("/") + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return resp.headers, resp.read()
        except urllib.error.HTTPError as exc:
            if n == tries or (exc.code != 403 and exc.code < 500):
                raise
        except OSError:
            if n == tries:
                raise
        time.sleep(RETRY_S * n)


def api(base: str, method: str, path: str, body=None, token: str = "", basic: str = "", tries: int = RETRIES):
    raw = request(base, method, path, body, token, basic, tries)[1].decode("utf-8")
    return json.loads(raw) if raw.strip() else {}


def nf_slug_from_name(name: str) -> str:
    """How Normal Framework 3.10.9 chooses an app id when the POST body id is ignored."""
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")


def load_twin_settings(base: str, app_id: str, token: str = "", basic: str = "") -> dict:
    try:
        return json.loads(request(base, "GET", f"/api/v1/apps/static/{app_id}/{CONFIG}", None, token, basic)[1])
    except (OSError, ValueError):
        return {}


def remove_stray_eplus_app(call, app_id: str) -> str | None:
    """Drop a mis-slugged EnergyPlus viewer app so static URLs stay at energyplus-twin."""
    if app_id == EPLUS_APP or app_id == BOPTEST_HOOK:
        return None
    try:
        call("DELETE", f"/api/v1/apps/{app_id}")
        return app_id
    except urllib.error.HTTPError as exc:
        return f"{app_id} (HTTP {exc.code})" if exc.code != 404 else None


def ensure_eplus_app(call, manifest: dict) -> tuple[str, str]:
    """Install or reuse energyplus-twin. NF may ignore manifest id and slug the display name instead."""
    want = manifest["id"]
    apps = call("GET", "/api/v1/apps").get("applications", [])
    ids = {a.get("id") for a in apps}
    if want in ids:
        return want, "existing"
    stray = EPLUS_APP_SLUG_MISTAKE
    if stray in ids:
        remove_stray_eplus_app(call, stray)
    payload = {k: manifest[k] for k in ("id", "name", "description", "runtime", "auth")}
    call("POST", "/api/v1/apps", payload)
    for _ in range(30):
        apps = call("GET", "/api/v1/apps").get("applications", [])
        ids = {a.get("id") for a in apps}
        if want in ids and any(a.get("id") == want and a.get("status") == "STATUS_INSTALLED" for a in apps):
            return want, "installed"
        if stray in ids and want not in ids:
            raise SystemExit(
                f"FAIL: Normal Framework created app id {stray!r} from name {payload['name']!r}; "
                f"set name to {want!r} (see labs/tutorial10/nf_app/app.json) and remove {stray} before redeploying"
            )
        time.sleep(2)
    raise SystemExit(f"FAIL: app {want!r} did not reach STATUS_INSTALLED within 60s")


def stop_session(call, app_id: str, hook: str = BOPTEST_HOOK, wait_s: float = 90.0) -> str:
    """Ask a running hook to stop its simulation, which a restart would leave on the server. Best effort."""
    path = f"/api/v1/apps/{app_id}/hooks/{hook}"
    try:
        pid = str(call("POST", path, {"action": "stop", "takeover": "true"}).get("pid") or "")
        deadline = time.monotonic() + wait_s
        while pid and time.monotonic() < deadline:
            runs = call("GET", path + "/runs?page_size=5").get("runs") or []
            state = next((r.get("state") for r in runs if str(r.get("pid")) == pid), "")
            if state and state not in ("STATE_ENQUEUED", "STATE_SCHEDULED", "STATE_RUNNING"):
                return state
            time.sleep(1)
        return "no answer"
    except (OSError, ValueError) as exc:
        return f"not stopped ({exc})"


def deploy(base: str, token: str = "", basic: str = "", engine: str = "all", settings: dict | None = None,
           bindings: dict | None = None) -> dict:
    old = load_twin_settings(base, EPLUS_APP, token, basic) or load_twin_settings(base, EPLUS_APP_SLUG_MISTAKE, token, basic)
    pack_engine = engine if engine != "all" else "energyplus"
    options: dict = {"engine": pack_engine}
    if old or settings or bindings:
        options["settings"] = point_settings(old, settings or {}, bindings)
    files = package(**options)
    manifest = json.loads((OUT / "app.json").read_text(encoding="utf-8"))
    app_id = manifest["id"]
    eplus = app_id == EPLUS_APP and pack_engine == "energyplus"
    call = lambda m, p, b=None: api(base, m, p, b, token, basic)
    static = f"/api/v1/apps/static/{app_id}/"

    def upload(rel: str, content: bytes) -> None:
        call("POST", f"/api/v1/apps/{app_id}/files/{rel}", base64.b64encode(content).decode("ascii"))

    def served_size(rel: str) -> int:
        """Size of a static file as Normal Framework serves it."""
        length = request(base, "HEAD", static + rel, None, token, basic)[0].get("Content-Length")
        return int(length) if length is not None else len(request(base, "GET", static + rel, None, token, basic)[1])

    apps = call("GET", "/api/v1/apps").get("applications", [])
    stopped, before = "new app", {}
    if any(a.get("id") == app_id for a in apps):
        try:
            before = json.loads(request(base, "GET", static + MANIFEST.removeprefix("static/"), None, token, basic)[1])
        except (OSError, ValueError):
            pass  # deployed by an earlier version of this script: upload everything
        hooks = [(TWIN_HOOK, "eplus_twin.js")]
        if engine == "legacy-boptest":
            hooks.insert(0, (BOPTEST_HOOK, "boptest_twin.js"))
        states = [stop_session(call, app_id, hook) for hook, file in hooks
                  if f"hooks/{file}" in before or (not before and hook in (BOPTEST_HOOK, TWIN_HOOK))]
        stopped = ", ".join(states)
    else:
        if eplus:
            app_id, stopped = ensure_eplus_app(call, manifest)
        else:
            call("POST", "/api/v1/apps", {k: manifest[k] for k in ("id", "name", "description", "runtime", "auth")})
            for _ in range(30):
                apps = call("GET", "/api/v1/apps").get("applications", [])
                if any(a.get("id") == app_id and a.get("status") == "STATUS_INSTALLED" for a in apps):
                    break
                time.sleep(2)
            stopped = "installed"
    local = {p.relative_to(OUT).as_posix(): p for p in files if p.name != "app.json"}
    digest = {rel: hashlib.sha256(p.read_bytes()).hexdigest() for rel, p in local.items()}
    changed = [rel for rel in local if before.get(rel) != digest[rel]]
    if changed:
        upload(MANIFEST, b"{}")  # an interrupted deploy must not leave a list that claims more than is there
    for rel in changed:
        upload(rel, local[rel].read_bytes())
    for rel in local:
        if rel.startswith("static/"):
            size, want = served_size(rel.removeprefix("static/")), local[rel].stat().st_size
            if size != want:
                raise SystemExit(f"FAIL: Normal Framework serves {rel} with {size} bytes, expected {want}; run deploy_nf.py again")
    removed = []
    for rel in sorted(set(before) | set(LEFTOVERS)):
        if rel not in local:
            try:
                call("DELETE", f"/api/v1/apps/{app_id}/files/{rel}")
                removed.append(rel)
            except urllib.error.HTTPError as exc:
                if exc.code not in (400, 404):  # Normal Framework answers 400 for a file that is not there
                    print(f"note: could not delete the old file {rel}: HTTP {exc.code}")
    if changed:
        upload(MANIFEST, json.dumps(digest, indent=1).encode("utf-8"))
    for hook in manifest["hooks"]:
        call("POST", f"/api/v1/apps/{app_id}/hooks", hook)
    if eplus:
        for old_hook in (BOPTEST_HOOK,):
            try:
                call("DELETE", f"/api/v1/apps/{app_id}/hooks/{old_hook}")
            except urllib.error.HTTPError as exc:
                if exc.code not in (400, 404):
                    raise
    legacy_removed = None
    stray_removed = None
    if eplus:
        try:
            call("DELETE", f"/api/v1/apps/{LEGACY_APP}")
            legacy_removed = LEGACY_APP
        except urllib.error.HTTPError as exc:
            legacy_removed = f"{LEGACY_APP} (HTTP {exc.code})" if exc.code != 404 else None
        stray_removed = remove_stray_eplus_app(call, EPLUS_APP_SLUG_MISTAKE)
    call("PATCH", f"/api/v1/apps/{app_id}/restart", {})
    return {"app_id": app_id, "legacy_app_removed": legacy_removed, "stray_app_removed": stray_removed, "session_stop": stopped, "files_uploaded": len(changed), "files_unchanged": len(local) - len(changed),
            "old_files_removed": removed,
            "viewer": f"{base.rstrip('/')}/api/v1/apps/static/{app_id}/index.html"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=os.environ.get("NF_URL", "http://127.0.0.1:8090"))
    ap.add_argument("--package-only", action="store_true")
    ap.add_argument("--engine", choices=("energyplus", "legacy-boptest"), default="energyplus",
                    help="energyplus is the current demo; legacy-boptest packages BOPTEST + Unity for Lesson 10")
    ap.add_argument("--twin", help="address of the Lesson 14 twin server as browser and Normal Framework see it")
    ap.add_argument("--zone-temp", dest="zoneTemp", help="real zone sensor: point name, ai.<n> or UUID")
    ap.add_argument("--duct-temp", dest="ductTemp", help="real discharge air sensor, shown on the HVAC schematic")
    ap.add_argument("--heat-relay", dest="heatRelay", help="binary output for the heating call: name, bo.<n> or UUID")
    ap.add_argument("--cool-relay", dest="coolRelay", help="binary output for the cooling call")
    ap.add_argument("--bindings", type=Path, help="bindings file with real_point filled in (energyplus-twin/bindings)")
    args = ap.parse_args()
    settings = {k: getattr(args, k) for k in ("twin", *POINT_FLAGS) if getattr(args, k) is not None}
    bindings = json.loads(args.bindings.read_text(encoding="utf-8")) if args.bindings else None
    if args.package_only:
        files = package(engine=args.engine, settings=point_settings({}, settings, bindings))
        size = sum(p.stat().st_size for p in files)
        print(f"PASS: packaged {len(files)} files ({size / 1e6:.1f} MB) into {OUT}")
        return 0
    user, pw = os.environ.get("NF_USER", ""), os.environ.get("NF_PASS", "")
    print(json.dumps(deploy(args.url, os.environ.get("NF_TOKEN", ""), f"{user}:{pw}" if user and pw else "",
                            args.engine, settings, bindings), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
