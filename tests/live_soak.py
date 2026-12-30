"""Live predictions of the bundled house over days, with made faults. No equipment: the building is a formula.

  python tests/live_soak.py accelerated report.json [--days 4]
      The clock is made up and runs as fast as EnergyPlus does. It starts with no reading at all, so the 720 minutes of warm-up are passed for
      real, minute by minute. Faults: readings that are missing, late, sent twice or corrected, a silent sensor, a restart, a changed weather
      file, a full disk and a segment that is ended by hand. Then: archive, second copy, cleanup while readings arrive, restore into a new folder.

  python tests/live_soak.py wall report.json [--minutes 30]
      A real server on an unused loopback port and the real clock. Twelve hours of made-up readings are stored first, then one batch a minute.
      Looks at when each prediction was stored, across a segment that is ended by hand.

Every minute of the window is issued, withheld with a reason, or missing, and must have a cause that this script made unless it is issued
(soak_count.py; its test hands it false evidence). Every reading that was sent is looked for by its time and value. The report says which mode it was.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_live as real  # noqa: E402  isolates twin_server first
import other_disk  # noqa: E402
import soak_count  # noqa: E402
from repo_paths import APP  # noqa: E402
from twin_server import inbox, live, live_storage, retention, second_copy  # noqa: E402

MINUTE, UTC = dt.timedelta(minutes=1), dt.timezone.utc
START = dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC)


def need(is_so: bool, text: str) -> None:
    if not is_so:
        raise SystemExit(f"FAIL: {text}")


def held(*paths: Path) -> list[dict]:
    """Every reading in these files."""
    out = []
    for path in paths:
        with inbox.Inbox(path, readonly=True) as box:
            out += [doc["row"] for _, _, doc in box.entries("reading")]
    return out


def plan_of(days: int) -> dict[str, tuple[int, int]]:
    """Minutes from the start, first and one past the last. All are after the warm-up, and the first readings begin at once."""
    day = 1440
    return {"silent sensor": (day, day + 40), "restart": (day + 400, day + 401), "changed weather file": (day + 800, day + 830), "full disk": (2 * day + 200, 2 * day + 260),
            "ended by hand": (2 * day + 700, 2 * day + 701), "silent sensor again": ((days - 1) * day + 500, (days - 1) * day + 540)}


def accelerated(days: int) -> dict:
    faults, state, late = plan_of(days), {"full": False}, []
    counts = {"batches": 0, "missing": 0, "twice": 0, "late": 0, "corrected": 0}
    minute_of = lambda t: round((t - START).total_seconds() / 60)
    root = Path(tempfile.mkdtemp(prefix="twin-live-soak-"))
    usage = shutil.disk_usage

    def disk(path):
        return mock.Mock(free=700 * live_storage.MB) if state["full"] else usage(path)

    def send(t, rows):
        n = minute_of(t)
        counts["batches"] += 1
        state["full"] = faults["full disk"][0] <= n < faults["full disk"][1]
        epw = next((root / "live").glob("weather-*.epw"), None)
        first, end = faults["changed weather file"]
        if n == first - 5:
            clock.service.close_segment()  # the next segment reads the file
            state["epw"] = epw.read_bytes()
            epw.write_bytes(state["epw"].replace(b"20", b"21", 5))
        if n == end:
            epw.write_bytes(state["epw"])
        if n == faults["ended by hand"][0]:
            clock.service.close_segment()
        if any(faults[k][0] <= n < faults[k][1] for k in ("silent sensor", "silent sensor again")):
            rows = [r for r in rows if r["point"] != "zone_temp"]
        if n % 97 == 0:
            counts["missing"] += 1
            return []
        if n % 61 == 0:
            late.append((n + 4, rows))
            counts["late"] += 1
            return []
        for due in [x for x in late if x[0] <= n]:
            late.remove(due)
            rows = due[1] + rows
        if n % 53 == 0:
            counts["twice"] += 1
            rows = rows + rows
        if n % 211 == 0:
            counts["corrected"] += 1
            rows = rows + [{**rows[0], "event": (t - 3 * MINUTE).isoformat(), "value": 19.5, "revision": 1}]
        return rows
    clock = real.Building(START, days * 1440, send)
    began = time.perf_counter()
    try:
        with mock.patch.object(live_storage.shutil, "disk_usage", disk), mock.patch.object(second_copy, "disks", other_disk.disks):
            s = clock.service = live.Live(real.ADAPTER, root / "live", clock, start_s=5)
            run, end = s._run, clock.end
            s._run = lambda: None
            s.start(real.TEXT, real.ADAPTER.weather(), {"version_id": "house"}, None, {}, "soak")
            for stop_at in (START + faults["restart"][0] * MINUTE, end):
                clock.end = stop_at
                run()
                s.thread.join()
                need(s.book.rows("SELECT COUNT(*) FROM steps")[0][0] > 0, f"nothing was predicted: {s.text}")
                if stop_at != end:
                    s.close()  # the process ends, and another one starts on the same folder
                    s = clock.service = live.Live(real.ADAPTER, root / "live", clock, start_s=5)
                    run, s._run = s._run, lambda: None
                    s.open()
            first = min(minute_of(dt.datetime.fromisoformat(t)) for (t,) in s.book.rows("SELECT target FROM steps WHERE status != 'lead-in'"))
            need(first <= 6, f"the first decision is for minute {first}")
            got = soak_count.decisions(s.book, START.replace(second=0), range(first, days * 1440 - 1), live.WARM_MINUTES)
            of = got.pop("of")
            need(got["first_warm_minute"] is not None and live.WARM_MINUTES <= got["first_warm_minute"] <= 760, f"the first warm prediction is at minute {got['first_warm_minute']}")
            spans = {k: (a - (6 if k == "changed weather file" else 1), b + 12) for k, (a, b) in faults.items()}
            ends = [minute_of(dt.datetime.fromisoformat(t)) for (t,) in s.book.rows("SELECT MAX(target) FROM steps GROUP BY segment")]
            none = of["missing"] | of["withheld"]
            midnight = {n for n in none if not any(a <= n < b for a, b in spans.values())}
            loose = sorted(n for n in midnight if not any(0 <= n - e <= 5 for e in ends))
            need(not loose, f"minutes without a prediction and without a cause: {loose[:20]}")
            without = {k: {"missing": sum(a <= n < b for n in of["missing"]), "withheld": sum(a <= n < b for n in of["withheld"])} for k, (a, b) in spans.items()}
            need(without["full disk"]["missing"] >= 50 and without["changed weather file"]["missing"] >= 25, f"a made fault did not stop the predictions: {without}")
            for k in ("silent sensor", "silent sensor again"):
                need(set(range(*faults[k])) <= of["issued"], f"{k}: predictions of {sorted(set(range(*faults[k])) - of['issued'])[:10]} were not issued")
            kept = soak_count.readings_kept(clock.sent, held(*(root / "live").glob("inbox-*.db")), "after the run")
            score = s.score()
            segments = s.book.rows("SELECT COUNT(*) FROM segments")[0][0]
            took = sorted(ms for (ms,) in s.book.rows("SELECT step_ms FROM steps"))
            result = {"mode": "accelerated: the clock is made up", "simulated_minutes": days * 1440, "ran_s": round(time.perf_counter() - began), "segments": segments, "decisions": got, "without_by_fault": without, "of_them_between_segments": len(midnight), "readings_sent_and_found": kept, "faults": {k: list(v) for k, v in faults.items()}, "made": counts,
                      "score_of_the_last_day": score["points"], "minute_ms": {"p50": round(statistics.median(took), 1), "p99": round(took[int(0.99 * len(took))], 1), "max": round(took[-1], 1)}, "threads": threading.active_count(), "room": {k: s.room.usage()[k] for k in ("predictions_bytes", "readings_bytes", "reusable_bytes")}}
            result["recovery"] = recovery(s, clock, root)
            s.close()
        return result
    finally:
        shutil.rmtree(root, ignore_errors=True)  # made above


def recovery(s, clock, root: Path) -> dict:
    """Archive, second copy, cleanup while readings arrive, and everything back in a new folder."""
    clock.t += 5 * dt.timedelta(days=1)
    s._new_box([])
    names = [r["segment"] for r in s.room.segments()["segments"]]
    before = {n: live_storage.signature(s.book.rows, n) for n in names}
    (root / other_disk.SECOND).mkdir()
    with mock.patch.dict(os.environ, TWIN_ARCHIVE_COPY_DIR=str(root / other_disk.SECOND)):
        doc = s.room.export(names)
        s.room.set_policy(0, "soak", keep="recent", older_than_days=2)
        need(not s.room.plan()["segments"], "a plan lists segments without a second copy")
        copy = s.room.copy_archive(doc["archive_id"], "a made-up second disk", "soak")
        plan, sent, done = s.room.plan(), [], threading.Event()

        def readings():
            while not done.is_set():
                row = {"point": "zone_temp", "value": 21.0 + len(sent) / 1000, "event": (clock.now() - MINUTE + dt.timedelta(milliseconds=len(sent))).isoformat()}
                need(s.push([row])["new"] == 1, "a reading was not taken")
                sent.append(row)
        t = threading.Thread(target=readings)
        t.start()
        try:
            gone = s.room.apply(plan["plan_hash"], plan["confirm"], "soak")
        finally:
            done.set()
            t.join()
    need(sorted(gone["removed"]) == sorted(names) and not gone["files_kept"], f"the cleanup kept {gone}")
    need(len(sent) > 0, "no reading arrived during the cleanup")
    soak_count.readings_kept(sent, held(s.box), "after the cleanup")  # a file of a start that ended before a prediction may be there too; no cleanup lists it
    shutil.rmtree(root / "archives", ignore_errors=True)  # the made-up first disk is lost
    live_storage.read_back(root / other_disk.SECOND / "live" / doc["name"], root / "back")
    back = live.Live(None, root / "back", clock)
    back.open()
    try:
        need({n: live_storage.signature(back.book.rows, n) for n in names} == before, "the restored segments differ")
        soak_count.readings_kept(clock.sent, held(*(root / "back").glob("inbox-*.db")), "restored from the second copy")
    finally:
        back.close()
    return {"archive_bytes": doc["bytes"], "restored_for_the_copy": {k: copy["restored"][k] for k in ("segments", "steps", "truths")}, "removed": len(gone["removed"]), "readings_during_the_cleanup": len(sent), "restored_from_the_second_copy": len(names)}


def wall(minutes: int) -> dict:
    root, name = Path(tempfile.mkdtemp(prefix="twin-live-wall-")), "none"
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    env = {**os.environ, "TWIN_DB": str(root / "runs.db"), "TWIN_MODEL_DB": str(root / "models.db"), "TWIN_LIVE_DIR": str(root / "live")}
    base = f"http://127.0.0.1:{port}"

    def ask(path, body=None):
        r = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(r, timeout=60) as got:
            return json.load(got)
    log = open(root / "server.log", "w")
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "twin_server.api:app", "--port", str(port), "--no-access-log"], cwd=APP, env=env, stdout=log, stderr=log)
    try:
        for _ in range(120):
            try:
                ask("/health")
                break
            except OSError:
                time.sleep(0.5)
        now = dt.datetime.now(UTC).replace(second=5, microsecond=0)
        house = real.Building(now - 725 * MINUTE, 0)
        ask("/api/live/start", {"by": "soak"})
        history = [{**r, "receipt": r["event"]} for n in range(725) for r in house.rows(now - (725 - n) * MINUTE)]
        for at in range(0, len(history), 1000):
            ask("/api/live/readings", {"readings": history[at:at + 1000]})
        began, turn, sent, closed = time.time(), 0, 0, None
        while time.time() < began + 60 * minutes:
            t = dt.datetime.now(UTC)
            ask("/api/live/readings", {"readings": house.rows(t), "sent_at": t.isoformat()})
            sent += 1
            if closed is None and time.time() > began + 30 * minutes:
                closed = ask("/api/live/segment/close", {})["closing"]
            turn += 1
            time.sleep(max(0, began + 60 * turn - time.time()))
        name = ask("/api/live")["text"]
    finally:
        server.terminate()
        server.wait(30)
        log.close()
    try:
        book = live.Book(root / "live" / "live.db")
        rows = book.rows("SELECT segment, issue, target, status, warm, stored_after_s, step_ms FROM steps WHERE status = 'issued' ORDER BY issue")
        start = dt.datetime.fromtimestamp(began, UTC).replace(second=0, microsecond=0)
        targets = [round((dt.datetime.fromisoformat(r[2]) - start) / MINUTE) for r in rows]
        got = soak_count.decisions(book, start, range(min(targets, default=0), max(targets, default=0) + 1), live.WARM_MINUTES)
        got.pop("of")
        book.close()
        need(len(rows) > 0, f"nothing was predicted: {name}")
        after = sorted(r[5] for r in rows)
        issues = [dt.datetime.fromisoformat(r[1]) for r in rows]
        steps = [round((b - a).total_seconds() / 60) for a, b in zip(issues, issues[1:])]
        need(got["decided_in_two_segments"] == 0, "a minute was predicted twice")
        need(got["withheld"] == 0 and got["missing"] <= 5, f"minutes were not predicted: {got}")
        need(after[-1] < 60, f"a prediction was stored {after[-1]} s after its decision, so after its target")
        need(all(n == 1 for n in steps if n <= 1) and sum(n > 1 for n in steps) <= 1 and max(steps) <= 5, f"the schedule has other gaps than the one made: {steps}")
        need(len({r[0] for r in rows}) == 2, "the segment that was ended by hand has no successor")
        return {"mode": "wall clock: a real server and the real time, a made-up building", "minutes": minutes, "batches": sent, "decisions": got, "segments": 2, "largest_gap_minutes": max(steps),
                "stored_after_s": {"p50": statistics.median(after), "p95": after[int(0.95 * (len(after) - 1))], "max": after[-1]}, "ended_with": name}
    finally:
        shutil.rmtree(root, ignore_errors=True)  # made above


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=("accelerated", "wall"))
    ap.add_argument("out", type=Path)
    ap.add_argument("--days", type=int, default=4)
    ap.add_argument("--minutes", type=int, default=30)
    args = ap.parse_args()
    need(real.READY, "EnergyPlus 26.1 is not installed")
    need(args.mode == "wall" or args.days >= 3, "the faults need at least 3 days")
    got = accelerated(args.days) if args.mode == "accelerated" else wall(args.minutes)
    args.out.write_text(json.dumps(got, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(got, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
