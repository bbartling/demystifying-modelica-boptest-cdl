"""Command-line tools for agents and operators. Run from energyplus-twin/ on PYTHONPATH or inside the container."""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

from . import agent_catalog, auth, model, model_workspace
from . import recovery
from .model_store import ModelStore, StaleRevision, StoreError


LOCAL_STORE = ("apply-idf", "history", "revert", "compare", "reset-model", "model-status", "model-backup", "model-prune")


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


def _headers(args: argparse.Namespace) -> dict:
    out = {"Authorization": f"Bearer {args.api_key}"} if args.api_key else {}
    if args.if_version is not None:
        out["If-Match-Version"] = args.if_version
    return out


def _runs(args: argparse.Namespace) -> str:
    """The server stops runs after it has accepted the model, so a refused edit never stops one."""
    return "?reset_runs=false" if args.keep_runs else ""


def cmd_apply_idf(args: argparse.Namespace) -> int:
    text = Path(args.idf).read_text(encoding="utf-8")
    if args.url:
        print(json.dumps(_http(args.url, "POST", "/api/model/apply" + _runs(args), {"idf": text, "note": args.note or "cli"}, _headers(args)), indent=2))
    else:
        print(json.dumps(model_workspace.apply_idf(text, args.note or "cli", args.if_version), indent=2))
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    if args.url:
        print(json.dumps(_http(args.url, "GET", "/api/model/history"), indent=2))
    else:
        print(json.dumps(model_workspace.history(), indent=2))
    return 0


def cmd_revert(args: argparse.Namespace) -> int:
    if args.url:
        print(json.dumps(_http(args.url, "POST", "/api/model/revert" + _runs(args), {"version_id": args.version_id}, _headers(args)), indent=2))
    else:
        print(json.dumps(model_workspace.revert(args.version_id, args.if_version), indent=2))
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    q = f"?a={args.a}&b={args.b}"
    if args.url:
        print(json.dumps(_http(args.url, "GET", "/api/model/compare" + q), indent=2))
    else:
        print(json.dumps(model_workspace.compare_versions(args.a, args.b), indent=2))
    return 0


def cmd_reset_model(args: argparse.Namespace) -> int:
    args.version_id = "baseline"
    return cmd_revert(args)


def cmd_model_status(_args: argparse.Namespace) -> int:
    doc = model_workspace.status()
    print(json.dumps(doc, indent=2))
    return 0 if doc["ok"] else 1


def cmd_model_backup(args: argparse.Namespace) -> int:
    store = ModelStore(model_workspace.store_path())
    if args.with_runs:
        run_db = model_workspace.run_db_path()
        if run_db is None:
            raise StoreError("--with-runs needs TWIN_DB to name the run database file")
        info = recovery.backup_pair(store, run_db, args.out)
    else:
        info = store.backup(args.out)
    print(json.dumps({"ok": True, "backup": info}, indent=2))
    return 0


def cmd_model_restore(args: argparse.Namespace) -> int:
    path = model_workspace.store_path()
    run_db = model_workspace.run_db_path()
    if args.resume or args.abort:
        given = [name for name, value in (("a backup", args.backup), ("--replace", args.replace), ("--accept-loss", args.accept_loss), ("--runs", args.runs), ("--set-aside", args.set_aside)) if value]
        if given:
            raise ValueError(f"--resume and --abort take only --dry-run, not {' or '.join(given)}; nothing was changed")
        doc = (recovery.resume if args.resume else recovery.abort)(path, run_db, dry_run=args.dry_run)
    elif args.backup is None:
        raise ValueError("give a backup, or --resume or --abort for an interrupted restore")
    else:
        doc = recovery.restore(args.backup, path, run_db, replace=args.replace, dry_run=args.dry_run, accept_loss=args.accept_loss, runs=args.runs,
                               set_aside=args.set_aside)
    print(json.dumps(doc, indent=2))
    return 0 if doc["ok"] else 1


def cmd_model_import(args: argparse.Namespace) -> int:
    print(json.dumps(model_workspace.import_legacy(args.workspace, args.idf, dry_run=args.dry_run), indent=2))
    return 0


def cmd_model_init(args: argparse.Namespace) -> int:
    path = model_workspace.store_path()
    if args.discard_runs:
        folders = model_workspace.discard_runs()
        print(json.dumps({"ok": True, "earlier_runs_kept_in": folders}, indent=2))
        return 0
    if path.exists():
        raise StoreError(f"{path} already exists; nothing was changed")
    if args.discard_missing:
        model_workspace.discard_missing_store()
    else:
        with recovery.StoreLock(path):
            model_workspace.ensure_baseline()
    return cmd_model_status(args)


def cmd_model_prune(args: argparse.Namespace) -> int:
    if not model_workspace.store_path().is_file():
        raise StoreError(f"there is no model store at {model_workspace.store_path()}")
    print(json.dumps(model_workspace.prune(args.keep, dry_run=not args.yes), indent=2))
    return 0


def cmd_make_token(args: argparse.Namespace) -> int:
    token, entry = auth.new_token(args.name, args.role)
    print(json.dumps({"token": token, "note": "shown once; give it to the client", "tokens_file_entry": entry}, indent=2))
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
    _publish_options(a)
    a.set_defaults(func=cmd_apply_idf)

    sub.add_parser("history", parents=[common], help="List IDF versions").set_defaults(func=cmd_history)

    r = sub.add_parser("revert", parents=[common], help="Revert working IDF to a saved version")
    r.add_argument("version_id")
    _publish_options(r)
    r.set_defaults(func=cmd_revert)

    c = sub.add_parser("compare", parents=[common], help="Compare two versions (active, baseline, calibrated, or history id)")
    c.add_argument("a")
    c.add_argument("b")
    c.set_defaults(func=cmd_compare)

    z = sub.add_parser("reset-model", parents=[common], help="Revert working IDF to baseline calibration file")
    _publish_options(z)
    z.set_defaults(func=cmd_reset_model)

    sub.add_parser("model-status", help="Verify the local model store: every hash, reference and the active revision").set_defaults(func=cmd_model_status)
    b = sub.add_parser("model-backup", help="Write a verified copy of the local model store; safe while the server runs")
    b.add_argument("out", type=Path, help="New file, or new folder with --with-runs; an existing one is refused")
    b.add_argument("--with-runs", action="store_true", help="Back up the run database too, as one matching pair")
    b.set_defaults(func=cmd_model_backup)
    s = sub.add_parser("model-restore", help="Put a verified backup in place; stop the server first")
    s.add_argument("backup", type=Path, nargs="?", help="Backup file, or the folder of a paired backup")
    s.add_argument("--replace", action="store_true", help="Keep the present files aside as *.replaced-<time>")
    s.add_argument("--accept-loss", action="store_true", help="Restore although it is another store or stored runs lose their model; those runs are marked")
    s.add_argument("--runs", type=Path, metavar="FILE", help="Run database that goes with a single store file; undoes a restore from its *.replaced files")
    s.add_argument("--set-aside", action="store_true", help="For an interrupted restore that can be neither completed nor aborted: "
                                                            "move every present file to a new folder, then restore")
    pending = s.add_mutually_exclusive_group()
    pending.add_argument("--resume", action="store_true", help="Complete a restore that was interrupted; only with --dry-run")
    pending.add_argument("--abort", action="store_true", help="Put the files from before an interrupted restore back; only with --dry-run")
    s.add_argument("--dry-run", action="store_true", help="Check everything and say what would happen; changes nothing")
    s.set_defaults(func=cmd_model_restore)
    i = sub.add_parser("model-import", help="Import the files of an older version (data/model_workspace and model/house.idf)")
    i.add_argument("workspace", type=Path, help="Copy of the older data/model_workspace folder")
    i.add_argument("idf", type=Path, help="Copy of the older model/house.idf, the model that was active")
    i.add_argument("--dry-run", action="store_true")
    i.set_defaults(func=cmd_model_import)
    n = sub.add_parser("model-init", help="Create the local model store on a first run")
    n.add_argument("--discard-missing", action="store_true", help="Start again although this server had a store that is now gone")
    n.add_argument("--discard-runs", action="store_true", help="Go on without the earlier runs; what is left of the run database moves to a set-aside folder")
    n.set_defaults(func=cmd_model_init)
    m = sub.add_parser("make-token", help="Make a token and the entry with its hash for TWIN_TOKENS_FILE")
    m.add_argument("name", help="Who will use it")
    m.add_argument("--role", choices=list(auth.ROLES), default="viewer")
    m.set_defaults(func=cmd_make_token)
    q = sub.add_parser("model-prune", help="List old versions that nothing needs; --yes removes them")
    q.add_argument("--keep", type=int, default=20, help="Newest published models to keep (default 20)")
    q.add_argument("--yes", action="store_true")
    q.set_defaults(func=cmd_model_prune)
    return p


def _publish_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--if-version", metavar="TOKEN", help="Refuse unless active_token in the history is still this one")
    runs = parser.add_mutually_exclusive_group()
    runs.add_argument("--reset-runs", action="store_true", help="Stop active runs once the model is accepted (the default)")
    runs.add_argument("--keep-runs", action="store_true", help="Let active runs finish on the model they started with")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        # Commands on the local store share it with a server, and never overlap a restore. Restore, import and discard lock it themselves.
        if args.cmd in LOCAL_STORE and not getattr(args, "url", ""):
            with recovery.StoreLock(model_workspace.store_path()):
                recovery.require_finished(model_workspace.store_path(), model_workspace.run_db_path())
                return int(args.func(args))
        return int(args.func(args))
    except (StoreError, StaleRevision, KeyError, ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": type(exc).__name__, "detail": str(exc).strip("'\"")}, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())