"""False evidence that the soak has to notice. Made rows, no EnergyPlus."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import unittest
import zlib

import soak_count
from soak_count import MINUTE, Wrong

START = dt.datetime(2026, 1, 12, 15, 0, tzinfo=dt.timezone.utc)
QUIET = range(740, 760)


class Book:
    """One segment without a lead-in from minute 0, and a second one from minute 770 that repeats 730 minutes first."""

    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("CREATE TABLE segments (segment, doc); CREATE TABLE steps (segment, k, target, status, warm, doc)")
        self.segment("one", 0, 0, 769)
        self.segment("two", 770, 730, 60)

    def segment(self, name, first, lead, count):
        self.db.execute("INSERT INTO segments VALUES (?, ?)", (name, json.dumps({"lead_in_minutes": lead, "first_issue_at": (START + (first - 1) * MINUTE).isoformat()})))
        for k in range(lead + count):
            self.db.execute("INSERT INTO steps VALUES (?, ?, ?, ?, ?, ?)", (name, k, (START + (first + k - lead) * MINUTE).isoformat(), "lead-in" if k < lead else "issued", int(k >= 720), zlib.compress(b'{"why": []}')))

    def rows(self, sql, *a):
        return self.db.execute(sql, a).fetchall()

    def spoil(self, sql, *a):
        assert self.db.execute(sql, a).rowcount == 1

    def count(self):
        return soak_count.decisions(self, START, range(0, 830), 720)


class Decisions(unittest.TestCase):
    def setUp(self):
        self.book = Book()
        self.addCleanup(self.book.db.close)

    def test_a_sound_run(self):
        got = self.book.count()
        self.assertEqual({k: got[k] for k in ("minutes", "issued", "withheld", "missing", "warm", "first_warm_minute", "decided_in_two_segments")},
                         {"minutes": 830, "issued": 829, "withheld": 0, "missing": 1, "warm": 109, "first_warm_minute": 720, "decided_in_two_segments": 0})
        self.assertEqual(got["of"]["missing"], {769})
        self.assertLessEqual(set(QUIET), got["of"]["issued"])

    def test_one_withheld_minute_while_a_sensor_is_silent_is_no_prediction(self):
        self.book.spoil("UPDATE steps SET status = 'withheld', doc = ? WHERE segment = 'one' AND k = 750", zlib.compress(b'{"why": ["weather.dry_bulb_c is older than 3600 s"]}'))
        got = self.book.count()
        self.assertEqual((got["issued"], got["withheld"], got["missing"], got["warm"]), (828, 1, 1, 108))
        self.assertEqual(got["withheld_because"], {"weather.dry_bulb_c is older than 3600 s": 1})
        self.assertEqual(set(QUIET) - got["of"]["issued"], {750})

    def test_the_first_warm_minute_is_checked_and_not_assumed(self):
        for name, sql in (("a cold minute says warm", "UPDATE steps SET warm = 1 WHERE segment = 'one' AND k = 700"), ("a warm minute says cold", "UPDATE steps SET warm = 0 WHERE segment = 'two' AND k = 740"),
                          ("a minute of the lead-in counts", "UPDATE steps SET status = 'issued' WHERE segment = 'two' AND k = 729"), ("a minute was not simulated", "DELETE FROM steps WHERE segment = 'one' AND k = 300"),
                          ("a target of another minute", "UPDATE steps SET target = '2026-01-13T03:00:30+00:00' WHERE segment = 'one' AND k = 720"), ("a state that nobody knows", "UPDATE steps SET status = 'done' WHERE segment = 'one' AND k = 5")):
            with self.subTest(name):
                book = Book()
                book.spoil(sql)
                with self.assertRaises(Wrong):
                    book.count()
                book.db.close()

    def test_a_minute_of_two_segments_counts_once(self):
        self.book.segment("three", 760, 0, 5)
        got = self.book.count()
        self.assertEqual((got["issued"], got["decided_in_two_segments"]), (829, 5))


class Readings(unittest.TestCase):
    sent = [{"point": "zone_temp", "event": (START + n * MINUTE).isoformat(), "value": 20.0 + n} for n in range(9)]

    def test_the_same_readings_in_any_order_and_twice(self):
        self.assertEqual(soak_count.readings_kept(self.sent, [*reversed(self.sent), self.sent[0]], "x"), 9)

    def test_a_lost_reading_is_not_made_up_for_by_another_row(self):
        for name, held in (("lost", self.sent[1:]), ("replaced", [*self.sent[1:], {**self.sent[1], "event": (START + 30 * MINUTE).isoformat()}]),
                           ("another value", [{**self.sent[0], "value": 21.5}, *self.sent[1:]]), ("another revision", [{**self.sent[0], "revision": 1}, *self.sent[1:]]), ("one too many", [*self.sent, {**self.sent[0], "point": "outdoor_temp"}])):
            with self.subTest(name), self.assertRaises(Wrong):
                soak_count.readings_kept(self.sent, held, "x")


if __name__ == "__main__":
    unittest.main()
