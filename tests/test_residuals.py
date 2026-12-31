"""When does a difference between measured and simulated values count? Time, gaps, quality and arrival decide, not the number of samples."""
from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))

from adapter_contract import FirstOrderLagAdapter  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from twin_server import uncertainty  # noqa: E402
from twin_server.api import create_app  # noqa: E402

START = dt.datetime(2026, 7, 15, 12, 0, tzinfo=dt.timezone.utc)
BUDGET = {"accuracy": 0.5}


def at(minute: float) -> str:
    return (START + dt.timedelta(minutes=minute)).isoformat()


def judge(high: set[int], count: int, *, missing: set[int] = frozenset(), measured: dict[int, dict] | None = None, **more) -> dict:
    """Interval i ends at minute i + 1. The room is 20; the sensor shows 22 in the intervals of `high`."""
    rows = [{"ts": at(i + 1), "value": 22.0 if i in high else 20.0, **(measured or {}).get(i, {})} for i in range(count) if i not in missing]
    more = {"budget": BUDGET, **more}
    return uncertainty.residuals_at(rows, [{"ts": at(i + 1), "value": 20.0} for i in range(count)], START, 60, count, **more)


class PersistenceTests(unittest.TestCase):
    def test_eight_and_seven_minutes_an_hour_apart_are_not_fifteen(self):
        high = set(range(8)) | set(range(68, 75))
        for missing in (set(range(8, 68)), set()):  # an hour without readings, and an hour of good agreement
            with self.subTest(gap=bool(missing)):
                doc = judge(high, 90, missing=missing)
                self.assertEqual(doc["spans"], [])
                self.assertEqual([(e["duration_s"], e["state"]) for e in doc["episodes"]], [(480, "brief"), (420, "brief")])
        self.assertEqual(judge(high, 90, missing=set(range(8, 68)))["episodes"][0]["ended_by"], "missing")

    def test_fourteen_minutes_wait_and_fifteen_count(self):
        self.assertEqual(judge(set(range(20, 34)), 34)["verdict"], "pending exceedance")
        doc = judge(set(range(20, 35)), 35)
        self.assertEqual((doc["verdict"], doc["spans"][0]["duration_s"], doc["spans"][0]["from"], doc["spans"][0]["to"]), ("sustained exceedance", 900, at(21), at(35)))
        self.assertEqual(judge(set(range(20, 34)), 50)["verdict"], "brief exceedance")

    def test_one_missing_or_bad_minute_ends_the_count(self):
        for what, more in (("missing", {"missing": {27}}), ("invalid", {"measured": {27: {"quality": "bad"}}}), ("invalid", {"measured": {27: {"quality": "uncertain"}}}),
                           ("invalid", {"measured": {27: {"value": float("nan")}}}), ("invalid", {"measured": {27: {"value": None}}}), ("within", {"measured": {27: {"value": 20.0}}})):
            with self.subTest(what, more=more):
                doc = judge(set(range(20, 40)), 40, **more)
                self.assertEqual((doc["spans"], doc["episodes"][0]["ended_by"], doc["verdict"]), ([], what, "pending exceedance"))

    def test_a_difference_that_changes_its_sign_starts_again(self):
        doc = judge(set(range(10)), 20, measured={i: {"value": 18.0} for i in range(10, 20)})
        self.assertEqual([e["duration_s"] for e in doc["episodes"]], [600, 600])
        self.assertEqual(doc["spans"], [])

    def test_a_held_value_is_shown_and_is_no_evidence(self):
        doc = judge(set(range(20, 40)), 40, missing=set(range(25, 40)), max_age_s=3600)
        self.assertEqual(doc["series"][30]["state"], "held")
        self.assertEqual((doc["spans"], doc["coverage"]["with_evidence"]), ([], 25))


class EvidenceTests(unittest.TestCase):
    def test_too_little_data_is_not_agreement(self):
        self.assertEqual(judge(set(), 60, missing=set(range(60)))["verdict"], "insufficient data")
        self.assertEqual(judge(set(), 60, missing={i for i in range(60) if i % 10 == 0})["verdict"], "insufficient data")  # never 15 min in a row
        self.assertEqual(judge(set(), 14)["verdict"], "insufficient data")
        self.assertEqual(judge(set(), 60, missing={5})["verdict"], "within uncertainty")

    def test_no_simulated_value_is_no_agreement(self):
        doc = uncertainty.residuals([20.0] * 40, [20.0] * 10 + [None] * 20 + [20.0] * 10, 60, BUDGET)
        self.assertEqual((doc["coverage"]["states"]["no_simulation"], doc["verdict"]), (20, "insufficient data"))

    def test_the_sensor_state_survives_missing_readings_and_not_a_missing_simulation(self):
        room = [20.0] * 30 + [26.0] * 60
        seen = uncertainty.observe(room, 60, {"time_constant_s": 300})
        gap: list = [None if 28 <= i < 36 else v for i, v in enumerate(seen)]
        doc = uncertainty.residuals(gap, room, 60, {"accuracy": 0.1}, {"time_constant_s": 300})
        self.assertEqual(doc["episodes"], [])  # had the state started again at minute 36, it would be 26 at once
        broken: list = [None if 28 <= i < 36 else v for i, v in enumerate(room)]
        doc = uncertainty.residuals(seen, broken, 60, {"accuracy": 0.1}, {"time_constant_s": 300})
        self.assertEqual({r["state"] for r in doc["series"][36:51]}, {"settling"})
        self.assertNotEqual(doc["series"][51]["state"], "settling")

    def test_a_sensor_model_knows_nothing_at_the_start(self):
        doc = uncertainty.residuals([20.0] * 40, [20.0] * 40, 60, BUDGET, {"time_constant_s": 120, "delay_s": 60})
        self.assertEqual([r["state"] for r in doc["series"]].index("within"), 7)


class CausalTests(unittest.TestCase):
    def test_a_late_reading_counts_when_it_has_arrived(self):
        late = {i: {"arrival": at(60)} for i in range(25, 35)}
        now = judge(set(range(20, 35)), 35, measured=late, known_at=START + dt.timedelta(minutes=35))
        self.assertEqual((now["spans"], now["series"][30]["state"], now["readings"]["not_yet_arrived"]), ([], "not_arrived", 10))
        self.assertEqual(judge(set(range(20, 35)), 35, measured=late, known_at=START + dt.timedelta(minutes=60))["verdict"], "sustained exceedance")

    def test_nothing_after_known_at_changes_the_answer(self):
        """Every decision minute of two different futures, with a ramp, a slow sensor and a clock error, which all look at neighbours."""
        def series(future: float) -> tuple[list, list]:
            room = [20 + 0.1 * i if i < 40 else future for i in range(80)]
            return [{"ts": at(i + 1), "value": v + 1} for i, v in enumerate(room)], [{"ts": at(i + 1), "value": v} for i, v in enumerate(room)]
        for minute in (10, 25, 39, 40):
            with self.subTest(minute=minute):
                a, b = (uncertainty.residuals_at(*series(f), START, 60, 80, BUDGET, {"time_constant_s": 120}, 60.0, known_at=START + dt.timedelta(minutes=minute)) for f in (0.0, 90.0))
                self.assertEqual(a, b)
                self.assertEqual({r["state"] for r in a["series"][minute:]}, {"future"})

    def test_the_slope_comes_from_the_past(self):
        room = [20.0] * 20 + [30.0] * 20
        doc = uncertainty.residuals(room, room, 60, BUDGET, clock_s=60)
        plain = doc["series"][5]["expanded_uncertainty"]
        self.assertEqual(doc["series"][19]["expanded_uncertainty"], plain)  # one minute before the step nobody knows about it
        self.assertGreater(doc["series"][20]["expanded_uncertainty"], 10 * plain)
        self.assertEqual(doc["series"][0]["state"], "settling")

    def test_a_correction_replaces_a_reading_once_it_is_known(self):
        rows = [{"ts": at(i + 1), "value": 22.0} for i in range(20)] + [{"ts": at(i + 1), "value": 20.0, "arrival": at(50)} for i in range(20)]
        sim = [{"ts": at(i + 1), "value": 20.0} for i in range(20)]
        ask = lambda minute: uncertainty.residuals_at(rows, sim, START, 60, 20, BUDGET, known_at=START + dt.timedelta(minutes=minute))
        self.assertEqual((ask(20)["verdict"], ask(50)["verdict"], ask(50)["readings"]["duplicates"]), ("sustained exceedance", "within uncertainty", 20))


class RouteTests(unittest.TestCase):
    URL = "/api/uncertainty/residuals"

    def setUp(self):
        self.c = TestClient(create_app(FirstOrderLagAdapter()))
        self.c.__enter__()
        self.addCleanup(self.c.__exit__, None, None, None)

    def ask(self, **body):
        return self.c.post(self.URL, json={"budget": BUDGET, **body})

    def test_a_list_without_times_has_to_say_that_nothing_is_left_out(self):
        r = self.ask(measured=[22] * 15, simulated=[20] * 15)
        self.assertEqual(r.status_code, 422)
        self.assertIn("gap can not be seen", r.json()["detail"])
        r = self.ask(measured=[22] * 8 + [None] * 60 + [22] * 7, simulated=[20] * 75, contiguous=True)
        self.assertEqual((r.status_code, r.json()["spans"]), (200, []))
        self.assertNotIn("leave out gaps", (APP / "twin_server" / "uncertainty.py").read_text(encoding="utf-8"))

    def test_the_double_hour_of_a_building_clock(self):
        """2026-11-01 in Chicago: 01:30 happens twice, an hour apart."""
        readings = [{"ts": f"2026-11-01T01:{m:02d}:00", "value": 22, "fold": 0} for m in range(1, 9)] + [{"ts": f"2026-11-01T01:{m:02d}:00", "value": 22, "fold": 1} for m in range(9, 16)]
        first = dt.datetime(2026, 11, 1, 6, 0, tzinfo=dt.timezone.utc)
        sim = [{"ts": (first + dt.timedelta(minutes=i + 1)).isoformat(), "value": 20} for i in range(90)]
        body = {"measured": readings, "simulated": sim, "start": first.isoformat(), "count": 90, "tz": "America/Chicago"}
        doc = self.ask(**body).json()
        self.assertEqual(([e["duration_s"] for e in doc["episodes"]], doc["spans"]), ([480, 420], []))
        self.assertEqual(doc["episodes"][1]["from"], "2026-11-01T07:09:00+00:00")
        for r in readings:
            del r["fold"]
        self.assertIn("happened twice", self.ask(**body).json()["detail"])

    def test_times_need_an_offset_and_both_series(self):
        good = {"measured": [{"ts": at(1), "value": 1}], "simulated": [{"ts": at(1), "value": 1}], "start": START.isoformat(), "count": 3}
        self.assertEqual(self.ask(**good).json()["verdict"], "insufficient data")
        for change in ({"start": None}, {"count": None}, {"simulated": [1, 2, 3]}, {"measured": [{"ts": "2026-07-15T12:01:00", "value": 1}]}, {"step_seconds": 0.5}, {"known_at": "2026-07-15T12:01:00"},
                       {"sensor": {"time_constant": 1}}):
            with self.subTest(change):
                self.assertEqual(self.ask(**{**good, **change}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
