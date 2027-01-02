"""The live prediction (twin_server/live.py) with real EnergyPlus, a clock that the test moves and a made building that sends its readings over
the same method as the HTTP route. No waiting, no network, no equipment."""
import contextlib
import datetime as dt
import json
import math
import os
import sys
import tempfile
import threading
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
class LiveCase(unittest.TestCase):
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


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed")
class LiveTests(LiveCase):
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
            self.assertTrue(issue < seen <= target, r)  # the minute that ends at the target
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

        with mock.patch.object(s.base, "now", return_value=clock.now()):
            now = {r["point"]: r for r in s.latest()["points"]}
        self.assertEqual({p for p in now if now[p]["value"] is not None} >= {"zone_temp", "outdoor_temp"}, True)
        self.assertTrue(0 <= now["zone_temp"]["age_s"] <= 120, now)
        self.assertEqual(now["zone_temp"]["simulated"], s.last["predictions"]["zone_temp"]["simulated"])
        later = clock.now() + 30 * MINUTE  # the server still answers, and its simulation stood still: the answer says how old it is
        for at in (clock.now(), later):
            with mock.patch.object(s.base, "now", return_value=at):
                said = s.latest()
            self.assertEqual(said["simulated_for"], live.iso(dt.datetime.fromisoformat(s.last["target"])))
            self.assertAlmostEqual(said["simulated_age_s"], (at - dt.datetime.fromisoformat(s.last["target"])).total_seconds(), delta=0.1)

        got = s.comparison(60)  # the same minutes zone by zone, from the readings on disk
        doc = comparison.build("live", got["built"], got["bindings"], got["records"], got["known"], origin=got["origin"], tz=got["tz"])
        zone = doc["zones"][0]
        self.assertEqual((doc["mode"], doc["origin"], zone["point"]), ("live", "recorded", "zone_temp"))
        self.assertEqual(zone["corrected"], [r["predicted"] if r["status"] == "issued" else None for r in rows][-len(zone["corrected"]):])
        whole = zone["score"]["all"]  # nothing is warm, so nothing is scored, here as in the live score
        self.assertEqual((whole["scored"], whole["corrected"], whole["coverage"]), (0, None, 0.0))
        self.assertGreater(whole["not_scored"]["warming"], 30)
        self.assertGreater(sum(x is not None for x in zone["residual"]), 30)  # still shown
        self.assertEqual(set(zone["state"]) - {"ok", "stale"}, set())

    def test_steps_of_ten_minutes_follow_the_same_rules(self):
        start = dt.datetime(2026, 1, 12, 15, 3, 20, tzinfo=UTC)
        with mock.patch.object(live, "WARM_MINUTES", 60):
            s, clock = self.run_for(start, 130, history=95, step_minutes=10)
        records = self.records(s)
        self.assertTrue(all(dt.datetime.fromisoformat(r["target"]) - dt.datetime.fromisoformat(r["issue_at"]) == 10 * MINUTE for r in records))
        self.assertEqual({dt.datetime.fromisoformat(r["issue_at"]).minute % 10 for r in records}, {0})
        issued = [r for r in records if r["status"] == "issued"]
        self.assertGreaterEqual(len(issued), 12)
        self.assertEqual([r for r in records if r["status"] == "withheld"], [])
        rows = [r for r in s.trend("zone_temp", 180) if r["measured"] is not None]
        for r in rows:  # stored before its time, and compared with the minute that ends then
            stored, seen, target = (dt.datetime.fromisoformat(r[k]) for k in ("stored_at", "measured_at", "target"))
            self.assertTrue(stored < seen <= target < seen + MINUTE, r)
        score = s.score()
        self.assertEqual((score["not_predicted"], score["points"]["zone_temp"]["compared"] >= 8), (0, True), score)
        self.assertEqual(s.status()["options"]["step_minutes"], 10)
        self.assertIn("every 10 minutes", s.text)

    def test_the_step_comes_from_the_start_or_the_building_file_and_one_minute_is_not_named(self):
        clock = Building(dt.datetime(2026, 1, 12, 15, 3, 20, tzinfo=UTC), 1)
        s = self.service(clock)
        begin = lambda text=TEXT, **more: s.start(text, ADAPTER.weather(), {"version_id": "test"}, {**live.HEADER, **more.pop("header", {})}, more)["options"].get("step_minutes")
        with mock.patch.object(s, "_run"):
            self.assertIsNone(begin())
            self.assertEqual(begin(header={"step_minutes": 10}), 10)
            self.assertEqual(begin(header={"step_minutes": 10}, step_minutes=5), 5)
            self.assertIsNone(begin(header={"step_minutes": 10}, step_minutes=1))
            with self.assertRaisesRegex(ValueError, "step_minutes"):
                begin(step_minutes=7)
        fine = TEXT + "\nSurfaceProperty:HeatTransferAlgorithm, Roof, ConductionFiniteDifference;\n"
        self.assertEqual((forecast.longest_step(TEXT, 10), forecast.longest_step(fine, 10)), (10, 3))

    def test_warm_predictions_are_scored_with_their_sign(self):
        with mock.patch.object(live, "WARM_MINUTES", 60):
            s, clock = self.run_for(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 90, history=80)
            score = s.score()
        got = score["points"]["zone_temp"]
        rows = [r["error"] for r in s.trend("zone_temp", 180) if not r["not_scored"]]
        self.assertEqual(len(rows), got["compared"])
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
        rows = s.book.rows("SELECT measured, revision, predicted FROM truths WHERE target LIKE '%T15:51:%' ORDER BY id")
        self.assertEqual([r[1] for r in rows], [0, 1])
        self.assertAlmostEqual(rows[1][0] - rows[0][0], 3)
        self.assertEqual(rows[0][2], rows[1][2])
        self.assertEqual(next(r for r in s.trend("zone_temp", 90) if "T15:51" in r["target"])["measured"], rows[1][0])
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

    def test_weather_of_a_service_counts_longer_than_a_sensor_and_what_nobody_sends_is_named(self):
        """Noon at the building. The outdoor temperature stops for half an hour while the room goes on, once as a sensor and once from a weather service."""
        more = [{"point": p, "kind": "observation", "unit": u, "twin": f"weather.{t}", "optional": True} for p, u, t in (("sun_direct", "W/m2", "direct_w_m2"), ("outdoor_humidity", "%", "relative_humidity_pct"), ("wind_speed", "m/s", "wind_speed_m_s"))]
        seen = {}
        for source in (None, "web"):
            def send(minute, rows):
                sun = [{"point": "sun_direct", "value": 600.0, "event": rows[0]["event"]}]
                outdoor = [{**rows[1], **({"source": source} if source else {})}]
                return [rows[0], *([] if 18 <= minute.hour and 10 <= minute.minute else outdoor), *([] if minute.hour == 18 and minute.minute >= 30 else sun), *rows[2:]]
            clock = Building(dt.datetime(2026, 1, 12, 17, 30, 20, tzinfo=UTC), 75, send)
            self.folder = self.folder.parent / f"live-{source}"
            s = self.service(clock)
            with mock.patch.object(s, "_run"):
                s.start(TEXT, ADAPTER.weather(), {"version_id": "test"}, {**live.HEADER, "points": [*live.HEADER["points"], *more]}, {}, "a tester")
            self.history(clock, 30)
            self.finish(s)
            rows = {r["target"][11:16]: r for r in self.records(s)}
            with mock.patch.object(s.base, "now", return_value=clock.now()):
                latest = {r["point"]: r for r in s.latest()["points"]}
            outdoor, zone = latest["outdoor_temp"], latest["zone_temp"]
            self.assertEqual((zone["value"] is not None, zone["simulated"] is not None, zone["comparable"]), (True, True, source == "web"))  # both are there, and while withheld they are no comparison
            seen[source] = (rows["18:05"]["status"], rows["18:40"]["status"], rows["18:40"]["why"], outdoor["source"], outdoor["value"] is not None)
            noon = rows["18:05"]
            self.assertAlmostEqual(noon["weather_used"]["direct_w_m2"], 600, delta=1)  # EnergyPlus had the sun that was sent
            self.assertEqual((noon["weather"]["relative_humidity_pct"]["value"], "point" in noon["weather"]["relative_humidity_pct"], "point" in noon["weather"]["direct_w_m2"]), (50.0, False, True))
            self.assertEqual([r for r in rows.values() if r["weather"]["direct_w_m2"]["value"] not in (600.0,) and r["target"] < "2026-01-12T18:40" and r["status"] != "lead-in"], [])
            last = rows[max(rows)]
            self.assertEqual((last["weather"]["direct_w_m2"]["value"], "point" in last["weather"]["direct_w_m2"]), (0.0, False), last["weather"])
        self.assertEqual(seen[None], ("issued", "withheld", ["weather.dry_bulb_c is older than 900 s"], None, False))
        self.assertEqual(seen["web"], ("issued", "issued", [], "web", True))

    def test_only_weather_beside_the_temperature_is_optional(self):
        for twin in ("weather.dry_bulb_c", "zone_temp_c"):
            with self.assertRaisesRegex(ValueError, "optional"):
                live.telemetry.Header({**live.HEADER, "points": [{"point": "x", "kind": "observation", "unit": "degC", "twin": twin, "optional": True}]})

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
class OneRuleTests(LiveCase):
    """Score, trend and zone comparison count the same minutes, with the same reading, for one configuration at a time."""
    START = dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC)

    def zones(self, s, minutes=90, **more):
        got = s.comparison(minutes, **more)
        return comparison.build("live", got.pop("built"), got.pop("bindings"), got.pop("records"), got.pop("known"), limit=minutes, **got)["zones"][0]

    def agree(self, s, minutes=90):
        """The three answers, compared minute by minute and in their sums."""
        rows, zone, score = s.trend("zone_temp", minutes), self.zones(s, minutes), s.score(minutes)
        self.assertEqual([r["predicted"] if r["status"] == "issued" else None for r in rows], zone["corrected"])
        self.assertEqual([r["not_scored"] for r in rows], zone["not_scored"])
        self.assertEqual([r["error"] if r["status"] == "issued" else None for r in rows], zone["residual"])
        for r, y, state in zip(rows, zone["measured"], zone["state"]):
            self.assertEqual(state == "ok", r["measured"] is not None, r)
            if state == "ok":
                self.assertEqual(r["measured"], y)
        mine, whole = score["points"]["zone_temp"], zone["score"]["all"]
        self.assertEqual((mine["compared"], mine["not_scored"], mine["bias"], mine["rmse"], mine["rmse_of_no_change"]),
                         (whole["scored"], whole["not_scored"], *((whole["corrected"] or {}).get(k) for k in ("bias", "rmse")), (whole["nothing_changes"] or {}).get("rmse")))
        scored = [r["error"] for r in rows if not r["not_scored"]]
        self.assertEqual(len(scored), mine["compared"])
        if scored:
            self.assertAlmostEqual(sum(scored) / len(scored), mine["bias"], places=3)
        self.assertEqual(whole["minutes"], whole["scored"] + sum(whole["not_scored"].values()))
        return rows, zone, score

    def warm(self, minutes=40, warm=10, **more):
        with mock.patch.object(live, "WARM_MINUTES", warm):
            return self.run_for(self.START, minutes, **more)

    def changed(self, *changes, minute=50):
        """The zone reading of one minute comes again later: (minute of arrival, revision, what is different)."""
        kept = {}

        def send(at, rows):
            if at.minute == minute:
                kept["row"] = rows[0]
            return [*rows, *({**kept["row"], "revision": rev, **what} for when, rev, what in changes if kept and at.minute == when)]
        return send

    def test_a_withdrawn_measurement_stops_counting_everywhere(self):
        s, _ = self.warm(send=self.changed((52, 1, {"quality": "bad"})))
        rows, zone, score = self.agree(s)
        gone = next(r for r in rows if "T15:51" in r["target"])
        self.assertEqual((gone["measured"], gone["error"], gone["not_scored"], gone["revision"]), (None, None, "withdrawn", 1))
        self.assertIsNotNone(gone["predicted"])
        self.assertEqual(score["points"]["zone_temp"]["not_scored"]["withdrawn"], 1)
        self.assertLess(score["points"]["zone_temp"]["availability"], 1.0)
        story = s.book.rows("SELECT revision, measured IS NULL, predicted FROM truths WHERE target LIKE '%T15:51:%' ORDER BY id")
        self.assertEqual([r[:2] for r in story], [(0, 0), (1, 1)])  # both stay in the book
        self.assertEqual(story[0][2], story[1][2])

    def test_withdrawn_and_given_again_and_the_same_revision_twice(self):
        s, _ = self.warm(send=self.changed((52, 1, {"quality": "bad"}), (53, 1, {"quality": "bad"}), (54, 2, {}), (55, 2, {})))
        rows, _, _ = self.agree(s)
        back = next(r for r in rows if "T15:51" in r["target"])
        self.assertEqual((back["revision"], back["not_scored"]), (2, ""))
        self.assertEqual(s.book.rows("SELECT revision, measured IS NULL FROM truths WHERE target LIKE '%T15:51:%' ORDER BY id"), [(0, 0), (1, 1), (2, 0)])

    def test_another_reading_of_the_same_minute_takes_the_place(self):
        kept = {}

        def send(at, rows):
            if at.minute == 50:
                kept["row"] = {**rows[0], "event": (at + dt.timedelta(seconds=20)).isoformat(), "value": rows[0]["value"] + 1}
            return [*rows, *([kept["row"]] if at.minute == 51 else [{**kept["row"], "quality": "bad", "revision": 1}] if at.minute == 53 else [])]
        s, _ = self.warm(send=send)
        rows, _, _ = self.agree(s)
        r = next(r for r in rows if "T15:51" in r["target"])
        self.assertEqual((r["measured_at"][14:19], r["not_scored"]), ("50:05", ""))
        self.assertEqual([x[0][14:19] for x in s.book.rows("SELECT event FROM truths WHERE target LIKE '%T15:51:%' ORDER BY id")], ["50:05", "50:25", "50:05"])

    def test_a_correction_long_after_the_minute_and_after_a_restart(self):
        with mock.patch.object(live, "SEGMENT_MINUTES", 20):  # a new segment begins in between
            s, _ = self.warm(60, send=self.changed((20, 1, {"quality": "bad"}), minute=50))
        self.assertGreater(len(s.book.rows("SELECT 1 FROM segments")), 1)
        rows, _, _ = self.agree(s, 120)
        self.assertEqual(next(r for r in rows if "T15:51" in r["target"])["not_scored"], "withdrawn")

    def test_a_restart_between_the_withdrawal_and_the_next_minute(self):
        s, clock = self.warm(24, send=None)
        row = next(r for r in clock.sent if r["point"] == "zone_temp" and "T15:45" in r["event"])
        s.push([{**row, "quality": "bad", "revision": 1}])
        s.close()
        clock.end = clock.t + 20 * MINUTE
        with mock.patch.object(live, "WARM_MINUTES", 10):
            again = self.service(clock)
            with mock.patch.object(again, "_run"):
                again.open()
            self.finish(again)
        rows, _, _ = self.agree(again)
        self.assertEqual(next(r for r in rows if "T15:46" in r["target"])["not_scored"], "withdrawn")

    def test_nothing_warm_means_no_score_anywhere(self):
        s, _ = self.run_for(self.START, 40)
        _, zone, score = self.agree(s)
        self.assertEqual((score["issued_warm"], score["points"]["zone_temp"]["compared"], zone["score"]["all"]["scored"]), (0, 0, 0))
        self.assertIsNone(score["points"]["zone_temp"]["rmse"])

    def test_the_newest_minutes_are_provisional(self):
        s, _ = self.warm()
        rows, _, score = self.agree(s)
        now = s.base.now()
        for r in rows:
            self.assertEqual(r["not_scored"] == "provisional", now - dt.datetime.fromisoformat(r["target"]) < live.SETTLE, r)
        self.assertGreater(score["points"]["zone_temp"]["not_scored"]["provisional"], 2)

    def test_sensors_that_sample_at_other_seconds(self):
        for second in (0, 5, 30, 55):
            with self.subTest(second=second):
                self.folder = self.folder.with_name(f"live-{second}")

                clock = Building(self.START, 70)
                clock.next = self.START.replace(second=max(5, second))  # it arrives after it was measured
                clock.change = lambda at, rows, second=second: [{**r, "event": at.replace(second=second).isoformat()} for r in rows]
                with mock.patch.object(live, "WARM_MINUTES", 10):
                    s = self.begin(clock)
                    self.history(clock, 30)
                    self.finish(s)
                rows, _, score = self.agree(s)
                self.assertGreater(score["points"]["zone_temp"]["compared"], 25)
                for r in rows:
                    if r["measured_at"]:
                        event, target = dt.datetime.fromisoformat(r["measured_at"]), dt.datetime.fromisoformat(r["target"])
                        self.assertTrue(target - MINUTE < event <= target)

    def test_another_model_with_the_same_points_has_its_own_history(self):
        s, clock = self.warm(24)
        old = s.score(90)
        clock.end = clock.t + 20 * MINUTE
        other = TEXT.replace("\n", "\n! another model\n", 1)
        with mock.patch.object(live, "WARM_MINUTES", 10):
            with mock.patch.object(s, "_run"):
                s.start(other, ADAPTER.weather(), {"version_id": "other"}, None, {}, "a tester")
            self.assertEqual(s.last, {})
            self.assertEqual((s.trend("zone_temp", 90), s.score(90)["issued"]), ([], 0))
            self.finish(s)
        rows, _, score = self.agree(s)
        self.assertNotEqual(score["setup"], old["setup"])
        self.assertLess(len(rows), 25)
        self.assertEqual({r["setup"] for r in rows}, {score["setup"]})
        self.assertEqual([(o["setup"], o["minutes"]) for o in score["other_setups"]], [(old["setup"], old["issued"] + old["withheld"])])
        before = s.trend("zone_temp", 90, setup=old["setup"])
        self.assertEqual(len(before), old["issued"] + old["withheld"])
        self.assertEqual(len(self.zones(s, 90, setup=old["setup"])["corrected"]), len(before))
        with self.assertRaises(KeyError):
            s.trend("zone_temp", 90, setup="nothing")

    def test_other_options_weather_or_units_are_another_configuration(self):
        clock = Building(self.START, 60)
        s = self.begin(clock)
        seen = [s.setup]
        header = json.loads(json.dumps(live.HEADER))
        header["points"][0]["unit"] = "degF"
        with mock.patch.object(s, "_run"):
            for args in ((ADAPTER.weather(), None, {"correction_minutes": 9.0}), (ADAPTER.weather() + b"\n", None, {}), (ADAPTER.weather(), header, {}), (ADAPTER.weather(), None, {})):
                clock.t += dt.timedelta(seconds=1)
                s.start(TEXT, args[0], {"version_id": "test"}, args[1], args[2])
                seen.append(s.setup)
        self.assertEqual((len(set(seen)), seen[0]), (4, seen[-1]))

    def test_a_target_that_was_predicted_twice_counts_once(self):
        s, _ = self.warm()
        first = s.trend("zone_temp", 90)
        segment, k, target = s.book.rows("SELECT segment, k, target FROM steps WHERE target LIKE '%T15:45:%'")[0]
        row = s.book.rows("SELECT * FROM steps WHERE segment = ? AND k = ?", segment, k)[0]
        doc = json.loads(zlib.decompress(row[6]))
        doc["predictions"]["zone_temp"]["value"] += 5
        began, about = s.book.rows("SELECT began_at, doc FROM segments")[0]
        s.book.add("segments", "again", began, about)
        s.book.add("steps", "again", k, *row[2:6], zlib.compress(json.dumps(doc).encode()), row[7], live.iso(dt.datetime.fromisoformat(row[8]) + MINUTE), *row[9:])
        rows, _, score = self.agree(s)
        self.assertEqual([r["predicted"] for r in rows], [r["predicted"] for r in first])
        self.assertEqual(score["overlapping"], 1)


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
                # what was delivered is not what was taken: an unknown point and a reading that can not be used are named
                got = http.post("/api/live/readings", json={"readings": [{"point": "zone_temp", "value": 20.5, "event": now}, {"point": "outdoor_temp", "value": 1, "event": "soon"}, {"point": "nobody", "value": 1, "event": now}]}).json()
                self.assertEqual({k: got[k] for k in ("new", "duplicates", "refused", "marked", "unknown", "unknown_points", "taken_points")}, {"new": 0, "duplicates": 1, "refused": 1, "marked": 0, "unknown": 1, "unknown_points": ["nobody"], "taken_points": ["zone_temp"]})
                # the same bad readings again: refused and marked once more, and no proof that anything arrived
                late = (dt.datetime.now(UTC) + dt.timedelta(hours=1)).isoformat()
                bad = [{"point": "outdoor_temp", "value": 1, "event": "soon"}, {"point": "zone_temp", "value": 20, "event": late}]
                for _ in range(2):
                    got = http.post("/api/live/readings", json={"readings": bad, "sender": "x"}).json()
                    self.assertEqual({k: got[k] for k in ("duplicates", "refused", "marked", "usable", "taken_points")}, {"duplicates": 0, "refused": 1, "marked": 1, "usable": 0, "taken_points": []})
                sent_by = lambda: {p["point"]: p["sent_by"] for p in http.get("/api/live").json()["points"]}["zone_temp"]
                self.assertEqual(sent_by(), [""])  # a reading that does not count names nobody
                self.assertEqual(got["session"], http.get("/api/live").json()["session"])
                self.assertEqual(http.get("/api/live/latest").json()["session"], got["session"])
                state = http.get("/api/live").json()
                self.assertEqual((state["on"], state["connected"], state["by"]), (True, True, "Ann"))
                trend = http.get("/api/live/trend").json()
                self.assertEqual((trend["rows"], trend["session"], trend["setup"]), ([], got["session"], state["score"]["setup"]))
                self.assertEqual(http.post("/api/live/stop", json={}).json()["state"], "off")
                self.assertIsNone(http.get("/api/live/trend").json()["session"])

    def test_a_reading_that_the_model_can_not_use_is_no_proof(self):
        clock = Building(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 60)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(live.Live, "_run", lambda self: None):
            s = live.Live(ADAPTER, Path(tmp), clock=clock)
            header = {**live.HEADER, "points": [{**p, "range": [0, 50]} if p["point"] == "zone_temp" else p for p in live.HEADER["points"]]}
            s.start(TEXT, ADAPTER.weather(), {"version_id": "test"}, header, {})
            by = lambda of: {p["point"]: p["sent_by"] for p in of.status()["points"]}["zone_temp"]
            room = lambda n, **more: [{"point": "zone_temp", "event": (clock.t - dt.timedelta(seconds=n)).isoformat(), **more}]
            bad = [{"value": "broken"}, {"value": True}, {"value": None}, {"value": 20, "unit": "kW"}, {"value": 200}, {"value": 20, "quality": "fault"}]
            for n, more in enumerate(bad):
                for _ in range(2):  # also when it comes once more
                    with self.subTest(**more):
                        got = s.push(room(n, **more), sender="edge")
                        self.assertEqual((got["usable"], got["taken_points"], by(s)), (0, [], []))
            self.assertEqual({p["point"]: p["value"] for p in s.latest()["points"]}["zone_temp"], None)
            again = live.Live(ADAPTER, Path(tmp), clock=clock)
            again.open()
            self.assertEqual(by(again), [])  # and none of them counts after a restart
            again.close()
            for _ in range(2):
                self.assertEqual(s.push(room(10, value=68, unit="degF"), sender="edge")["usable"], 1)  # 20 °C: inside, in another unit
            self.assertEqual(by(s), ["edge"])
            s.close()

    def test_readings_of_another_building_are_refused(self):
        clock = Building(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 60)
        rows = [{"point": "zone_temp", "value": 20.0, "event": clock.t.isoformat()}]  # every house has this name
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(live.Live, "_run", lambda self: None):
            s = live.Live(ADAPTER, Path(tmp), clock=clock)
            s.start(TEXT, ADAPTER.weather(), {"version_id": "test"}, {**live.HEADER, "building": "house_a-1"}, {})
            with self.assertRaisesRegex(live.OtherSession, "house_a-1.*house_b-2"):
                s.push(rows, building="house_b-2")
            self.assertEqual((s.pushed["accepted"], s.latest()["building"], s.latest()["simulated_age_s"]), (0, "house_a-1", None))
            self.assertEqual(s.push(rows, building="house_a-1")["new"], 1)
            with self.assertRaisesRegex(live.OtherSession, "do not name"):
                s.push(rows)
            again = live.Live(ADAPTER, Path(tmp), clock=clock)
            again.open()
            with self.assertRaises(live.OtherSession):
                again.push(rows, building="house_b-2")
            again.close()
            s.close()

    def test_another_building_begins_with_nothing_of_the_one_before(self):
        clock = Building(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 60)
        rows = [{"point": "zone_temp", "value": 26.7, "event": (clock.t - n * MINUTE).isoformat()} for n in range(180)]

        def link(s, name, by=""):
            clock.t += dt.timedelta(seconds=1)
            s.start(TEXT, ADAPTER.weather(), {"version_id": "test"}, {**live.HEADER, **({"building": name} if name else {})}, {}, by)
        seen = lambda s: (len(s._carried(clock.t - dt.timedelta(days=2))), next(p["value"] for p in s.latest()["points"] if p["point"] == "zone_temp"), s.status()["points"][0]["sent_by"])
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(live.Live, "_run", lambda self: None):
            s = live.Live(ADAPTER, Path(tmp), clock=clock)
            link(s, "shop-1-a")
            s.push(rows, building="shop-1-a", sender="edge")
            first = s.setup
            self.assertEqual(seen(s)[:2], (180, 26.7))
            link(s, "shop-1-a", "again")  # the same building goes on with its readings
            self.assertEqual((seen(s)[0], s.setup), (180, first))
            for name in ("shop-1-b", ""):  # the same model, weather and points, and another building
                with self.subTest(name):
                    link(s, "shop-1-a")
                    s.push(rows, building="shop-1-a", sender="edge")
                    link(s, name)
                    self.assertEqual(seen(s), (0, None, []))
                    self.assertNotEqual(s.setup, first)
            with self.assertRaises(live.OtherSession):
                s.push(rows, building="shop-1-a")  # and a link without a name takes none that have one
            s.close()

    def test_forecasts_of_the_weather_do_not_make_everything_be_read(self):
        clock = Building(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 60)
        header = {**live.HEADER, "points": [*live.HEADER["points"], {**next(p for p in live.HEADER["points"] if p["point"] == "outdoor_temp"), "point": "outdoor_forecast", "kind": "forecast"}]}
        with tempfile.TemporaryDirectory() as tmp, live.inbox.Inbox(Path(tmp) / "box.db", header, clock=clock) as box:
            for n in range(200):
                clock.t += dt.timedelta(hours=6)
                box.ingest({"readings": [{"point": "zone_temp", "value": 20 + n % 3, "event": clock.t.isoformat()}, {"point": "outdoor_forecast", "value": n % 7, "event": (clock.t + dt.timedelta(days=5)).isoformat()}]})
            since = clock.t - 60 * MINUTE
            with mock.patch.object(live.inbox.json, "loads", side_effect=json.loads) as reads:
                got = box.readings_since(since)
            self.assertEqual(got, [d for _, _, d in box.entries("reading") if dt.datetime.fromisoformat(d["event"]) >= since])
            self.assertEqual(len(got), 22)
            self.assertLess(reads.call_count, 150)  # of 400

    def test_the_newest_readings_are_found_from_the_end(self):
        clock = Building(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 60)
        with tempfile.TemporaryDirectory() as tmp:
            with live.inbox.Inbox(Path(tmp) / "box.db", live.HEADER, clock=clock) as box:
                for n in range(300):
                    clock.t += MINUTE
                    late = 90 if n % 50 == 49 else 0  # some were sent an hour and a half later
                    box.ingest({"readings": [{"point": "zone_temp", "value": 20 + n % 3, "event": (clock.t - late * MINUTE).isoformat()}]})
                for back in (0, 1, 60, 100, 400):
                    since = clock.t - back * MINUTE
                    self.assertEqual(box.readings_since(since), [d for _, _, d in box.entries("reading") if dt.datetime.fromisoformat(d["event"]) >= since])
                with mock.patch.object(live.inbox.json, "loads", side_effect=json.loads) as reads:
                    box.readings_since(clock.t - 10 * MINUTE)
                self.assertLess(reads.call_count, 20)

    def test_who_sent_the_readings_of_a_point(self):
        clock, room = Building(dt.datetime(2026, 1, 12, 15, 0, 20, tzinfo=UTC), 60), lambda at, v=20.0: [{"point": "zone_temp", "value": v, "event": at.isoformat()}]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(live.Live, "_run", lambda self: None):
            s = live.Live(ADAPTER, Path(tmp), clock=clock)
            s.start(TEXT, ADAPTER.weather(), {"version_id": "test"}, None, {})
            by = lambda of=None: {p["point"]: p["sent_by"] for p in (of or s).status()["points"]}["zone_temp"]
            self.assertEqual(by(), [])
            self.assertEqual(s.push(room(clock.t), sender="edge")["usable"], 1)
            self.assertEqual(by(), ["edge"])
            s.push(room(clock.t - 20 * MINUTE), sender="other")  # older than what can be shown
            self.assertEqual(by(), ["edge"])
            s.push(room(clock.t - MINUTE), sender="other")
            self.assertEqual(by(), ["edge", "other"])
            again = live.Live(ADAPTER, Path(tmp), clock=clock)  # a restart of the server forgets nobody
            again.open()
            self.assertEqual(by(again), ["edge", "other"])
            again.close()
            clock.t += 14 * MINUTE + dt.timedelta(seconds=30)
            s.push(room(clock.t), sender="edge")
            self.assertEqual(by(), ["edge"])
            s.close()

    def test_made_and_measured_readings_never_share_a_session(self):
        now = dt.datetime.now(UTC).isoformat()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"TWIN_LIVE_DIR": tmp + "/live"}), TestClient(api.create_app(ADAPTER)) as http:
            ask = lambda path, **body: http.post(f"/api/live/{path}", json=body)
            send = lambda **more: ask("readings", readings=[{"point": "zone_temp", "value": 20.5, "event": now}], **more).status_code
            real = ask("start", by="a building", replaces="").json()["session"]
            made = {"header": {**live.HEADER, "origin": "synthetic"}, "exclusive": True}
            for before in ("", "of last week"):
                self.assertEqual(ask("start", replaces=before, **made).status_code, 409)
            self.assertEqual([send(), send(session=real), send(session="of last week")], [202, 202, 409])
            self.assertEqual(ask("stop", session="of last week").status_code, 409)
            state = http.get("/api/live").json()
            self.assertEqual((state["on"], state["session"], state["origin"], state["by"]), (True, real, "recorded", "a building"))
            mine = ask("start", replaces=real, **made).json()
            self.assertEqual((mine["origin"], [send(), send(session=real), send(session=mine["session"])]), ("synthetic", [409, 409, 202]))  # a real sensor does not slip into practice either
            self.assertEqual(ask("stop", session=mine["session"]).json()["session"], None)

    def test_a_start_names_its_own_session_also_when_another_start_follows_at_once(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"TWIN_LIVE_DIR": tmp + "/live"}), TestClient(api.create_app(ADAPTER)) as http:
            began, go, got, run = threading.Event(), threading.Event(), {}, live.Live._run

            def slow(service):  # the first start is not done yet when the second one comes
                run(service)
                if service.settings["by"] == "practice link":
                    began.set()
                    go.wait(20)

            def start(by, origin):
                got[by] = http.post("/api/live/start", json={"by": by, "header": {**live.HEADER, "origin": origin}}).json()
            with mock.patch.object(live.Live, "_run", slow):
                first = threading.Thread(target=start, args=("practice link", "synthetic"))
                first.start()
                self.assertTrue(began.wait(60))
                second = threading.Thread(target=start, args=("a building", "recorded"))
                second.start()
                second.join(1)
                self.assertTrue(second.is_alive())  # it waits for its turn
                go.set()
                first.join(60)
                second.join(60)
            self.assertEqual([(got[x]["by"], got[x]["origin"]) for x in ("practice link", "a building")], [("practice link", "synthetic"), ("a building", "recorded")])
            self.assertNotEqual(got["practice link"]["session"], got["a building"]["session"])
            self.assertEqual(http.get("/api/live").json()["session"], got["a building"]["session"])
            self.assertEqual(http.post("/api/live/readings", json={"readings": [], "session": got["practice link"]["session"]}).status_code, 409)  # the one that was replaced learns it with its next word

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
