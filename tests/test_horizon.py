"""Looks ahead: only what had arrived by the moment of issue is used, and what is assumed after it is said."""
import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
import test_forecast as tf  # noqa: E402
from twin_server import forecast, horizon, telemetry  # noqa: E402

at, r = tf.at, tf.r
LEAD, ISSUE = 1500, at(1500)
HEAD = {"format": telemetry.FORMAT, "origin": "synthetic", "points": [
    {"point": "OA", "kind": "observation", "twin": "weather.dry_bulb_c", "unit": "degC"}, {"point": "SUN", "kind": "observation", "twin": "weather.direct_w_m2", "unit": "W/m2"},
    {"point": "T", "kind": "observation", "twin": "zone.temp_c", "unit": "degC"}, {"point": "SP", "kind": "command", "twin": "zone.setpoint_c", "unit": "degC", "expires_s": 300}]}
TABLE = {"profile": "generic", "points": [
    {"name": "zone.temp_c", "direction": "output", "unit": "degC", "value_type": "number", "writable": False, "variable": "x", "key": "y"},
    {"name": "zone.setpoint_c", "direction": "input", "unit": "degC", "value_type": "number", "writable": True, "low": 10, "high": 30, "senses": "zone.temp_c", "actuator": ["a", "b", "c"]},
    *({"name": f"weather.{k}", "direction": "input", "unit": u, "value_type": "number", "writable": True, "low": -60, "high": 2000, "actuator": ["w", k, "c"]} for k, u in (("dry_bulb_c", "degC"), ("direct_w_m2", "W/m2")))]}


def rows(until=LEAD + 200):
    """Outdoor: 10 degrees and an hour of 15 after minute 100 of each day; sun in the same hour."""
    warm = lambda i: 100 <= i % 1440 < 160
    return ([r("OA", i, 15.0 if warm(i) else 10.0) for i in range(-1, until)] + [r("SUN", i, 500.0 if warm(i) else 0.0) for i in range(-1, until)]
            + [r("T", i, 20.0, late=0.1) for i in range(until)] + [r("SP", i, 21.0) for i in range(0, until, 4)])


def look(given=None, minutes=240, **more):
    source, adapter = telemetry.MemorySource(HEAD, rows() if given is None else given), tf.Box()

    def planned(adapter, text, epw, source, body):
        cfg = forecast.settings(body)
        return {"config": cfg, "begin": at(0).isoformat(), "first": ISSUE.isoformat(), "utc_offset_h": 0, "table": TABLE, "bindings": telemetry.bind(source.header, TABLE["points"]), "targets": ["T"],
                "weather_points": {"observation": {"dry_bulb_c": "OA", "direct_w_m2": "SUN"}}}
    with mock.patch.object(forecast, "plan", planned), mock.patch.object(forecast, "made_weather", lambda epw, v: b"w"), mock.patch.object(forecast.model, "live_idf", lambda text, day: text):
        got = horizon.look_ahead(horizon.Ahead(adapter, "text", b"epw", source, ISSUE, minutes, LEAD, **more))
    return got, adapter.given[LEAD:]


class HorizonTests(unittest.TestCase):
    def test_what_arrives_after_the_issue_changes_nothing(self):
        a, given = look()
        b, _ = look(rows(LEAD))
        c, _ = look(rows(LEAD) + [r("T", LEAD - 5, 35.0, late=6.0), r("OA", LEAD + 1, 40.0)])
        self.assertEqual(a["targets"], b["targets"])
        self.assertEqual(a["targets"], c["targets"])
        self.assertEqual(a["targets"]["T"]["last"], 20.0)

    def test_weather_as_the_day_before(self):
        got, given = look()  # issued at minute 60 of the day; the warm hour of the day before was from minute 40 to 100 on after it
        outdoor = [g["weather.dry_bulb_c"] for g in given]
        self.assertEqual({round(v, 3) for v in outdoor[:39]}, {10.0})
        self.assertEqual({round(v, 3) for v in outdoor[39:99]}, {15.0})
        self.assertEqual({g["weather.direct_w_m2"] for g in given[39:99]}, {500.0})
        self.assertIn("newest value, moved as the day before", got["assumed"]["weather"]["dry_bulb_c"])

    def test_weather_that_stays(self):
        got, given = look(weather="persistence")
        self.assertEqual({g["weather.dry_bulb_c"] for g in given}, {10.0})

    def test_without_a_day_before_the_newest_value_stays(self):
        got, given = look([x for x in rows() if x["point"] != "OA" or x["event"] >= at(LEAD - 30).isoformat() or x["event"] < at(1).isoformat()])
        self.assertEqual({g["weather.dry_bulb_c"] for g in given[:30]}, {10.0})
        self.assertNotIn("newest value, moved as the day before", got["assumed"]["weather"]["dry_bulb_c"])

    def test_more_than_a_day_ahead_uses_the_last_known_day(self):
        _, given = look(minutes=1440)
        self.assertEqual({round(g["weather.dry_bulb_c"], 3) for g in given[39:99]}, {15.0})

    def test_commands_are_held_though_they_would_expire(self):
        got, given = look()
        self.assertEqual({g["zone.setpoint_c"] for g in given}, {21.0})

    def test_a_plan_changes_them(self):
        plan = [{"at": at(LEAD + 30).isoformat(), "twin": "zone.setpoint_c", "value": 25.0}, {"at": at(LEAD + 90).isoformat(), "twin": "zone.setpoint_c", "value": None}]
        got, given = look(commands=plan)
        self.assertEqual([given[i].get("zone.setpoint_c") for i in (29, 30, 89, 90)], [21.0, 25.0, 25.0, None])
        self.assertEqual(got["assumed"]["commands"], {"zone.setpoint_c": ["planned", "used"]})
        self.assertGreater(got["targets"]["T"]["values"][85], got["targets"]["T"]["values"][20])

    def test_what_can_not_be_is_refused(self):
        for more in ({"weather": "sunny"}, {"minutes": 0}, {"minutes": 9999}, {"commands": "guess"}, {"commands": [{"at": ISSUE.isoformat(), "twin": "zone.other", "value": 1}]},
                     {"commands": [{"at": ISSUE.isoformat(), "twin": "zone.setpoint_c", "value": 99}]}, {"commands": {"point": "T", "band": 0.5, "setpoints": [{"at": ISSUE.isoformat(), "heat": 20, "cool": 25}]}}):
            with self.subTest(more), self.assertRaises((ValueError, KeyError)):
                look(**more)

    def test_the_thermostat(self):
        t = horizon.Thermostat({"point": "T", "band": 0.5, "setpoints": [{"at": at(0).isoformat(), "heat": 20, "cool": 25}, {"at": at(60).isoformat(), "heat": 17, "cool": 28}]})
        off = {"unit_enable": 0.0, "heating_setpoint_c": 10.0}
        on = t(at(1), 19.4, off)
        self.assertEqual(on, {"heating_setpoint_c": 30.0, "cooling_setpoint_c": 40.0, "unit_enable": 1.0})
        self.assertEqual(t(at(2), 20.4, on)["unit_enable"], 1.0)
        self.assertEqual(t(at(2), 20.4, off)["unit_enable"], 0.0)
        self.assertEqual(t(at(2), 20.6, on)["unit_enable"], 0.0)
        self.assertEqual(t(at(61), 19.4, off)["unit_enable"], 0.0)  # the setback
        cooling = t(at(3), 25.6, off)
        self.assertEqual((cooling["cooling_setpoint_c"], cooling["heating_setpoint_c"]), (14.0, 10.0))
        self.assertEqual(t(at(3), 24.6, cooling)["unit_enable"], 1.0)
        for bad in ({"band": 0}, {"setpoints": []}, {"setpoints": [{"at": at(0).isoformat(), "heat": 26, "cool": 25}]}):
            with self.assertRaises(ValueError):
                horizon.Thermostat({"point": "T", "band": 0.5, "setpoints": [{"at": at(0).isoformat(), "heat": 20, "cool": 25}], **bad})


if __name__ == "__main__":
    unittest.main()
