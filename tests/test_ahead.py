"""Looks ahead of the live predictions with real EnergyPlus: kept, compared with later readings, and without any effect on the prediction of each minute."""
import datetime as dt
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
import test_live as tl  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from twin_server import ahead, api, live  # noqa: E402

UTC, MINUTE = tl.UTC, tl.MINUTE
START = dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC)


@unittest.skipUnless(tl.READY, "EnergyPlus 26.1 is not installed")
class AheadTests(tl.LiveCase):
    def ready(self, history=180, **building):
        clock = tl.Building(START, history + 200)
        s = self.begin(clock)
        self.history(clock, history)
        a = ahead.LookAhead(s)
        self.addCleanup(a.close)
        return a, s, clock

    def made(self, a, **asked):
        a.start(**asked)
        a.thread.join(120)
        self.assertEqual((a.state, a.why), ("idle", None))
        return a.status()

    def test_a_look_is_kept_and_compared_with_what_came_after(self):
        a, s, clock = self.ready()
        got = self.made(a, minutes=60)
        newest = got["newest"]
        self.assertEqual([x["minutes"] for x in newest["targets"]["zone_temp"]["ahead"]], [1, 5, 15, 30, 60])
        self.assertEqual([(x["waiting"], x["scored"]) for x in got["score"]], [(1, 0)] * 5)
        self.assertFalse(newest["warm"])  # three hours are no twelve
        self.history(clock, 30)
        after = a.status()
        self.assertEqual([(x["minutes"], x["waiting"], x["scored"]) for x in after["score"]], [(1, 0, 1), (5, 0, 1), (15, 0, 1), (30, 1, 0), (60, 1, 0)])
        self.assertEqual(after["newest"], newest)  # what was said stays
        self.assertTrue(after["score"][0]["verdict"].startswith("too few"))
        self.assertIsNone(s.book.newest_of(s.setup))  # nothing in the tables of the live prediction

    def test_the_thermostat_switches_in_the_look(self):
        a, _, clock = self.ready()
        rule = {"point": "zone_temp", "band": 0.4, "setpoints": [{"at": START.isoformat(), "heat": 20.0, "cool": 26.0}]}
        got = self.made(a, minutes=120, commands=rule)
        self.assertIn("thermostat, by the predicted temperature", got["newest"]["assumed"]["commands"]["unit_enable"])
        values = got["newest"]["targets"]["zone_temp"]["values"]
        held = self.made(a, minutes=120)["newest"]["targets"]["zone_temp"]["values"]
        rise = lambda v: max(v[i] - min(v[:i + 1]) for i in range(len(v)))
        fall = lambda v: max(max(v[:i + 1]) - v[i] for i in range(len(v)))
        self.assertGreater(rise(values), 0.5)  # the unit starts, and stops again
        self.assertGreater(fall(values), 0.5)
        self.assertLess(min(rise(held), fall(held)), 0.5)  # held: one way only

    def test_a_silent_sensor_is_counted_and_not_filled(self):
        a, s, clock = self.ready()
        clock.change = lambda minute, rows: rows[1:]
        self.history(clock, 1)
        self.made(a, minutes=5)
        self.history(clock, 30)
        self.assertEqual([(x["waiting"], x["without_reading"]) for x in a.score()], [(1, 0), (1, 0)])
        with mock.patch.object(ahead, "GIVE_UP", 10 * MINUTE):
            self.assertEqual([(x["waiting"], x["without_reading"], x["scored"]) for x in a.score()], [(0, 1, 0), (0, 1, 0)])

    def test_what_can_not_be_is_refused_and_a_failure_is_said(self):
        a, s, clock = self.ready(history=40)
        with self.assertRaisesRegex(ValueError, "less than an hour"):
            a.start()
        self.history(clock, 40)
        with self.assertRaisesRegex(ValueError, "no command"):
            a.start(commands=[{"at": START.isoformat(), "twin": "zone.other", "value": 1}])
        with mock.patch.object(ahead.horizon, "look_ahead", side_effect=RuntimeError("EnergyPlus ended")):
            a.start(minutes=5)
            a.thread.join(60)
        self.assertEqual((a.state, a.why), ("failed", "RuntimeError: EnergyPlus ended"))
        clock.t += dt.timedelta(hours=1)
        with self.assertRaisesRegex(ValueError, "too old"):
            a.start()
        s.settings["on"] = False
        with self.assertRaises(live.Off):
            a.start()

    def test_only_the_newest_are_kept(self):
        a, s, _ = self.ready()
        look = {"issue_at": "x", "units": {}, "targets": {"zone_temp": {"last": 1.0, "ahead": [{"minutes": 1, "at": "9", "value": 1.0, "simulated": 1.0}]}}}
        with mock.patch.object(ahead, "KEEP", 3):
            for _ in range(7):
                a._keep("s", look)
        db = a._db()
        self.addCleanup(db.close)
        self.assertEqual([db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("looks", "points")], [3, 3])

    def test_the_verdict_compares_with_the_last_reading(self):
        a, s, _ = self.ready()
        db = a._db()
        for n in range(ahead.LEAST):
            db.execute("INSERT INTO looks VALUES (?, ?, ?, ?)", (n + 1, s.setup, str(n), '{"units":{"zone_temp":"degC"}}'))
            for h, value in ((1, 20.0), (5, 20.5), (15, 22.0)):
                db.execute("INSERT INTO points VALUES (?, 'zone_temp', ?, '2020-01-01T00:00:00+00:00', ?, 21.0, 25.0, 20.0, 1)", (n + 1, h, value))
        db.commit()
        db.close()
        self.assertEqual([x["verdict"].split(" the")[0] for x in a.score()], ["better than", "better than", "worse than"])

    def test_the_routes(self):
        with mock.patch.dict(os.environ, {"TWIN_LIVE_DIR": str(self.folder)}), TestClient(api.create_app(tl.ADAPTER)) as c:
            self.assertEqual(c.get("/api/live/ahead").json()["newest"], None)
            self.assertEqual(c.post("/api/live/ahead", json={}).status_code, 409)
            self.assertEqual(c.post("/api/live/start", json={}).status_code, 200)
            self.assertEqual(c.post("/api/live/ahead", json={}).status_code, 422)  # nothing has arrived
            self.assertEqual(c.post("/api/live/ahead", json={"plan": [{"at": "x", "twin": "y"}], "thermostat": {"point": "zone_temp", "setpoints": [{"at": "x", "heat": 20, "cool": 25}]}}).status_code, 422)
            self.assertEqual(c.post("/api/live/ahead", json={"minutes": 0}).status_code, 422)
            c.post("/api/live/stop", json={})


if __name__ == "__main__":
    unittest.main()
