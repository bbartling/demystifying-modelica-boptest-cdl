"""The live prediction (twin_server/live.py) with real EnergyPlus, a clock that the test moves and a made building that sends its readings over
the same method as the HTTP route. No waiting, no network, no equipment."""
import contextlib
import datetime as dt
import json
import math
import os
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

import isolated_twin  # noqa: F401  before twin_server
from fastapi.testclient import TestClient
from repo_paths import APP

sys.path.insert(0, str(APP))
from adapter_contract import RunConfig  # noqa: E402
from twin_server import api, comparison, forecast, live, model  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402

ADAPTER = EnergyPlusAdapter()
READY = ADAPTER.health().ok
UTC, MINUTE = dt.timezone.utc, dt.timedelta(minutes=1)
TEXT = (APP / "model" / "house.idf").read_text(encoding="utf-8")


class Building:
    """A clock and a building in one: whoever waits lets the time pass, and once a minute, at second 5, the readings are sent."""

    def __init__(self, start, minutes, send=None):
        self.t, self.end, self.service = start, start + minutes * MINUTE, None
        self.zone, self.on, self.sent, self.jumps = 20.0, False, [], {}
        self.change = send or (lambda minute, rows: rows)
        self.next = start.replace(second=5)

    def now(self):
        return self.t

    def outdoor(self, t):
        return -2 + 5 * math.sin(2 * math.pi * (t.hour - 9) / 24)

    def rows(self, t):
        self.zone += (0.12 if self.on else 0) - 0.0015 * (self.zone - self.outdoor(t))
        self.on = self.zone < 19.6 or (self.on and self.zone < 20.4)
        at = t.isoformat()
        return [{"point": "zone_temp", "value": round(self.zone, 3), "event": at}, {"point": "outdoor_temp", "value": round(self.outdoor(t), 2), "event": at},
                {"point": "heating_setpoint_c", "value": 22.0 if self.on else 18.0, "event": at}, {"point": "cooling_setpoint_c", "value": 26.0, "event": at}, {"point": "unit_enable", "value": int(self.on), "event": at}]

    def pass_to(self, until):
        while self.next <= until:
            self.t = max(self.t, self.next)
            rows = self.change(self.next, self.rows(self.next))
            if rows and self.service:
                self.sent += rows
                self.service.push(rows, self.t.isoformat())
            self.next += MINUTE
        self.t = max(self.t, until) + self.jumps.pop(until.replace(second=0, microsecond=0), dt.timedelta(0))

    def wait(self, seconds, stop):
        self.pass_to(self.t + dt.timedelta(seconds=seconds))
        if self.t >= self.end:
            stop.set()


class Same(Building):
    """The building is EnergyPlus itself."""

    def __init__(self, start, minutes):
        super().__init__(start, minutes)
        epw = ADAPTER.weather()
        local = start.astimezone(dt.timezone(dt.timedelta(hours=model.location(epw)[2])))
        air = {"dry_bulb_c": self.outdoor(start), "relative_humidity_pct": 50.0, "direct_w_m2": 0.0, "diffuse_w_m2": 0.0, "wind_speed_m_s": 3.0, "wind_direction_deg": 0.0}
        files = {"model.idf": TEXT.encode(), "effective.idf": model.live_idf(TEXT, local.date()).encode(), "weather.epw": forecast.made_weather(epw, air), "points.json": json.dumps(forecast.point_table(TEXT, ADAPTER.root)).encode()}
        self.air = {f"weather.{k}": v for k, v in air.items()}
        self.run = ADAPTER.start(RunConfig("building", "forecast", ADAPTER.engine, ADAPTER.engine_version, 60, config={"start_at": local.strftime("%m-%dT%H:%M")}, artifacts=files))
        self.asked = {"heating_setpoint_c": 18.0, "cooling_setpoint_c": 26.0, "unit_enable": 0}

    def rows(self, t):
        self.air["weather.dry_bulb_c"] = self.outdoor(t)
        self.zone = ADAPTER.advance(self.run, 60, {**self.air, **self.asked}).points["zone_temp_c"]
        self.on = self.zone < 19.5 or (self.on and self.zone < 20.5)
        self.asked = {"heating_setpoint_c": 22.0 if self.on else 18.0, "cooling_setpoint_c": 26.0, "unit_enable": int(self.on)}
        at = t.isoformat()
        return [{"point": "zone_temp", "value": round(self.zone, 3), "event": at}, {"point": "outdoor_temp", "value": round(self.outdoor(t), 2), "event": at}, *({"point": k, "value": v, "event": at} for k, v in self.asked.items())]

    def close(self):
        ADAPTER.stop(self.run)


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed")
class LiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "live"

    def service(self, clock, **options):
        s = live.Live(ADAPTER, self.folder, clock, start_s=5)
        self.addCleanup(s.close)
        clock.service = s
        return s

    def begin(self, clock, **options):
        s = self.service(clock)
        with mock.patch.object(s, "_run"):  # the time only passes once the first readings are sent
            s.start(TEXT, ADAPTER.weather(), {"version_id": "test"}, None, options, "a tester")
        return s

    def finish(self, s):
        s._run()
        s.thread.join(180)
        self.assertFalse(s.thread.is_alive(), s.status())
        return s

    def history(self, clock, minutes):
        clock.pass_to(clock.t + minutes * MINUTE)

    def run_for(self, start, minutes, *, history=30, send=None, jumps=None, **options):
        clock = Building(start, history + minutes, send)
        s = self.begin(clock, **options)
        self.history(clock, history)
        clock.jumps = jumps or {}
        return self.finish(s), clock

    def records(self, s):
        return [json.loads(zlib.decompress(d)) for (d,) in s.book.rows("SELECT doc FROM steps ORDER BY target")]

    def test_a_prediction_is_stored_before_its_measurement_and_judged_after_it(self):
        s, clock = self.run_for(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 40)
        rows = s.trend("zone_temp", 60)
        self.assertGreater(len(rows), 35)
        judged = [r for r in rows if r["measured"] is not None]
        self.assertGreaterEqual(len(judged), len(rows) - 2)  # the newest two wait for their measurement
        for r in judged:
            issue, target, stored, seen, compared = (dt.datetime.fromisoformat(r[k]) for k in ("issue_at", "target", "stored_at", "measured_at", "compared_at"))
            self.assertEqual(target - issue, MINUTE)
            self.assertTrue(issue <= stored < seen <= compared, r)
            self.assertLessEqual(abs((seen - target).total_seconds()), 30)
            self.assertAlmostEqual(r["error"], r["measured"] - r["predicted"], places=3)
        for record in self.records(s):  # nothing that a decision used had happened after it
            for used in (*record["weather"].values(), *record["commands"].values()):
                if "event" in used:
                    self.assertLessEqual(used["event"], record["issue_at"])
                    self.assertLessEqual(used["receipt"], record["issue_at"])
        self.assertTrue(all(b > a for a, b in zip([r["target"] for r in rows], [r["target"] for r in rows][1:])))
        self.assertEqual(s.score()["not_predicted"], 0)
        self.assertEqual(s.score()["issued_warm"], 0)  # 70 minutes are no 12 hours
        self.assertIn("warming", s.text)

        got = s.comparison(60)  # the same minutes zone by zone, from the readings on disk
        doc = comparison.build("live", got["built"], got["bindings"], got["records"], got["known"], origin=got["origin"], tz=got["tz"])
        zone = doc["zones"][0]
        self.assertEqual((doc["mode"], doc["origin"], zone["point"]), ("live", "recorded", "zone_temp"))
        self.assertEqual(zone["corrected"], [r["predicted"] if r["status"] == "issued" else None for r in rows][-len(zone["corrected"]):])
        self.assertGreater(zone["score"]["all"]["scored"], 30)
        self.assertEqual(set(zone["state"]) - {"ok", "stale"}, set())

    def test_warm_predictions_are_scored_with_their_sign(self):
        with mock.patch.object(live, "WARM_MINUTES", 60):
            s, clock = self.run_for(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 90, history=80)
            score = s.score()
        got = score["points"]["zone_temp"]
        rows = [r["error"] for r in s.trend("zone_temp", 180) if r["error"] is not None and r["warm"]]
        self.assertAlmostEqual(got["bias"], sum(rows) / len(rows), delta=0.01)
        self.assertAlmostEqual(got["rmse"], math.sqrt(sum(e * e for e in rows) / len(rows)), delta=0.02)
        self.assertGreater(got["availability"], 0.95)
        self.assertEqual(s.state, "running")
        self.assertLess(score["stored_after_s"]["max"], 60)

    def test_it_follows_a_building_that_behaves_like_its_model(self):
        """The building is a second EnergyPlus of the same house with a thermostat, a sensor and other weather than the file. It began ten hours earlier."""
        clock = Same(dt.datetime(2026, 1, 12, 5, 0, 20, tzinfo=UTC), 800)
        self.addCleanup(clock.close)
        s = self.begin(clock)
        self.history(clock, 740)
        self.finish(s)
        got = s.score()["points"]["zone_temp"]
        self.assertGreater(got["compared"], 50)
        self.assertGreater(len({r["value"] for r in clock.sent if r["point"] == "unit_enable"}), 1)  # the unit started and stopped
        self.assertLess(got["rmse"], 0.35, got)
        self.assertLess(got["rmse"], got["rmse_of_no_change"], got)
        self.assertLess(abs(got["bias"]), 0.1, got)

    def test_a_corrected_measurement_adds_a_row_and_leaves_the_prediction(self):
        late = {}

        def send(minute, rows):
            if minute.minute == 50:
                late["row"] = {**rows[0], "value": rows[0]["value"] + 3, "revision": 1}
            if minute.minute == 52:
                rows = [*rows, late["row"]]
            return rows
        s, _ = self.run_for(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 40, send=send)
        rows = s.book.rows("SELECT measured, revision, predicted FROM truths WHERE target LIKE '%T15:50:%' ORDER BY id")
        self.assertEqual([r[1] for r in rows], [0, 1])
        self.assertAlmostEqual(rows[1][0] - rows[0][0], 3)
        self.assertEqual(rows[0][2], rows[1][2])
        self.assertEqual(next(r for r in s.trend("zone_temp", 90) if "T15:50" in r["target"])["measured"], rows[1][0])
        with self.assertRaisesRegex(Exception, "only added to"):
            s.book.rows("UPDATE steps SET status = 'x'")

    def test_silence_old_weather_and_commands_that_end(self):
        def send(minute, rows):
            if 40 <= minute.minute < 50:  # the sensor is silent
                rows = rows[1:]
            return [] if minute.hour == 16 and minute.minute < 30 else rows  # then the whole edge device
        s, _ = self.run_for(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 80, send=send, weather_max_age_s=600)
        rows = {r["target"][11:16]: r for r in s.trend("zone_temp", 120)}
        self.assertIsNone(rows["15:45"]["measured"])
        self.assertEqual(rows["15:45"]["status"], "issued")
        self.assertIsNotNone(rows["15:55"]["measured"])
        self.assertEqual(rows["16:20"]["status"], "withheld")
        self.assertEqual(rows["16:35"]["status"], "issued")
        commands = {r["target"][11:16]: r["commands"]["heating_setpoint_c"] for r in self.records(s)}
        self.assertIsNotNone(commands["15:58"]["used"])
        self.assertIsNone(commands["16:20"]["used"])  # nobody knows what the equipment does now
        self.assertGreater(s.score()["withheld"], 10)

    def test_minutes_that_were_reached_too_late_are_missed_and_not_made_up_for(self):
        s, _ = self.run_for(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 40, jumps={dt.datetime(2026, 1, 12, 15, 45, tzinfo=UTC): dt.timedelta(minutes=5)})
        rows = {r["target"][11:16]: r["status"] for r in s.trend("zone_temp", 120)}
        self.assertEqual([rows[f"15:{m}"] for m in (45, 47, 48, 52, 53)], ["issued", "withheld", "withheld", "issued", "issued"], rows)

    def test_a_new_segment_begins_with_the_readings_of_the_last_hours(self):
        with mock.patch.object(live, "SEGMENT_MINUTES", 20):
            s, _ = self.run_for(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 60)
        segments = [json.loads(d) for (d,) in s.book.rows("SELECT doc FROM segments ORDER BY began_at")]
        self.assertGreaterEqual(len(segments), 3)
        self.assertGreater(segments[1]["lead_in_minutes"], 45)
        self.assertEqual(len({x["inbox"] for x in segments}), len(segments))
        targets = [r["target"] for r in s.trend("zone_temp", 120)]
        self.assertEqual(len(targets), len(set(targets)))
        score = s.score()
        self.assertEqual(score["not_predicted"] + score["issued"], score["possible"])
        self.assertLessEqual(score["not_predicted"], len(segments))  # one minute for each start

    def test_a_restart_of_the_server_goes_on_by_itself(self):
        start = dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC)
        s, clock = self.run_for(start, 20)
        before = len(self.records(s))
        s.close()
        clock.service = None
        clock.pass_to(clock.t + 7 * MINUTE)  # nobody listens
        clock.end = clock.t + 20 * MINUTE
        again = self.service(clock)
        with mock.patch.object(again, "_run"):
            again.open()
        self.assertTrue(again.settings["on"])
        self.finish(again)
        self.assertGreater(len(self.records(again)), before + 15)
        self.assertGreaterEqual(again.score()["not_predicted"], 7)
        again.switch_off("Ann")
        off = live.Live(ADAPTER, self.folder, clock)
        self.addCleanup(off.close)
        off.open()
        self.assertEqual((off.state, off.thread, off.text), ("off", None, "Switched off by Ann"))

    def test_the_end_of_the_year_and_the_leap_day(self):
        offset = model.location(ADAPTER.weather())[2]
        midnight = dt.datetime(2027, 1, 1, tzinfo=dt.timezone(dt.timedelta(hours=offset))).astimezone(UTC)
        s, _ = self.run_for(midnight - 60 * MINUTE + dt.timedelta(seconds=20), 60, history=40)
        rows = [r["target"] for r in s.trend("zone_temp", 90)]
        self.assertTrue(any(t < midnight.isoformat() for t in rows) and any(t > midnight.isoformat() for t in rows), rows)
        self.assertEqual(s.failures, 0)
        span = live.Live._span
        day = lambda *a: dt.datetime(*a, tzinfo=dt.timezone(dt.timedelta(hours=offset)))
        with self.assertRaisesRegex(live.Waiting, "29 February"):
            span(day(2028, 2, 29, 12), 720, offset)
        self.assertEqual(span(day(2028, 3, 1, 1), 720, offset)[1:], (60, 1440))
        self.assertEqual(span(day(2028, 2, 28, 22), 720, offset)[1:], (720, 119))
        self.assertEqual(span(day(2026, 2, 28, 22), 720, offset)[1:], (720, 1440))
        self.assertEqual(span(day(2026, 12, 31, 23, 30), 720, offset)[1:], (720, 29))

    def test_the_minutes_go_on_through_a_clock_change_of_the_building(self):
        s, _ = self.run_for(dt.datetime(2026, 3, 8, 7, 30, 20, tzinfo=UTC), 45)  # 02:00 local becomes 03:00 at 08:00 UTC
        targets = [dt.datetime.fromisoformat(r["target"]) for r in s.trend("zone_temp", 90)]
        self.assertTrue(all(b - a == MINUTE for a, b in zip(targets, targets[1:])))
        self.assertGreater(len(targets), 40)

    def test_readings_twice_unknown_points_and_a_clock_that_runs_ahead(self):
        clock = Building(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 60)
        s = self.begin(clock)
        rows = clock.rows(clock.t)
        self.assertEqual(s.push(rows)["new"], 5)
        self.assertEqual(s.push(rows)["duplicates"], 5)
        got = s.push([{"point": "door", "value": 1, "event": clock.t.isoformat()}])
        self.assertEqual((got["new"], got["unknown_points"]), (0, ["door"]))
        ahead = clock.t + dt.timedelta(seconds=30)
        self.assertEqual(s.push([{**rows[0], "event": ahead.isoformat()}], ahead.isoformat())["marked"], 1)
        self.assertEqual(s.status()["clocks"]["sender_ahead_s"], 30.0)

    def test_a_model_or_points_that_do_not_fit_change_nothing(self):
        clock = Building(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 60)
        s = self.begin(clock)
        before = (self.folder / "live.json").read_bytes()
        with self.assertRaises(ValueError):
            s.start(TEXT, ADAPTER.weather(), {}, {**live.HEADER, "points": [{"point": "x", "kind": "observation", "unit": "degC", "twin": "zone_temp_c"}]}, {})
        self.assertEqual((self.folder / "live.json").read_bytes(), before)
        nowhere = live.Live(ADAPTER, None)
        with self.assertRaisesRegex(ValueError, "TWIN_DB"):
            nowhere.start(TEXT, ADAPTER.weather(), {}, None, {})

    def test_an_engine_that_stops_is_started_again_and_the_reason_is_shown(self):
        clock = Building(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 60)
        s = self.begin(clock)
        self.history(clock, 20)
        real, calls = ADAPTER.advance, []

        def advance(*a, **more):
            calls.append(1)
            if len(calls) == 25:
                raise RuntimeError("EnergyPlus ended")
            return real(*a, **more)
        said = []
        wait = clock.wait
        clock.wait = lambda seconds, stop: (said.append(s.text), wait(seconds, stop))
        with mock.patch.object(ADAPTER, "advance", advance):
            self.finish(s)
        self.assertTrue(any("EnergyPlus ended. Next try" in x for x in said))
        self.assertEqual(len(s.book.rows("SELECT 1 FROM segments")), 2)
        self.assertGreater(len(s.trend("zone_temp", 60)), 25)


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed")
class RouteTests(unittest.TestCase):
    def test_over_http(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"TWIN_LIVE_DIR": tmp + "/live"}):
            app = api.create_app(ADAPTER)
            with TestClient(app) as http:
                self.assertEqual(http.get("/api/live").json()["state"], "off")
                self.assertEqual(http.post("/api/live/readings", json={"readings": []}).status_code, 409)
                self.assertEqual(http.post("/api/live/start", json={"header": {"format": "x"}}).status_code, 422)
                self.assertEqual(http.get("/api/live").json()["on"], False)
                self.assertEqual(http.post("/api/live/start", json={"by": "Ann"}).status_code, 200)
                now = dt.datetime.now(UTC).isoformat()
                got = http.post("/api/live/readings", json={"sent_at": now, "readings": [{"point": "zone_temp", "value": 20.5, "event": now}]})
                self.assertEqual((got.status_code, got.json()["new"]), (202, 1))
                state = http.get("/api/live").json()
                self.assertEqual((state["on"], state["connected"], state["by"]), (True, True, "Ann"))
                self.assertEqual(http.get("/api/live/trend").json()["rows"], [])
                self.assertEqual(http.post("/api/live/stop", json={}).json()["state"], "off")

    def test_who_may(self):
        from twin_server import auth
        tokens = {role: auth.new_token(role, role) for role in ("viewer", "operator")}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tokens.json"
            path.write_text(json.dumps({"tokens": [row for _, row in tokens.values()]}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"TWIN_LIVE_DIR": tmp + "/live", "TWIN_TOKENS_FILE": str(path)}), TestClient(api.create_app(ADAPTER)) as http:
                ask = lambda who, where: http.post(where, json={"readings": []}, headers={"Authorization": f"Bearer {tokens[who][0]}"}).status_code
                self.assertEqual([ask("viewer", f"/api/live/{x}") for x in ("start", "stop", "readings")], [403] * 3)
                self.assertEqual(ask("operator", "/api/live/readings"), 409)


if __name__ == "__main__":
    unittest.main()
