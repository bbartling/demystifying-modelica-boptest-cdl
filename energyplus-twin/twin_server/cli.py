"""Command-line tools for agents and operators. Run from energyplus-twin/ on PYTHONPATH or inside the container."""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

from . import agent_catalog, model, model_workspace


def _url(base: str, path: str) -> str:
    return base.rstrip("/") + path


def _http(base: str, method: str, path: str, body: dict | None = None, headers: dict | None = None) -> dict:
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(_url(base, path), data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read())
        except json.JSONDecodeError:
            payload = {"error": "http_error", "detail": exc.reason}
        raise SystemExit(json.dumps(payload, indent=2)) from exc
    return json.loads(raw) if raw else {}


def cmd_bootstrap(args: argparse.Namespace) -> int:
    doc = agent_catalog.bundle(version="cli", base_url=args.url or "http://127.0.0.1:5010")
    print(json.dumps(doc, indent=2))
    if args.url:
        print(json.dumps(_http(args.url, "GET", "/health"), indent=2))
    return 0


def cmd_health(args: argparse.Namespace) -> int:
    print(json.dumps(_http(args.url, "GET", "/health"), indent=2))
    return 0


def cmd_validate_idf(args: argparse.Namespace) -> int:
    text = Path(args.idf).read_text(encoding="utf-8")
    if args.url:
        print(json.dumps(_http(args.url, "POST", "/api/model/validate", {"idf": text}), indent=2))
    else:
        print(json.dumps(model_workspace.validate_idf(text), indent=2))
    return 0


def cmd_apply_idf(args: argparse.Namespace) -> int:
    text = Path(args.idf).read_text(encoding="utf-8")
    headers = {"Authorization": f"Bearer {args.api_key}"} if args.api_key else {}
    if args.url:
        if args.reset_runs:
            _http(args.url, "POST", "/api/runs/reset", headers=headers)
        print(json.dumps(_http(args.url, "POST", "/api/model/apply", {"idf": text, "note": args.note or "cli"}, headers), indent=2))
    else:
        print(json.dumps(model_workspace.apply_idf(text, args.note or "cli"), indent=2))
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    if args.url:
        print(json.dumps(_http(args.url, "GET", "/api/model/history"), indent=2))
    else:
        print(json.dumps({"versions": model_workspace.list_versions()}, indent=2))
    return 0


def cmd_revert(args: argparse.Namespace) -> int:
    headers = {"Authorization": f"Bearer {args.api_key}"} if args.api_key else {}
    body = {"version_id": args.version_id}
    if args.url:
        if args.reset_runs:
            _http(args.url, "POST", "/api/runs/reset", headers=headers)
        print(json.dumps(_http(args.url, "POST", "/api/model/revert", body, headers), indent=2))
    else:
        print(json.dumps(model_workspace.revert(args.version_id), indent=2))
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    q = f"?a={args.a}&b={args.b}"
    if args.url:
        print(json.dumps(_http(args.url, "GET", "/api/model/compare" + q), indent=2))
    else:
        print(json.dumps(model_workspace.compare_versions(args.a, args.b), indent=2))
    return 0


def cmd_reset_model(args: argparse.Namespace) -> int:
    headers = {"Authorization": f"Bearer {args.api_key}"} if args.api_key else {}
    if args.url:
        if args.reset_runs:
            _http(args.url, "POST", "/api/runs/reset", headers=headers)
        print(json.dumps(_http(args.url, "POST", "/api/model/revert", {"version_id": "baseline"}, headers), indent=2))
    else:
        print(json.dumps(model_workspace.reset_to_baseline(), indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--url", default="", help="Twin base URL (omit for local file operations only)")
    common.add_argument("--api-key", default="", help="Bearer token when TWIN_API_KEY is set on the server")

    p = argparse.ArgumentParser(prog="python -m twin_server.cli", description="EnergyPlus twin service CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("bootstrap", parents=[common], help="Print agent.json-style bootstrap document").set_defaults(func=cmd_bootstrap)
    sub.add_parser("health", parents=[common], help="GET /health").set_defaults(func=cmd_health)

    v = sub.add_parser("validate-idf", parents=[common], help="Validate an IDF file")
    v.add_argument("idf", type=Path)
    v.set_defaults(func=cmd_validate_idf)

    a = sub.add_parser("apply-idf", parents=[common], help="Apply a validated IDF to the working copy")
    a.add_argument("idf", type=Path)
    a.add_argument("--note", default="")
    a.add_argument("--reset-runs", action="store_true", help="POST /api/runs/reset before apply")
    a.set_defaults(func=cmd_apply_idf)

    sub.add_parser("history", parents=[common], help="List IDF versions").set_defaults(func=cmd_history)

    r = sub.add_parser("revert", parents=[common], help="Revert working IDF to a saved version")
    r.add_argument("version_id")
    r.add_argument("--reset-runs", action="store_true")
    r.set_defaults(func=cmd_revert)

    c = sub.add_parser("compare", parents=[common], help="Compare two versions (active, baseline, calibrated, or history id)")
    c.add_argument("a")
    c.add_argument("b")
    c.set_defaults(func=cmd_compare)

    z = sub.add_parser("reset-model", parents=[common], help="Revert working IDF to baseline calibration file")
    z.add_argument("--reset-runs", action="store_true")
    z.set_defaults(func=cmd_reset_model)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())