"""Sensor, simulation, prediction and difference: every special value keeps its own state, and no score is made from one."""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
import tempfile
import time
import os
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from test_forecast import ADAPTER, FAR, MODEL, READY, STEADY, UTC, at, double, r, synthetic  # noqa: E402
from twin_server import comparison, telemetry  # noqa: E402

GRAPH = {"zones": [{"id": "zone:z", "name": "Z"}, {"id": "zone:none", "name": "No sensor"}, {"id": "zone:lost", "name": "Lost sensor"}], "equipment": [], "connections": []}
SPOTS = [{"point": "T", "kind": "observation", "twin": "zone.temp_c", "unit": "degC", "twin_unit": "degC", "status": "ok", "why": "", "object": "zone:z", "zones": ["zone:z"]},
         {"point": "L", "kind": "observation", "twin": "lost.temp_c", "unit": "degC", "twin_unit": None, "status": "missing", "why": "the model has no point lost.temp_c", "object": "zone:lost", "zones": ["zone:lost"]}]
HEAD = {"format": telemetry.FORMAT, "origin": "synthetic", "points": [{"point": "T", "kind": "observation", "twin": "zone.temp_c", "unit": "degC"}]}


def known(rows, head=HEAD, unit="degC"):
    source = telemetry.MemorySource(head, rows)
    out = telemetry.Known(source.header, {"T": unit})
    out.accept(source.poll(FAR))
    return out


def steps(values, first=0, start=None):
    """Stored steps with a prediction of 21 and a simulation of 20, target one minute after the decision."""
    when = lambda i: (start or at(0)) + dt.timedelta(minutes=first + i)
    return [{"k": i, "status": s, "issue_at": when(i).isoformat(), "target": when(i + 1).isoformat(), "commands": {}, "applied": {}, "predictions": {"T": {"simulated": 20.0, "correction": 1.0, "value": 21.0, "last": 21.5}}} for i, s in enumerate(values)]


def compare(rows, records, tz=None, **more):
    return comparison.build("replay", GRAPH, SPOTS, records, known(rows, **more), origin="synthetic", tz=tz)


class StateTests(unittest.TestCase):
    def test_every_state_has_its_own_name_and_only_a_good_reading_is_scored(self):
        rows = [r("T", 1, 22.0), r("T", 3, 23.0, quality="estimated"), r("T", 4, 24.0, quality="bad"), r("T", 5, 90.0), r("T", 6, 22.5)]
        doc = compare(rows, steps(["issued"] * 6 + ["withheld"] + ["issued"] * 32))
        z, none, lost = doc["zones"]
        self.assertEqual(z["state"][:7], ["ok", "stale", "imputed", "bad", "out_of_range", "ok", "stale"])
        self.assertEqual(z["measured"][:6], [22.0, 22.0, 23.0, 24.0, 90.0, 22.5])
        self.assertEqual(z["residual"][:7], [1.0, None, None, None, None, 1.5, None])
        self.assertEqual((z["corrected"][6], z["prediction"][6], z["simulated"][6]), (None, "withheld", 20.0))
        self.assertEqual((z["state"][-1], z["measured"][-1]), ("missing", None))  # after half an hour nothing old is shown
        self.assertEqual(z["age_s"][1], 60)
        self.assertEqual((none["sensor"], none["point"], set(none["state"]), none["score"]), ("unmapped", None, {"unmapped"}, None))
        self.assertEqual((lost["sensor"], set(lost["state"])), ("unavailable", {"unavailable"}))
        self.assertIn("no point", lost["why"])
        s = z["score"]["all"]
        self.assertEqual((s["minutes"], s["scored"], s["coverage"]), (39, 2, round(2 / 39, 4)))
        self.assertEqual((s["corrected"]["bias"], s["simulated"]["bias"], s["nothing_changes"]["bias"]), (1.25, 2.25, 0.75))
        self.assertEqual(sum(z["states"].values()), 39)

    def test_the_range_of_a_sensor_counts_before_the_prediction_too(self):
        head = {**HEAD, "points": [{**HEAD["points"][0], "unit": "degF", "range": [32, 120]}]}
        got = known([r("T", 1, 200.0), r("T", 2, 70.0)], head)
        self.assertIsNone(got.newest("T", at(1)))
        self.assertAlmostEqual(got.newest("T", at(2))["value"], 21.111, 3)
        self.assertEqual(comparison.reading(got, "T", at(1))["state"], "out_of_range")
        self.assertAlmostEqual(comparison.reading(got, "T", at(1))["value"], 93.333, 3)
        for bad in ([5], [5, 5], ["a", 7], [9, 1], 7):
            with self.subTest(bad), self.assertRaisesRegex(ValueError, "range"):
                telemetry.Header({**HEAD, "points": [{**HEAD["points"][0], "range": bad}]})

    def test_a_difference_in_fahrenheit_has_no_offset(self):
        head = {**HEAD, "points": [{**HEAD["points"][0], "unit": "degF"}]}
        z = compare([r("T", 1, 71.6)], steps(["issued"]), head=head)["zones"][0]
        self.assertEqual((z["measured"], z["residual"]), ([22.0], [1.0]))  # 71.6 °F is 22 °C, one kelvin above 21


class OldReadingTests(unittest.TestCase):
    ROWS = [{"point": "T", "value": 20.5, "event": at(1).isoformat()}]

    def test_an_old_reading_is_shown_with_its_age_up_to_the_limit_and_never_scored(self):
        z = compare(self.ROWS, steps(["issued"] * 40))["zones"][0]
        self.assertEqual([z["state"][i] for i in (0, 1, 29, 30, 31)], ["ok", "stale", "stale", "stale", "missing"])
        self.assertEqual((z["age_s"][29], z["measured"][31]), (29 * 60, None))
        self.assertEqual((z["score"]["all"]["scored"], z["score"]["all"]["not_scored"]), (1, {"no_measurement": 39}))

    def test_the_limit_can_be_shorter_and_never_longer(self):
        for value, shown in (("10", 10), ("0", 0), ("30", 30)):
            with mock.patch.dict(os.environ, {"TWIN_OLD_READING_MINUTES": value}):
                doc = compare(self.ROWS, steps(["issued"] * 40))
                self.assertEqual((doc["zones"][0]["state"].count("stale"), doc["policy"]["old_reading_shown_minutes"]), (shown, shown))
        for value in ("31", "-1", "half"):
            with mock.patch.dict(os.environ, {"TWIN_OLD_READING_MINUTES": value}), self.assertRaisesRegex(ValueError, "TWIN_OLD_READING_MINUTES"):
                compare(self.ROWS, steps(["issued"]))


class TimeTests(unittest.TestCase):
    def test_the_hour_that_comes_twice(self):
        start = dt.datetime(2026, 11, 1, 6, 58, tzinfo=UTC)  # 01:58 daylight time in Chicago, two minutes before the clocks go back
        rows = [{"point": "T", "event": (start + dt.timedelta(minutes=i)).isoformat(), "value": 22.0} for i in range(1, 5)]
        doc = compare(rows, steps(["issued"] * 4, start=start), tz="America/Chicago")
        self.assertEqual([m["local"] for m in doc["minutes"]], ["2026-11-01T01:59-05:00", "2026-11-01T01:00-06:00", "2026-11-01T01:01-06:00", "2026-11-01T01:02-06:00"])
        self.assertEqual(doc["zones"][0]["score"]["all"]["scored"], 4)

    def test_the_hour_that_is_missing(self):
        start = dt.datetime(2026, 3, 8, 7, 58, tzinfo=UTC)
        doc = compare([], steps(["issued"] * 3, start=start), tz="America/Chicago")
        self.assertEqual([m["local"][11:] for m in doc["minutes"]], ["01:59-06:00", "03:00-05:00", "03:01-05:00"])

    def test_a_late_correction_changes_the_comparison_and_no_prediction(self):
        readings = [x for x in STEADY if not (x["point"] == "T" and x["event"] == at(8).isoformat())]
        early, late = r("T", 8, 21.08, late=0.1), r("T", 8, 25.0, late=6, revision=1)
        docs = []
        for rows in (readings + [early], readings + [early, late]):
            kept, _, f = double(rows, intervals=6, lead_in=5)  # decisions of the minutes 5 to 10, before the correction arrives
            docs.append((kept, comparison.build("replay", GRAPH, SPOTS, kept, known([x for x in rows if x["point"] == "T"]), origin="synthetic", tz=None)["zones"][0]))
        (first, a), (second, b) = docs
        self.assertEqual(first, second)
        self.assertEqual((a["corrected"], a["simulated"]), (b["corrected"], b["simulated"]))
        self.assertEqual([i for i, (x, y) in enumerate(zip(a["measured"], b["measured"])) if x != y], [2])
        self.assertEqual((b["measured"][2], b["late"], b["corrected_later"]), (25.0, [7], [7]))

    def test_a_late_reading_is_named(self):
        z = compare([r("T", 1, 22.0, late=5)], steps(["issued"]))["zones"][0]
        self.assertEqual((z["late"], z["state"]), ([0], ["ok"]))

    def test_a_window_does_not_change_the_score(self):
        rows, records = [r("T", i, 22.0 + i / 10) for i in range(1, 30)], steps(["issued"] * 29)
        parts = [comparison.build("replay", GRAPH, SPOTS, records, known(rows), origin="synthetic", tz=None, first=n, limit=5) for n in (0, 20, 400)]
        self.assertEqual([len(p["minutes"]) for p in parts], [5, 5, 0])
        self.assertEqual(parts[0]["zones"][0]["score"], parts[1]["zones"][0]["score"])
        self.assertEqual(parts[1]["minutes"][0]["k"], 20)


class BiasTests(unittest.TestCase):
    def test_a_biased_sensor_is_learned_and_the_bias_stays_visible(self):
        outdoor = [r("OA", i, 20.0) for i in range(-1, 60)]  # the double stays at 20
        rows = outdoor + [r("T", i, 21.5) for i in range(60)]
        kept, _, _ = double(rows, intervals=40, lead_in=10)
        got = comparison.build("replay", GRAPH, SPOTS, kept, known([x for x in rows if x["point"] == "T"]), origin="synthetic", tz=None)
        s = got["zones"][0]["score"]["all"]
        self.assertAlmostEqual(s["simulated"]["bias"], 1.5, 2)
        self.assertLess(abs(s["corrected"]["bias"]), 0.05)  # the correction hides a wrong sensor as well as it hides a wrong model
        self.assertIn("sensor", got["warning"])


@unittest.skipUnless(READY, "EnergyPlus is not installed")
class EngineTests(unittest.TestCase):
    """A made building against a model that lacks 3 kW of its heat, through HTTP."""
    LEAD, COUNT = 180, 60

    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        from twin_server.api import create_app
        from twin_server.store import SqliteRepository
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        head, rows, _ = synthetic.make(ADAPTER, 5, "07-15", cls.LEAD, cls.COUNT, text=MODEL)
        poor = re.sub(r"(Zone B Gains,\s+Zone B,\s+Internal Gains,\s+EquipmentLevel,\s+)3500\.0", r"\g<1>500.0", MODEL)
        assert poor != MODEL
        repo = SqliteRepository(str(Path(folder.name) / "twin.db"))
        cls.http = TestClient(create_app(ADAPTER, repo, max_runs=1))
        cls.http.__enter__()
        cls.addClassCleanup(cls.http.__exit__, None, None, None)
        saved = cls.http.post("/api/model/candidates", json={"idf": poor})
        assert saved.status_code < 300, saved.text
        cls.version = f"candidate:{saved.json()['id']}"
        trace = cls.http.post("/api/traces", json={"text": "\n".join(json.dumps(x) for x in (head, *rows)) + "\n"}).json()["trace_id"]
        got = cls.http.post("/api/forecasts", json={"trace_id": trace, "version": cls.version, "first_issue_at": synthetic.window("07-15", cls.LEAD)[1].isoformat(), "lead_in_minutes": cls.LEAD, "intervals": cls.COUNT})
        assert got.status_code == 202, got.text
        cls.id, end = got.json()["forecast_id"], time.monotonic() + 180
        while (doc := cls.http.get(f"/api/forecasts/{cls.id}").json())["state"] in ("queued", "running") and time.monotonic() < end:
            time.sleep(0.2)
        assert doc["state"] == "done", doc

    def test_missing_heat_shows_as_a_warm_building_and_nothing_is_diagnosed(self):
        doc = self.http.get(f"/api/forecasts/{self.id}/zones").json()
        self.assertEqual((doc["format"], doc["mode"], doc["origin"], doc["total"]), (comparison.FORMAT, "replay", "synthetic", self.COUNT))
        b = next(z for z in doc["zones"] if z["name"] == "Zone B")["score"]["all"]
        self.assertGreater(b["simulated"]["bias"], 0.5, b)
        self.assertLess(b["corrected"]["rmse"], b["simulated"]["rmse"])
        self.assertIn("does not say what is wrong", doc["warning"])
        for z in doc["zones"]:
            self.assertEqual(sum(m["minutes"] for m in z["score"]["modes"].values()), self.COUNT)

    def test_the_numbers_are_those_of_the_series(self):
        doc = self.http.get(f"/api/forecasts/{self.id}/zones").json()
        z = next(z for z in doc["zones"] if z["name"] == "Zone A")
        rows = self.http.get(f"/api/forecasts/{self.id}/series", params={"point": z["point"]}).json()["rows"]
        self.assertEqual(z["corrected"], [r["predicted"] if r["status"] == "issued" else None for r in rows])
        self.assertEqual([m for m, s in zip(z["measured"], z["state"]) if s == "ok"], [round(r["measured"], 4) for r in rows if r["measured"] is not None])

    def test_commands_and_equipment_are_apart(self):
        zone = next(z["id"] for z in self.http.get(f"/api/forecasts/{self.id}/zones").json()["zones"] if z["name"] == "Zone B")
        got = self.http.get(f"/api/forecasts/{self.id}/zones", params={"zone": zone}).json()["equipment"]
        asked, did = {c["point"] for c in got["commands"]}, {c["point"] for c in got["responses"]}
        self.assertLessEqual({"ZB-CSP", "ZB-HSP"}, asked)
        self.assertLessEqual({"ZB-DAMPER", "ZB-FLOW"}, did)
        self.assertFalse(asked & did)
        self.assertEqual(self.http.get(f"/api/forecasts/{self.id}/zones", params={"zone": "zone:nowhere"}).status_code, 404)

    def test_the_shape_belongs_to_the_model_of_the_forecast(self):
        got, doc = self.http.get(f"/api/forecasts/{self.id}/geometry").json(), self.http.get(f"/api/forecasts/{self.id}").json()
        self.assertEqual(got["sha256"], doc["model"]["sha256"])
        self.assertEqual({z["name"] for z in got["zones"]}, {z["name"] for z in self.http.get(f"/api/forecasts/{self.id}/zones").json()["zones"]})

    def test_a_plain_run_has_no_sensor(self):
        run = self.http.post("/api/runs", json={"step_seconds": 60, "clock_mode": "external"}).json()["run_id"]
        try:
            self.http.post(f"/api/runs/{run}/advance", json={"steps": 3, "wait": True})
            doc = self.http.get(f"/api/runs/{run}/zones").json()
        finally:
            self.http.post(f"/api/runs/{run}/stop")
        z = doc["zones"][0]
        self.assertEqual((doc["mode"], z["measured"][-1], z["corrected"][-1], z["residual"][-1], z["score"]), ("simulation", None, None, None, None))
        self.assertIsNotNone(z["simulated"][-1])


if __name__ == "__main__":
    unittest.main()
