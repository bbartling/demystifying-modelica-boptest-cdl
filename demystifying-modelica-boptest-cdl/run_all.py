#!/usr/bin/env python3
"""Run every lesson runner under labs/ in numeric order, or --verify for full local checks.

Each lesson is started with this interpreter (sys.executable) and with the
lesson directory as the working directory, so the same command works in
PowerShell, Command Prompt, and a Unix shell.

--smoke runs Lessons 0-5. Lessons 9 and 10 report SKIP when BOPTEST or Normal Framework is not reachable.
Lesson 5 Unity/WebGL extras (build_viewer, WebGL) are listed by --list and not started.

--verify runs the unittest suite, Node controller/viewer tests, and an optional twin-server smoke
when http://127.0.0.1:5010/health answers (exits non-zero on any failure).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
LABS = ROOT / "labs"

LESSON_DIR = re.compile(r"^tutorial(\d+)$")
SELECTOR = re.compile(r"(?:tutorial|lesson)?0*(\d+)")
# Lessons that print SKIP themselves when their service (BOPTEST, Normal Framework) is absent.
SKIP_CAPABLE_LESSONS = frozenset({9, 10})
SMOKE_LESSONS = (0, 1, 2, 3, 4, 5)
EXTRA_CANDIDATES = (
    "plot_figures.py",
    "export_sequence.py",
    "json_to_graph.py",
    "generate_bog.py",
    "normal_hook.js",
    "client.py",
    "build_viewer.py",
    "build_webgl.py",
    "flask_app.py",
    "csharp_probe",
)


@dataclass(frozen=True)
class Lesson:
    number: int
    key: str
    directory: Path
    script: Path
    optional: bool
    not_invoked: tuple[str, ...]


@dataclass(frozen=True)
class Result:
    lesson: Lesson
    status: str
    seconds: float | None
    returncode: int | None


def token_to_number(token: str) -> int:
    """Map 2, 02, tutorial02, tutorial2, and lesson2 onto a lesson number."""
    text = token.strip().strip("\"'")
    text = text.replace("\\", "/")
    suffix = "/run_all.py"
    if text.lower().endswith(suffix):
        text = text[: -len(suffix)]
    text = text.rstrip("/")
    if "/" in text:
        text = text.split("/")[-1]
    compact = text.lower().replace("_", "").replace("-", "").replace(" ", "")
    match = SELECTOR.fullmatch(compact)
    if not match:
        raise ValueError(f"not a lesson selector: {token}")
    return int(match.group(1))


def _heading_marks_optional(readme: Path) -> bool:
    if not readme.is_file():
        return False
    for line in readme.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            return "optional" in line.lower()
    return False


def discover_lessons(labs: Path) -> list[Lesson]:
    """Return lesson runners sorted by tutorial number, not by folder name."""
    found: list[Lesson] = []
    if not labs.is_dir():
        return found
    for child in labs.iterdir():
        match = LESSON_DIR.fullmatch(child.name)
        script = child / "run_all.py"
        if match is None or not child.is_dir() or not script.is_file():
            continue
        extras = tuple(rel for rel in EXTRA_CANDIDATES if (child / rel).exists())
        found.append(
            Lesson(
                number=int(match.group(1)),
                key=child.name,
                directory=child,
                script=script,
                optional=_heading_marks_optional(child / "README.md"),
                not_invoked=extras,
            )
        )
    found.sort(key=lambda lesson: lesson.number)
    return found


def coerce_tokens(values) -> list[str]:
    """Flatten repeated flags and split comma-separated selectors."""
    if not values:
        return []
    tokens: list[str] = []
    for value in values:
        if isinstance(value, (list, tuple)):
            tokens.extend(coerce_tokens(value))
            continue
        for part in str(value).split(","):
            part = part.strip()
            if part:
                tokens.append(part)
    return tokens


def flatten_selectors(groups) -> list[str]:
    return coerce_tokens(groups)


def select_lessons(lessons: list[Lesson], skip, only) -> tuple[list[Lesson], list[Lesson]]:
    skip_tokens = coerce_tokens(skip)
    only_tokens = coerce_tokens(only)
    if skip_tokens and only_tokens:
        raise ValueError("pass either --skip or --only, not both")

    by_number: dict[int, list[Lesson]] = {}
    for lesson in lessons:
        by_number.setdefault(lesson.number, []).append(lesson)
    known = ", ".join(lesson.key for lesson in lessons)

    def resolve(tokens: list[str]) -> set[int]:
        numbers: set[int] = set()
        for token in tokens:
            try:
                number = token_to_number(token)
            except ValueError as exc:
                raise ValueError(f"{exc}; known: {known}") from exc
            if number not in by_number:
                raise ValueError(f"unknown lesson {token!r}; known: {known}")
            numbers.add(number)
        return numbers

    if only_tokens:
        wanted = resolve(only_tokens)
        chosen = [lesson for lesson in lessons if lesson.number in wanted]
    else:
        rejected = resolve(skip_tokens)
        chosen = [lesson for lesson in lessons if lesson.number not in rejected]
    chosen_ids = {id(lesson) for lesson in chosen}
    skipped = [lesson for lesson in lessons if id(lesson) not in chosen_ids]
    return chosen, skipped


def lesson_command(lesson: Lesson) -> list[str]:
    return [sys.executable, str(lesson.script)]


def lesson_reported_skip(lesson: Lesson) -> bool:
    """Lessons 9/10 write their output to the terminal; detect SKIP by rerunning nothing and reading a marker file.

    The lesson writes results/runner_status.txt with PASS or SKIP.
    """
    marker = lesson.directory / "results" / "runner_status.txt"
    return marker.is_file() and marker.read_text(encoding="utf-8").strip() == "SKIP"


def default_runner(lesson: Lesson) -> int:
    completed = subprocess.run(lesson_command(lesson), cwd=lesson.directory)
    return int(completed.returncode)


def format_summary(results: list[Result]) -> str:
    rows = ["Lesson      Status    Time", "----------  --------  --------"]
    for result in results:
        timing = "" if result.seconds is None else f"{result.seconds:8.1f} s"
        rows.append(f"{result.lesson.key:<10}  {result.status:<8}  {timing}")
    counts: dict[str, int] = {}
    for result in results:
        counts[result.status] = counts.get(result.status, 0) + 1
    parts = [
        f"{counts[name]} {name}"
        for name in ("PASS", "SKIP", "STUB", "FAIL", "DRY-RUN", "NOT-RUN")
        if counts.get(name)
    ]
    rows.append("")
    rows.append(", ".join(parts))
    return "\n".join(rows) + "\n"


def format_list(lessons: list[Lesson]) -> str:
    lines = [
        "Lessons run in this order. A lesson marked optional is still included;",
        "scripts listed under it are not started.",
        "",
    ]
    for lesson in lessons:
        mark = "  optional" if lesson.optional else ""
        lines.append(f"{lesson.number:02d}  {lesson.key:<12}  {lesson.script}{mark}")
        if lesson.not_invoked:
            lines.append("    not started: " + ", ".join(lesson.not_invoked))
    lines.append("")
    return "\n".join(lines)


def execute(
    lessons: list[Lesson],
    *,
    skip,
    only,
    dry_run: bool,
    continue_on_error: bool,
    runner=None,
) -> list[Result]:
    if runner is None:
        runner = default_runner
    chosen, _skipped = select_lessons(lessons, skip=skip, only=only)
    chosen_ids = {id(lesson) for lesson in chosen}
    results: list[Result] = []
    aborted = False
    for lesson in lessons:
        if id(lesson) not in chosen_ids:
            results.append(Result(lesson, "SKIP", None, None))
            continue
        if aborted:
            results.append(Result(lesson, "NOT-RUN", None, None))
            continue
        if dry_run:
            command = lesson_command(lesson)
            print(f"DRY-RUN {lesson.key}", flush=True)
            print(" ".join(command), flush=True)
            print(f"cwd: {lesson.directory}", flush=True)
            results.append(Result(lesson, "DRY-RUN", None, None))
            continue

        print(f"\n=== {lesson.key} ===", flush=True)
        started = time.perf_counter()
        code = 1
        try:
            code = int(runner(lesson))
        except Exception as exc:
            print(
                f"FAIL: {lesson.key} raised {exc.__class__.__name__}: {exc}",
                file=sys.stderr,
                flush=True,
            )
        elapsed = time.perf_counter() - started
        status = "PASS" if code == 0 else "FAIL"
        if code == 0 and lesson.number in SKIP_CAPABLE_LESSONS and lesson_reported_skip(lesson):
            status = "SKIP"
        if status == "FAIL" and not continue_on_error:
            aborted = True
        results.append(Result(lesson, status, elapsed, code))

    print(flush=True)
    print(format_summary(results), end="", flush=True)
    return results


def exit_code(results: list[Result]) -> int:
    return 1 if any(result.status == "FAIL" for result in results) else 0


def _resolve_tool(name: str) -> str | None:
    """Full path to an executable; on Windows PATHEXT may require npm.cmd / node.exe."""
    found = shutil.which(name)
    if found:
        return found
    if os.name == "nt":
        return shutil.which(f"{name}.cmd") or shutil.which(f"{name}.exe")
    return None


def _run(cmd: list[str], *, cwd: Path | None = None, label: str = "") -> int:
    print(f"\n=== {label or ' '.join(cmd[:3])} ===", flush=True)
    return int(subprocess.run(cmd, cwd=cwd or ROOT).returncode)


def verify_local(twin_url: str = "http://127.0.0.1:5010") -> int:
    """Full local verification for the EnergyPlus demo and course tests (Windows 3.14+ and Linux)."""
    steps: list[tuple[str, int]] = []
    code = _run([sys.executable, "-m", "unittest", "discover", "-s", str(REPO / "tests")], label="Python unittest (tests/)")
    steps.append(("unittest", code))
    if code:
        return code
    node = _resolve_tool("node")
    npm = _resolve_tool("npm")
    twin_viewer = REPO / "energyplus-twin" / "viewer"
    if node and npm and (twin_viewer / "package.json").is_file():
        if not (twin_viewer / "node_modules").is_dir():
            code = _run([npm, "ci"], cwd=twin_viewer, label="npm ci (energyplus-twin/viewer)")
            steps.append(("npm ci", code))
            if code:
                return code
        code = _run([npm, "test"], cwd=twin_viewer, label="vitest (energyplus-twin/viewer)")
        steps.append(("vitest", code))
        if code:
            return code
        js_tests = sorted((REPO / "tests" / "js").glob("*.test.js"))
        if js_tests:
            code = _run([node, "--test", *[str(p) for p in js_tests]], label="node --test tests/js")
            steps.append(("node js", code))
            if code:
                return code
    else:
        print("SKIP: node/npm not found; JavaScript viewer tests omitted", flush=True)
    try:
        with urllib.request.urlopen(twin_url.rstrip("/") + "/health", timeout=2) as resp:
            health = json.loads(resp.read())
        if health.get("ok"):
            code = _run([sys.executable, str(REPO / "energyplus-twin" / "examples" / "smoke.py"), twin_url],
                        label=f"twin smoke ({twin_url})")
            steps.append(("twin smoke", code))
            if code:
                return code
        else:
            print(f"SKIP: twin at {twin_url} health not ok", flush=True)
    except (OSError, urllib.error.URLError, ValueError, json.JSONDecodeError):
        print(f"SKIP: no twin server at {twin_url} (start energyplus-twin docker compose for smoke)", flush=True)
    print("\nVERIFY PASS:", ", ".join(name for name, c in steps if c == 0), flush=True)
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="run_all.py",
        description="Run each labs/tutorialNN/run_all.py in numeric order with this Python interpreter.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "examples:\n"
            "  python run_all.py --smoke\n"
            "  python run_all.py\n"
            "  python run_all.py --skip 4\n"
            "  python run_all.py --only 0 1\n"
            "  python run_all.py --list\n"
            "  python run_all.py --dry-run\n"
            "  python run_all.py --continue-on-error\n"
            "  python run_all.py --verify\n"
            "\n"
            "Selectors accept a lesson number (2 or 02), tutorial02, tutorial2, or lesson2.\n"
            "--smoke runs Lessons 0-5.\n"
            "Lessons 9 and 10 report SKIP when BOPTEST or Normal Framework is not reachable.\n"
            "Lesson 12 needs no service: it compares saved files.\n"
            "Lesson 5 Unity/WebGL extras are listed by --list and are not started here.\n"
        ),
    )
    parser.add_argument(
        "--skip",
        action="append",
        nargs="+",
        default=None,
        metavar="SELECTOR",
        help="Skip these lessons. Repeat the flag, or separate selectors with spaces or commas.",
    )
    parser.add_argument(
        "--only",
        action="append",
        nargs="+",
        default=None,
        metavar="SELECTOR",
        help="Run only these lessons, still in course order.",
    )
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Run Lessons 0-5 only (same as --only 0 1 2 3 4 5).",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List discovered lessons, their paths, and scripts this runner does not start.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print each command and working directory without running it.",
    )
    parser.add_argument(
        "--continue-on-error",
        action="store_true",
        help="Run later lessons after one exits non-zero. The default is to stop.",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Run unittest, viewer/JS tests, and optional twin smoke (see module docstring).",
    )
    parser.add_argument(
        "--twin-url",
        default=os.environ.get("TWIN_URL", "http://127.0.0.1:5010"),
        help="Twin server base URL for --verify smoke (default: http://127.0.0.1:5010 or TWIN_URL).",
    )
    args = parser.parse_args(argv)
    args.skip = [] if args.skip is None else args.skip
    args.only = [] if args.only is None else args.only
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.verify:
        if args.list or args.dry_run or args.smoke or args.skip or args.only:
            print("error: pass --verify alone, not with lesson selectors", file=sys.stderr)
            return 2
        return verify_local(args.twin_url)
    lessons = discover_lessons(LABS)
    if not lessons:
        print("No lesson runners found under labs/.", file=sys.stderr)
        return 2
    if args.list:
        print(format_list(lessons), end="")
        return 0
    only = args.only
    skip = args.skip
    if args.smoke:
        if skip or only:
            print("error: pass --smoke alone, not with --skip or --only", file=sys.stderr)
            return 2
        only = [[str(n) for n in SMOKE_LESSONS]]
    try:
        results = execute(
            lessons,
            skip=skip,
            only=only,
            dry_run=args.dry_run,
            continue_on_error=args.continue_on_error,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
