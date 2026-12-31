import contextlib
import datetime as dt
import json
import sys
import tempfile
import threading
from unittest import mock
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin
from repo_paths import APP
sys.path.insert(0, str(APP))
from twin_server import ahead, live

NOW = dt.datetime(2026, 1, 12, 15, tzinfo=dt.timezone.utc)
HEADER = live.HEADER

class ForecastReview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.rows = []
        self.s = SimpleNamespace(folder=Path(temp.name), gate=threading.RLock(), box=Path(temp.name) / "inbox.db", settings={"header": HEADER}, setup="A",
            base=SimpleNamespace(now=lambda: NOW), _carried=lambda since, box=None: self.rows)
        self.a = ahead.LookAhead(self.s)

    def keep(self, setup, issue, names=("zone_temp",), unit="degC"):
        item = {"last": 25, "ahead": [{"minutes": 5, "at": (issue + dt.timedelta(minutes=5)).isoformat(), "value": 26, "simulated": 24}]}
        self.a._keep(setup, {"issue_at": issue.isoformat(), "targets": {n: item for n in names}, "units": {n: unit for n in names}})

    def test_one_issue_many_points_and_repeats_cannot_verdict(self):
        issue = NOW - dt.timedelta(minutes=10)
        for _ in range(20):
            self.keep("A", issue, tuple(str(n) for n in range(20)))
        with contextlib.closing(self.a._db()) as db, db:
            db.execute("UPDATE points SET judged=1, measured=27")
        with mock.patch.object(self.a, "judge"):
            scores = self.a.score()
        self.assertEqual(len(scores), 20)
        self.assertTrue(all(x["issue_times"] == 1 and x["scored"] == 1 and x["verdict"].startswith("too few") for x in scores))

    def test_setup_switch_and_revision(self):
        issue = NOW - dt.timedelta(minutes=10)
        target = issue + dt.timedelta(minutes=5)
        self.keep("A", issue)
        self.s.setup = "B"
        self.rows = [{"event": target.isoformat(), "receipt": target.isoformat(), "point": "zone_temp", "value": 27, "unit": "degC", "quality": "good", "revision": 0}]
        self.a.judge()
        with contextlib.closing(self.a._db()) as db:
            self.assertEqual(db.execute("SELECT measured, judged FROM points").fetchone(), (None, 0))
        self.s.setup = "A"
        self.rows[0]["value"] = 28
        self.a.judge()
        self.rows.append({**self.rows[0], "value": None, "quality": "bad", "revision": 1})
        self.a.judge()
        with contextlib.closing(self.a._db()) as db:
            self.assertIsNone(db.execute("SELECT measured FROM points").fetchone()[0])

    def test_late_reading_replaces_expired_missing_result_within_revision_window(self):
        issue = NOW - dt.timedelta(hours=8)
        target = issue + dt.timedelta(minutes=5)
        self.keep("A", issue)
        self.a.judge()
        with contextlib.closing(self.a._db()) as db:
            self.assertEqual(db.execute("SELECT measured, judged FROM points").fetchone(), (None, 1))
        self.rows = [{"event": target.isoformat(), "receipt": NOW.isoformat(), "point": "zone_temp",
                      "value": 27, "unit": "degC", "quality": "good", "revision": 0}]
        self.a.judge()
        with contextlib.closing(self.a._db()) as db:
            self.assertEqual(db.execute("SELECT measured, judged FROM points").fetchone(), (27, 1))

    def test_units_loaded_once_per_look_not_per_point(self):
        issue = NOW - dt.timedelta(minutes=10)
        self.keep("A", issue, tuple(str(n) for n in range(55)))
        with mock.patch.object(ahead.json, "loads", wraps=json.loads) as loads, mock.patch.object(self.a, "judge"):
            self.a.score()
        self.assertEqual(loads.call_count, 1)

    def test_judge_builds_one_known_for_repeated_unit_maps(self):
        issue = NOW - dt.timedelta(minutes=10)
        for n in range(55):
            self.keep("A", issue - dt.timedelta(minutes=n))
        self.rows = [{"event": (issue + dt.timedelta(minutes=5)).isoformat(), "receipt": NOW.isoformat(),
                      "point": "zone_temp", "value": 27, "unit": "degC", "quality": "good", "revision": 0}]
        known = ahead.telemetry.Known
        with mock.patch.object(ahead.telemetry, "Known", wraps=known) as factory:
            self.a.judge()
        self.assertEqual(factory.call_count, 1)
