"""Live sources: read only, every reading kept once and only added, and the same decisions as from a file with the same readings."""
from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path[:0] = [str(APP), str(APP / "examples" / "forecast"), str(APP / "examples" / "sources")]

import test_forecast as tf  # noqa: E402
import synthetic  # noqa: E402
from csv_folder import CsvFolderSource  # noqa: E402
from http_double import ExampleFramework, ExampleFrameworkSource, millis  # noqa: E402
from twin_server import forecast, inbox, telemetry  # noqa: E402

UTC, at = dt.timezone.utc, tf.at
HEAD = {"format": telemetry.FORMAT, "origin": "synthetic", "points": [{"point": "T", "kind": "observation", "twin": "zone.temp_c", "unit": "degC"}]}
F = {**HEAD, "points": [{**p, "unit": "degF"} if p["point"] in ("T", "SP") else p for p in tf.HEAD["points"]]}


class Clock:
    """A clock that only moves when somebody sleeps; `step` runs then, so that a source can grow."""

    def __init__(self, now=at(-1), step=lambda now: None):
        self.t, self.step = now, step

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += dt.timedelta(seconds=seconds)
        self.step(self.t)


class Rows:
    """A source that holds rows; the cursor is a position. A row is there once its receipt (or `there`) has passed."""

    def __init__(self, rows=(), header=HEAD, clock=None):
        self.header, self.rows, self.clock = header, list(rows), clock

    def poll(self, after_cursor, limit):
        visible = self.rows if self.clock is None else [r for r in self.rows if dt.datetime.fromisoformat(r.get("there") or r["receipt"]) <= self.clock.now()]
        start = after_cursor or 0
        page = visible[start:start + limit]
        return {"readings": [{k: v for k, v in r.items() if k != "there"} for r in page], "cursor": start + len(page), "more": start + len(page) < len(visible), "source_time": None}


def t_row(minute, value=20.0, late=0.0, **more):
    return tf.r("T", minute, value, late, **more)


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.opened = []
        self.addCleanup(lambda: [b.close() for b in self.opened])

    def box(self, name="inbox.db", header=HEAD, **more):
        box = inbox.Inbox(self.dir / name, header, **{"clock": Clock(at(100)), **more})
        self.opened.append(box)
        return box

    def readings(self, box):
        return [(d["row"]["point"], d["event"], d["row"].get("value"), d["row"].get("revision", 0)) for _, _, d in box.entries("reading")]


class BufferTests(Folder):
    def test_every_reading_once_also_when_a_page_or_the_source_repeats(self):
        box = self.box()
        source = Rows([t_row(0), t_row(0), t_row(1)])
        got = box.drain(source)
        self.assertEqual((got["new"], got["duplicates"]), (2, 1))
        self.assertEqual(box.drain(source)["new"], 0)
        size = box.count("cursor")
        self.assertEqual(box.drain(source)["new"], 0)
        self.assertEqual(box.count("cursor"), size)  # an empty poll leaves nothing behind

        class Stuck(Rows):
            def poll(self, after_cursor, limit):
                return {"readings": [t_row(2)], "cursor": 7, "more": True, "source_time": None}
        got = self.box("stuck.db").drain(Stuck())
        self.assertEqual((got["new"], got["pages"], got["notes"]), (1, 2, ["the source repeats a page"]))

    def test_a_correction_is_added_and_nothing_is_overwritten(self):
        box = self.box()
        box.drain(Rows([t_row(0, 20.0), t_row(0, 21.0, late=1, revision=1)]))
        self.assertEqual([r[2:] for r in self.readings(box)], [(20.0, 0), (21.0, 1)])
        for sql in ("UPDATE log SET doc = '{}'", "DELETE FROM log", "DELETE FROM log WHERE seq = 2", "INSERT OR REPLACE INTO log VALUES (2, 'reading', '', '{}', '')"):
            with self.subTest(sql), self.assertRaisesRegex(sqlite3.DatabaseError, "only added to"):
                box.db.execute(sql)
        self.assertEqual(box.verify()["entries"], box.head()[0])

    def test_verify_finds_a_change_a_gap_and_a_cut_end(self):
        box = self.box()
        box.drain(Rows([t_row(i) for i in range(5)]))
        head = box.head()
        box.verify(head)
        for name, sql, why in (("changed", "UPDATE log SET doc = replace(doc, '20.0', '25.0') WHERE seq = 3", "was changed"), ("gap", "DELETE FROM log WHERE seq = 3", "missing"),
                               ("cut", "DELETE FROM log WHERE seq >= 5", "cut off")):
            with self.subTest(name):
                copy = sqlite3.connect(self.dir / f"{name}.db")
                box.db.backup(copy)
                for trigger in ("no_update", "no_delete"):
                    copy.execute(f"DROP TRIGGER {trigger}")
                copy.execute(sql)
                copy.commit()
                copy.close()
                with self.assertRaisesRegex(RuntimeError, why):
                    self.box(f"{name}.db").verify(head)

    def test_the_header_belongs_to_the_inbox(self):
        self.box().close()
        self.box().verify()
        with self.assertRaisesRegex(ValueError, "another header"):
            self.box(header=F)
        with self.assertRaisesRegex(ValueError, "needs the header"):
            self.box("new.db", header=None)

    def test_who_says_when_a_reading_arrived(self):
        bare = {"point": "T", "event": at(1).isoformat(), "value": 1.0}
        box = self.box()
        box.drain(Rows([t_row(0), bare]))
        self.assertEqual([(d["receipt_kind"], d["receipt"]) for _, _, d in box.entries("reading")], [("source", at(0).isoformat()), ("observed", at(100).isoformat())])
        old = self.box("history.db", receipts="assumed")
        old.drain(Rows([bare]))
        self.assertEqual([(d["receipt_kind"], d["receipt"]) for _, _, d in old.entries("reading")], [("assumed", at(1).isoformat())])
        self.assertTrue(old.source().poll(at(1))[0]["receipt_assumed"])

    def test_impossible_clocks_are_kept_marked_and_wait_for_their_receipt(self):
        head = {**HEAD, "points": HEAD["points"] + [{"point": "W", "kind": "forecast", "twin": "weather.dry_bulb_c", "unit": "degC"}]}
        box = self.box(header=head)  # its clock says minute 100
        box.drain(Rows([tf.r("T", 50, 1.0, late=-10), tf.r("T", 200, 2.0), tf.r("T", 5, 3.0, late=195), tf.r("W", 200, 4.0, late=-150)], head))
        self.assertEqual([d.get("marks") for _, _, d in box.entries("reading")],
                         [["event after receipt"], ["event in the future", "receipt in the future"], ["receipt in the future"], None])
        view = box.source()
        self.assertEqual([r["value"] for r in view.poll(at(100))], [4.0])
        self.assertEqual([r["value"] for r in view.poll(at(200))], [2.0, 3.0])
        self.assertEqual([r["why"] for r in view.refused], ["arrived before it happened"])

    def test_local_times_and_both_clock_changes(self):
        local = lambda text, value, **more: {"point": "T", "event": text, "receipt": text, "value": value, **more}
        spring = [local("2026-03-08T01:59:00", 1.0), local("2026-03-08T02:30:00", 2.0), local("2026-03-08T03:00:00", 3.0)]
        autumn = [local("2026-11-01T00:59:00", 4.0), local("2026-11-01T01:30:00", 5.0), local("2026-11-01T01:30:00", 6.0, fold=0),
                  local("2026-11-01T01:30:00", 7.0, fold=1), local("2026-11-01T01:30:00-05:00", 6.0), local("2026-11-01T02:00:00", 8.0)]
        clock = Clock(dt.datetime(2026, 12, 1, tzinfo=UTC))
        box = self.box(header={**HEAD, "tz": "America/Chicago"}, clock=clock)
        box.drain(Rows(spring + autumn))
        times = {d["row"]["value"]: d["event"][5:16] for _, _, d in box.entries("reading")}
        self.assertEqual(times, {1.0: "03-08T07:59", 3.0: "03-08T08:00", 4.0: "11-01T05:59", 6.0: "11-01T06:30", 7.0: "11-01T07:30", 8.0: "11-01T08:00"})
        why = [d["why"] for _, _, d in box.entries("refused")]
        self.assertIn("does not exist", why[0])
        self.assertIn("happened twice", why[1])
        self.assertEqual(len(why), 2)
        self.assertEqual(box.count(), 6)  # 01:30-05:00 is the same reading as 01:30 fold 0
        no_zone = self.box("nozone.db", clock=clock)
        self.assertEqual(no_zone.drain(Rows([local("2026-07-15T12:00:00", 1.0)]))["refused"], 1)
        self.assertIn("names no time zone", next(no_zone.entries("refused"))[2]["why"])
        self.assertEqual(len(box.source().refused), 2)

    def test_units_are_converted_by_the_trace_code(self):
        box = self.box(header=F)
        box.drain(Rows([tf.r("T", 0, 68.0)], F))
        known = telemetry.Known(box.source().header, {"T": "degC"})
        known.accept(box.source().poll(at(1)))
        self.assertAlmostEqual(known.newest("T", at(1))["value"], 20.0)
        self.assertEqual(next(box.entries("reading"))[2]["row"]["value"], 68.0)  # kept as the device said it

    def test_a_source_that_restarts(self):
        box = self.box()
        box.drain(Rows([t_row(i) for i in range(3)]))

        class Smaller(Rows):
            def poll(self, after_cursor, limit):
                return {"readings": [t_row(2), t_row(3)], "cursor": 2, "more": False, "source_time": None}
        got = box.drain(Smaller())
        self.assertEqual((got["new"], got["duplicates"], box.cursor), (1, 1, 2))
        self.assertIn("went back from cursor 3 to 2", next(box.entries("note"))[2]["note"])

        class Forgot(Rows):
            def poll(self, after_cursor, limit):
                if after_cursor is not None:
                    raise inbox.CursorLost("gone")
                return super().poll(after_cursor, limit)
        got = box.drain(Forgot([t_row(i) for i in range(5)]))
        self.assertEqual((got["new"], got["duplicates"], got["notes"], box.count()), (1, 4, ["the source restarted"], 5))

    def test_limits_are_plain_errors_and_keep_nothing_half(self):
        class Flood(Rows):
            def poll(self, after_cursor, limit):
                return {"readings": self.rows, "cursor": 1, "more": False, "source_time": None}
        rows = [t_row(i) for i in range(20)]
        for more, error, why in (({"max_poll_rows": 10}, inbox.SourceFailed, "at most 10"), ({"max_poll_bytes": 500}, inbox.SourceFailed, "at most 500"),
                                 ({"max_readings": 10}, inbox.Overfull, "holds 10 readings"), ({"max_bytes": 1}, inbox.Overfull, "of at most 1; nothing of this page was kept")):
            with self.subTest(why=why):
                box = self.box(f"{next(iter(more))}.db", **more)
                with self.assertRaisesRegex(error, why):
                    box.drain(Flood(rows))
                self.assertEqual((box.count(), box.cursor), (0, None))
                box.verify()
        box = self.box("backlog.db", max_poll_rows=2)
        got = box.drain(Rows(rows), max_pages=3)
        self.assertEqual((got["new"], got["backlog"]), (6, True))
        self.assertEqual(box.drain(Rows(rows))["new"], 14)


class OrderTests(Folder):
    def newest(self, box):
        known = telemetry.Known(telemetry.Header(HEAD), {"T": "degC"})
        known.accept(box.source().poll(at(10)))
        return known.newest("T", at(5))["value"]

    def test_a_correction_counts_the_same_in_one_page_and_in_two(self):
        rows = [{"point": "T", "event": at(1).isoformat(), "value": v} for v in (20.0, 21.0)]
        for name, pages in (("one", [rows]), ("two", [rows[:1], rows[1:]])):
            clock = Clock(at(3))
            box = self.box(f"{name}.db", clock=clock)
            for i, page in enumerate(pages):
                box.ingest({"readings": page, "cursor": i})
                clock.sleep(5)
            self.assertEqual(self.newest(box), 21.0, name)

    def test_refused_rows_count_towards_the_limit(self):
        box = self.box(clock=Clock(at(100)), max_readings=10)
        bad = [{"point": "nobody", "event": at(i).isoformat(), "value": 1.0} for i in range(5)]
        box.ingest({"readings": [*(t_row(i, i) for i in range(5)), *bad], "cursor": 1})
        with self.assertRaisesRegex(inbox.Overfull, "refused ones included"):
            box.ingest({"readings": [t_row(20)], "cursor": 2})
        self.assertEqual(box.source().count, 10)

    def test_a_clock_that_is_set_back_during_the_read_is_waited_for(self):
        clock = Clock(at(0))
        class Back(Rows):
            def poll(self, after_cursor, limit):
                if clock.now() >= at(1) and not hasattr(self, "done"):
                    self.done, clock.t = True, clock.t - dt.timedelta(seconds=2)
                return super().poll(after_cursor, limit)
        loop = inbox.follow(Back([], clock=clock), self.box(clock=clock), clock, first=at(1), minutes=3)
        self.assertEqual([d["status"] for d, _ in loop], ["on time"] * 3)

    def test_a_reading_taken_in_while_the_clock_was_ahead_is_not_lost(self):
        clock = Clock(at(1000))
        box, row = self.box(clock=clock), {"point": "T", "event": at(0).isoformat(), "value": 20.0}
        box.ingest({"readings": [row], "cursor": 1})
        clock.t = at(1)
        self.assertEqual([box.ingest({"readings": [row], "cursor": i})["new"] for i in (2, 3)], [1, 0])
        self.assertEqual(self.newest(box), 20.0)


class CrashTests(Folder):
    ROWS = [t_row(i, float(i)) for i in range(7)]

    def reference(self):
        box = self.box("reference.db", max_poll_rows=3)
        box.drain(Rows(self.ROWS))
        return self.readings(box)

    def test_a_crash_at_every_write_neither_loses_nor_doubles(self):
        want, seen = self.reference(), []
        probe = self.box("probe.db", max_poll_rows=3, fault=seen.append)
        probe.drain(Rows(self.ROWS))
        probe.decide(at(99))
        self.assertEqual(set(seen), {"begin", "row", "cursor", "commit", "committed", "decision"})
        for stop in range(len(seen)):
            with self.subTest(stop=stop, at=seen[stop]):
                count = iter(range(len(seen)))

                def fail(_):
                    if next(count, -1) == stop:
                        raise KeyboardInterrupt
                box = self.box(f"c{stop}.db", max_poll_rows=3, fault=fail)
                with self.assertRaises(KeyboardInterrupt):
                    box.drain(Rows(self.ROWS))
                    box.decide(at(99))
                box.close()
                box = self.box(f"c{stop}.db", max_poll_rows=3)
                self.assertEqual(len(self.readings(box)), box.cursor or 0)
                box.verify()
                box.drain(Rows(self.ROWS))
                self.assertEqual(self.readings(box), want)
                box.verify()

    def test_a_process_that_dies_in_the_middle_of_a_write(self):
        want = self.reference()
        for where, kept in (("row", 3), ("cursor", 3), ("commit", 3), ("committed", 6)):
            with self.subTest(where):
                code = f"""
import os, sys
sys.path[:0] = [{str(APP)!r}, {str(Path(__file__).parent)!r}]
import test_live_sources as t
pages = []
def die(at):
    pages.append(1) if at == 'begin' else None
    if at == {where!r} and len(pages) == 2:
        os._exit(7)
t.inbox.Inbox({str(self.dir / f'{where}.db')!r}, t.HEAD, clock=t.Clock(t.at(100)), max_poll_rows=3, fault=die).drain(t.Rows(t.CrashTests.ROWS))
"""
                done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
                self.assertEqual(done.returncode, 7, done.stderr[-2000:])
                box = self.box(f"{where}.db", max_poll_rows=3)
                self.assertEqual((box.count(), box.cursor), (kept, kept))
                box.verify()
                box.drain(Rows(self.ROWS))
                self.assertEqual(self.readings(box), want)


class ScaleTests(Folder):
    def test_two_processes_read_while_one_writes(self):
        self.box(max_poll_rows=50).close()
        code = f"""
import sys, time
sys.path[:0] = [{str(APP)!r}]
from twin_server import inbox
seen, checks, deadline = 0, 0, time.time() + 90
while seen < 2000 and time.time() < deadline:
    box = inbox.Inbox({str(self.dir / 'inbox.db')!r}, readonly=True)
    box.db.execute('BEGIN')
    n, cursor = box.count(), box.cursor or 0
    box.verify()
    box.db.execute('COMMIT')
    assert n == cursor and n >= seen, (n, cursor, seen)
    seen, checks = n, checks + 1
    box.close()
print(seen, checks)
"""
        readers = [subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
        try:
            box = self.box(max_poll_rows=50)
            source = Rows([t_row(i / 100, i) for i in range(2000)])
            while box.drain(source, max_pages=1)["backlog"]:
                time.sleep(0.005)
            for reader in readers:
                out, err = reader.communicate(timeout=120)
                self.assertEqual(reader.returncode, 0, err[-2000:])
                self.assertEqual(out.split()[0], "2000")
        finally:
            for reader in readers:
                if reader.poll() is None:
                    reader.kill()
                    reader.communicate()
        with self.assertRaises(sqlite3.OperationalError):
            self.box(header=None, readonly=True).db.execute("INSERT INTO log VALUES (99999, 'note', '', '{}', '')")

    def test_a_cursor_through_100000_readings(self):
        box = self.box(clock=Clock(at(100_000)))
        source = Rows([t_row(i, i % 30) for i in range(100_000)])
        began = time.perf_counter()
        while box.drain(source)["backlog"]:
            pass
        taken, size = time.perf_counter() - began, sum(p.stat().st_size for p in self.dir.glob("inbox.db*"))
        began = time.perf_counter()
        self.assertEqual(box.drain(source)["new"], 0)
        idle = time.perf_counter() - began
        began = time.perf_counter()
        box.verify()
        checked = time.perf_counter() - began
        began = time.perf_counter()
        self.assertEqual(len(box.source().poll(at(100_000))), 100_000)
        viewed = time.perf_counter() - began
        print(f"\n100000 readings: taken in {taken:.1f} s, {size / 1e6:.0f} MB ({size / 1e5:.0f} B each), idle poll {idle * 1000:.0f} ms, verify {checked:.1f} s, view {viewed:.1f} s", file=sys.stderr)
        self.assertEqual((box.count(), box.cursor), (100_000, 100_000))
        self.assertLess(size, 100_000_000)
        self.assertLess(idle, 2)


class PaceTests(Folder):
    def test_on_time_late_and_missed_minutes(self):
        clock = Clock(at(-1))
        box = self.box(clock=clock)
        source = Rows([t_row(i, i, late=0.1) for i in range(10)], clock=clock)
        loop = inbox.follow(source, box, clock, first=at(1), minutes=6)
        doc, got = next(loop)
        self.assertEqual((doc["status"], doc["issued_at_wall"], [r["value"] for r in got]), ("on time", at(1).isoformat(), [0]))
        clock.t = at(3) + dt.timedelta(seconds=30)  # the program was busy
        self.assertEqual([next(loop)[0]["status"] for _ in range(3)], ["missed", "on time", "on time"])
        self.assertEqual([(d["minute"], d["status"], d["late_s"]) for d in box.decisions()],
                         [(at(1).isoformat(), "on time", 0.0), (at(2).isoformat(), "missed", 90.0), (at(3).isoformat(), "on time", 30.0), (at(4).isoformat(), "on time", 0.0)])
        clock.t = at(60)
        again = inbox.Follower(source, box, clock)
        self.assertEqual(again.reach(at(2))["status"], "missed")  # also when asked again
        self.assertEqual(again.reach(at(5))["status"], "missed")  # a minute nobody decided in time
        with self.assertRaisesRegex(ValueError, "before its minute"):
            box.decide(at(70))

    def test_a_forecast_step_made_late_is_missed_and_not_issued(self):
        clock = Clock(at(-1))
        box = self.box(clock=clock, header=F)
        follower = inbox.Follower(Rows([tf.r("OA", i, 30.0) for i in range(-1, 20)], F, clock), box, clock)
        records = []

        def keep(k, record, chain, ms):
            records.append(record)
            if k == 8:
                clock.t = at(8) + dt.timedelta(seconds=150)
        box_run(follower, keep, inbox.LiveForecaster)
        self.assertEqual([(r["k"], r["status"]) for r in records[5:12]], [(5, "issued"), (6, "issued"), (7, "issued"), (8, "issued"), (9, "withheld"), (10, "issued"), (11, "issued")])
        self.assertIn("missed", records[9]["why"][0])
        self.assertEqual(box.decision(at(9))["status"], "missed")

    def test_a_source_clock_that_differs_is_said(self):
        class Fast(Rows):
            def poll(self, after_cursor, limit):
                return {**super().poll(after_cursor, limit), "source_time": at(130).isoformat()}
        self.assertEqual(self.box().drain(Fast([t_row(0)]))["notes"], ["the source clock differs by 1800 s"])

    def test_a_silent_or_broken_source_is_said(self):
        clock = Clock(at(-1))
        box = self.box(clock=clock)

        class Broken(Rows):
            def poll(self, after_cursor, limit):
                if clock.now() > at(2):
                    raise OSError("no route")
                return super().poll(after_cursor, limit)
        docs = [doc for doc, _ in inbox.follow(Broken([t_row(0)], clock=clock), box, clock, first=at(1), minutes=4)]
        self.assertEqual([d["silent_s"] for d in docs], [5.0, 65.0, 125.0, 185.0])  # taken in 5 s before the first minute
        self.assertIn("could not be read: OSError", docs[-1]["problems"][0])
        self.assertEqual(docs[0]["problems"], [])

    def test_a_reading_that_is_taken_in_later_is_not_shown_to_an_earlier_minute(self):
        clock = Clock(at(-1))
        box = self.box(clock=clock)
        # Sent at minute 4, although the source says it arrived at minute 1.
        source = Rows([t_row(0, 1.0), t_row(1, 2.0, there=at(4).isoformat()), t_row(3, 3.0)], clock=clock)
        source.rows.sort(key=lambda r: r.get("there") or r["receipt"])
        live = [[r["value"] for r in got] for _, got in inbox.follow(source, box, clock, first=at(1), minutes=5)]
        self.assertEqual(live, [[1.0], [], [3.0], [2.0], []])
        view = box.source()
        self.assertEqual([[r["value"] for r in view.poll(at(k))] for k in range(1, 6)], live)

    def test_without_a_receipt_it_is_the_time_it_was_seen_here(self):
        clock = Clock(at(-1))
        box = self.box(clock=clock)
        source = Rows([{"point": "T", "event": at(0).isoformat(), "value": 1.0, "there": (at(0) + dt.timedelta(seconds=30)).isoformat()}], clock=clock)
        got = [[r["receipt"] for r in rows] for _, rows in inbox.follow(source, box, clock, first=at(1), minutes=2)]
        self.assertEqual(got, [[at(1) - dt.timedelta(seconds=5)], []])

    def test_sources_have_no_way_to_write(self):
        for kind in (CsvFolderSource, ExampleFrameworkSource):
            with self.subTest(kind.__name__):
                self.assertEqual([n for n in dir(kind) if not n.startswith("_")], ["poll"])
                source = kind(self.dir, HEAD) if kind is CsvFolderSource else kind("http://127.0.0.1:1", HEAD, [])
                self.assertEqual([n for n in vars(source) if not n.startswith("_")], ["header"])
        server = ExampleFramework(lambda: at(0))
        self.addCleanup(server.close)
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            with self.subTest(method), self.assertRaises(urllib.error.HTTPError) as refused:
                urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(server.url + "/api/history", data=b"{}", method=method), timeout=10)
            refused.exception.close()
            self.assertEqual(refused.exception.code, 501)


def box_run(source, keep, kind=forecast.Forecaster):
    """Twenty-five minutes of a forecast with the test double."""
    cfg = {**forecast.DEFAULTS, "weather": "persistence", "intervals": 20, "lead_in_minutes": 5, "first_issue_at": at(5).isoformat()}
    table = {"points": [{"name": "zone.temp_c", "direction": "output", "unit": "degC", "value_type": "number", "writable": False, "variable": "x", "key": "y"},
                        {"name": "zone.setpoint_c", "direction": "input", "unit": "degC", "value_type": "number", "writable": True, "low": 10, "high": 30, "senses": "zone.temp_c", "actuator": ["a", "b", "c"]},
                        {"name": "weather.dry_bulb_c", "direction": "input", "unit": "degC", "value_type": "number", "writable": True, "low": -60, "high": 60, "actuator": ["w", "b", "c"]}], "profile": "generic"}
    planned = {"config": cfg, "begin": at(0).isoformat(), "first": at(5).isoformat(), "utc_offset_h": 0, "table": table, "bindings": telemetry.bind(source.header, table["points"]), "targets": ["T"],
               "weather_points": {"observation": {"dry_bulb_c": "OA"}, "forecast": {}}}
    with mock.patch.object(forecast, "made_weather", lambda epw, v: b"w"), mock.patch.object(forecast.model, "live_idf", lambda text, day: text):
        kind(tf.Box(), "text", b"epw", source, {}, planned).run(keep)


# --- the same made trace through a file, the framework double and a CSV folder ------------------------------------
def arrival(row):
    return dt.datetime.fromisoformat(row.get("receipt") or row["event"])


class FrameworkFeed:
    def __init__(self, test, header, rows, clock):
        items = [{"point_id": "dev/" + r["point"], "time_ms": millis(dt.datetime.fromisoformat(r["event"])), "value": r["value"], "received_ms": millis(arrival(r)), "arrived_ms": millis(arrival(r)),
                  "status": "fault" if r.get("quality") == "bad" else "ok", "rev": r.get("revision", 0)} for r in rows]
        self.server = ExampleFramework(clock.now, items)
        test.addCleanup(self.server.close)
        self.source = ExampleFrameworkSource(self.server.url, header, [{**p, "id": "dev/" + p["point"]} for p in header["points"]])
        clock.step = lambda now: None


class CsvFeed:
    """Writes the rows into files of 200 lines as the clock reaches their arrival; the last line is at first only half there."""

    def __init__(self, test, header, rows, clock):
        self.dir = Path(tempfile.mkdtemp(dir=test.dir))
        self.waiting, self.written = sorted(rows, key=arrival), 0
        self.source = CsvFolderSource(self.dir, header)
        clock.step = self.grow
        self.grow(clock.now())

    def grow(self, now):
        while self.waiting and arrival(self.waiting[0]) <= now:
            row = self.waiting.pop(0)
            path = self.dir / f"part{self.written // 200:04d}.csv"
            with path.open("a", encoding="utf-8", newline="") as f:
                if self.written % 200 == 0:
                    f.write("point,event,receipt,value,quality,revision\n")
                line = ",".join("" if row.get(k) is None else str(row[k]) for k in ("point", "event", "receipt", "value", "quality", "revision")) + "\n"
                f.write(line[:7])
                f.flush()
                self.source.poll(None, 1)  # reading a half line must be harmless
                f.write(line[7:])
            self.written += 1


class SameDecisionTests(Folder):
    def live(self, feed, header, rows, run, name, first_clock):
        clock = Clock(first_clock)
        fed = feed(self, header, rows, clock)
        box = self.box(f"{name}.db", header=fed.source.header, clock=clock, max_poll_rows=97)
        follower = inbox.Follower(fed.source, box, clock)
        result = run(follower, inbox.LiveForecaster)
        box.verify()
        self.assertEqual({d["status"] for d in box.decisions()}, {"on time"})
        return result, box

    def test_the_test_double(self):
        rows = [tf.r("OA", i, 30.0 + 0.1 * i) for i in range(-1, 30)] + [tf.r("T", i, 70.0 + 0.1 * i, late=0.1) for i in range(30)] + [
            tf.r("SP", 2, 64.4), tf.r("SP", 7, 210.0), tf.r("SP", 12, None), tf.r("SP", 14, 68.0, late=3), tf.r("T", 8, 90.0, late=4.5, revision=1),
            tf.r("T", 9, 40.0, late=0.3, quality="bad", revision=1), tf.r("T", 5, 70.5, late=0.1), tf.r("OA", 6, 20.0, late=9, revision=1)]
        rows.sort(key=arrival)

        def run(source, kind=forecast.Forecaster):
            records = []
            box_run(source, lambda k, record, chain, ms: records.append({**record, "chain": chain}), kind)
            return records

        want = run(telemetry.MemorySource(F, rows))
        self.assertEqual(len(want), 25)
        self.assertEqual(want[12]["commands"]["zone.setpoint_c"]["rule"], "released by the controller")
        for name, feed in (("framework", FrameworkFeed), ("csv", CsvFeed)):
            with self.subTest(name):
                got, box = self.live(feed, F, rows, run, name, at(-2))
                self.assertEqual(got, want)
                self.assertEqual(run(box.source()), want)  # and again from what is kept

    @unittest.skipUnless(tf.READY, "EnergyPlus 26.1 is not installed")
    def test_energyplus(self):
        lead, count = 20, 15
        head, rows, _ = synthetic.make(tf.ADAPTER, 3, "07-15", lead, count)
        begin, first = synthetic.window("07-15", lead)

        def run(source, kind=forecast.Forecaster):
            records = []
            plan_from = telemetry.MemorySource(head, rows)  # which points there are; a live program plans from what has arrived
            planned = forecast.plan(tf.ADAPTER, tf.MODEL, tf.ADAPTER.weather(), plan_from, {"first_issue_at": first.isoformat(), "lead_in_minutes": lead, "intervals": count})
            kind(tf.ADAPTER, tf.MODEL, tf.ADAPTER.weather(), source, {}, planned).run(lambda k, record, chain, ms: records.append({**record, "chain": chain}))
            return records

        want = run(telemetry.MemorySource(head, rows))
        self.assertEqual(len(want), lead + count)
        for name, feed in (("framework", FrameworkFeed), ("csv", CsvFeed)):
            with self.subTest(name):
                got, _ = self.live(feed, head, rows, run, name, begin - dt.timedelta(minutes=12))
                self.assertEqual([r["chain"] for r in got], [r["chain"] for r in want])
                self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main()
