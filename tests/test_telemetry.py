"""The contract for recorded data: times, units, order, revisions, quality, and what each point stands for."""
from __future__ import annotations

import datetime as dt
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))

import isolated_twin  # noqa: E402,F401
from twin_server import telemetry  # noqa: E402

UTC = dt.timezone.utc
T0 = dt.datetime(2026, 7, 15, 12, 0, tzinfo=UTC)
at = lambda minutes, seconds=0: T0 + dt.timedelta(minutes=minutes, seconds=seconds)


def header(*points, **more):
    return {"format": telemetry.FORMAT, "origin": "synthetic", "points": list(points) or [{"point": "T", "kind": "observation", "twin": "zone.temp_c", "unit": "degF"}], **more}


def row(minutes, value, late=0, **more):
    return {"point": "T", "event": at(minutes).isoformat(), "receipt": at(minutes + late).isoformat(), "value": value, **more}


def known(rows, until, head=None, units=None):
    source = telemetry.MemorySource(head or header(), rows)
    k = telemetry.Known(source.header, units or {"T": "degC"})
    k.accept(source.poll(until))
    return k, source


class TimeTests(unittest.TestCase):
    def test_a_reading_is_unknown_until_it_arrives(self):
        k, source = known([row(0, 68), row(5, 77, late=10)], at(14, 59))
        self.assertEqual(k.newest("T", at(14))["event"], at(0))
        k.accept(source.poll(at(15)))
        got = k.newest("T", at(15))
        self.assertEqual((got["event"], got["value"], got["age_s"]), (at(5), 25.0, 600.0))

    def test_late_and_shuffled_rows_end_in_the_order_of_events(self):
        k, _ = known([row(3, 70), row(1, 68, late=5), row(2, 69, late=3)], at(10))
        self.assertEqual(k.order["T"], [at(1), at(2), at(3)])
        self.assertEqual(k.excluded, {"out of order, put in its place": 2})
        self.assertEqual(k.newest("T", at(2))["event"], at(2))

    def test_the_hour_that_exists_twice_needs_a_choice(self):
        head = header(tz="America/Chicago")
        source = telemetry.MemorySource(head, [{"point": "T", "event": "2026-11-01T01:30:00", "value": 68}, {"point": "T", "event": "2026-11-01T01:30:00", "fold": 1, "value": 69}, {"point": "T", "event": "2026-03-08T02:30:00", "value": 70},
                                               {"point": "T", "event": "2026-11-01T01:30:00", "fold": 0, "value": 68}])
        self.assertEqual([r["event"].hour for r in source.poll(dt.datetime(2027, 1, 1, tzinfo=UTC))], [6, 7])
        self.assertEqual([r["number"] for r in source.refused], [1, 3])

    def test_a_time_without_offset_needs_a_zone(self):
        source = telemetry.MemorySource(header(), [{"point": "T", "event": "2026-07-15T12:00:00", "value": 68}])
        self.assertIn("names no time zone", source.refused[0]["why"])

    def test_a_leap_day_is_an_ordinary_day_of_the_recording(self):
        source = telemetry.MemorySource(header(), [{"point": "T", "event": "2028-02-29T12:00:00+00:00", "value": 68}, {"point": "T", "event": "2026-02-29T12:00:00+00:00", "value": 68}])
        self.assertEqual(len(source.refused), 1)

    def test_a_mean_named_by_its_beginning_belongs_to_its_end(self):
        head = header({"point": "T", "kind": "observation", "twin": "zone.temp_c", "unit": "degC", "interval": "mean_begin", "interval_s": 300})
        source = telemetry.MemorySource(head, [{"point": "T", "event": at(0).isoformat(), "value": 20}])
        self.assertEqual(source.poll(at(4, 59)), [])  # not over yet, so nobody can know it
        self.assertEqual(source.poll(at(5))[0]["event"], at(5))

    def test_nothing_arrives_before_it_happened_except_a_forecast(self):
        early = {"event": at(60).isoformat(), "receipt": at(0).isoformat(), "value": 68}
        head = header({"point": "T", "kind": "observation", "unit": "degC"}, {"point": "F", "kind": "forecast", "unit": "degC"})
        source = telemetry.MemorySource(head, [{"point": "T", **early}, {"point": "F", **early}])
        self.assertEqual([r["why"] for r in source.refused], ["arrived before it happened"])
        self.assertEqual(source.poll(at(0))[0]["point"], "F")


class ValueTests(unittest.TestCase):
    def test_duplicates_revisions_and_bad_values_are_counted(self):
        k, _ = known([row(0, 68), row(0, 68), row(1, 90), row(1, 70, late=1, revision=1), row(2, 71, quality="bad"), row(3, None), row(4, 68, unit="kPa")], at(9))
        self.assertEqual(k.excluded, {"duplicate": 1, "replaced by a later revision": 1, "quality bad": 1, "no finite number": 1, "no conversion from kPa to degC": 1})
        got = k.newest("T", at(9))
        self.assertAlmostEqual(got["value"], (70 - 32) / 1.8)
        self.assertEqual((got["event"], got["passed"]), (at(1), 3))

    def test_an_older_revision_that_comes_later_does_not_win(self):
        k, _ = known([row(1, 70, revision=2), row(1, 90, late=5, revision=1)], at(9))
        self.assertEqual(k.newest("T", at(9))["revision"], 2)

    def test_a_revision_does_not_change_an_answer_given_before(self):
        k, source = known([row(1, 70), row(1, 90, late=5, revision=1)], at(2))
        before = k.newest("T", at(2))
        k.accept(source.poll(at(9)))
        self.assertAlmostEqual(before["value"], (70 - 32) / 1.8)
        self.assertAlmostEqual(k.newest("T", at(9))["value"], (90 - 32) / 1.8)

    def test_every_unit_pair_goes_to_the_right_place(self):
        for value, unit, wanted, expected in ((212, "degF", "degC", 100), (50, "%", "1", 0.5), (2, "kW", "W", 2000), (10, "mph", "m/s", 4.4704), (36, "km/h", "m/s", 10)):
            self.assertAlmostEqual(telemetry.convert(value, unit, wanted), expected, places=4)
        with self.assertRaises(ValueError):
            telemetry.convert(500, "cfm", "kg/s")  # needs an air density

    def test_a_released_command_is_a_value(self):
        head = header({"point": "T", "kind": "command", "twin": "x", "unit": "degC"})
        k, _ = known([row(0, 21), row(1, None)], at(2), head)
        self.assertIsNone(k.newest("T", at(2))["value"])
        self.assertEqual(k.newest("T", at(2))["event"], at(1))


class SourceTests(unittest.TestCase):
    def test_lines_and_single_rows_give_the_same_readings(self):
        rows = [row(3, 70), row(1, 68, late=5), row(2, None), row(2, 69, late=3, revision=1)]
        text = "\n".join(json.dumps(x) for x in (header(), *rows)) + "\n"
        file = telemetry.MemorySource(*telemetry.parse_lines(text)[:2])
        memory = telemetry.MemorySource(header())
        for r in rows:
            memory.add([r])
        self.assertEqual(file.sha256, memory.sha256)
        for t in (at(2), at(4), at(20)):
            self.assertEqual(file.poll(t), memory.poll(t))

    def test_a_line_cut_off_at_the_end_is_named_and_one_in_the_middle_stops(self):
        good = json.dumps(header()) + "\n" + json.dumps(row(0, 68)) + "\n"
        head, rows, notes = telemetry.parse_lines(good + '{"point": "T", "ev')
        self.assertEqual((len(rows), notes), (1, ["line 3 is incomplete and was left out"]))
        with self.assertRaisesRegex(ValueError, "line 2"):
            telemetry.parse_lines(json.dumps(header()) + '\n{"point": \n' + json.dumps(row(0, 68)) + "\n")

    def test_a_trace_must_say_whether_it_is_synthetic(self):
        for change in ({"origin": None}, {"format": "x"}, {"points": []}, {"points": [{"point": "A", "kind": "observation"}] * 2}, {"points": [{"point": "A", "kind": "guess"}]}, {"tz": "Mars/Base"}):
            with self.subTest(change), self.assertRaises(ValueError):
                telemetry.Header({**header(), **change})


class BindTests(unittest.TestCase):
    POINTS = [{"name": "zone.temp_c", "direction": "output", "unit": "degC", "writable": False, "object": "zone:a"}, {"name": "zone.heating_setpoint_c", "direction": "input", "unit": "degC", "writable": True},
              {"name": "box.outlet_temp_c", "direction": "output", "unit": "degC", "writable": False, "object": "box"}]
    GRAPH = {"zones": [{"id": "zone:a"}], "equipment": [{"id": "box", "serves": ["zone:a"], "parent": "loop"}, {"id": "loop", "serves": ["zone:a"], "parent": None}]}

    def status(self, *points, **more):
        return {b["point"]: b for b in telemetry.bind(telemetry.Header(header(*points)), self.POINTS, self.GRAPH, **more)}

    def test_each_way_to_fail_is_named_and_none_is_repaired(self):
        got = self.status({"point": "ok", "kind": "observation", "twin": "zone.temp_c", "unit": "degF"}, {"point": "none", "kind": "observation", "unit": "degC"}, {"point": "house", "kind": "observation", "twin": "living.temp_c", "unit": "degC"},
                          {"point": "cmd", "kind": "command", "twin": "zone.temp_c", "unit": "degC"}, {"point": "act", "kind": "observation", "twin": "zone.heating_setpoint_c", "unit": "degC"},
                          {"point": "d1", "kind": "observation", "twin": "box.outlet_temp_c", "unit": "degC"}, {"point": "d2", "kind": "observation", "twin": "box.outlet_temp_c", "unit": "degC"})
        self.assertEqual({k: b["status"] for k, b in got.items()}, {"ok": "ok", "none": "unmapped", "house": "missing", "cmd": "wrong direction", "act": "wrong direction", "d1": "ambiguous", "d2": "ambiguous"})
        self.assertIn("zone.temp_c", got["house"]["candidates"])  # offered, not taken
        self.assertEqual(got["ok"]["zones"], ["zone:a"])
        self.assertEqual(got["ok"]["equipment"], ["box", "loop"])

    def test_the_second_sensor_can_be_named_as_such(self):
        got = self.status({"point": "d1", "kind": "observation", "twin": "box.outlet_temp_c", "unit": "degC"}, {"point": "d2", "kind": "observation", "twin": "box.outlet_temp_c", "unit": "degC", "secondary": True})
        self.assertEqual((got["d1"]["status"], got["d2"]["status"]), ("ok", "secondary"))
        self.assertEqual((got["d1"]["equipment"], got["d1"]["zones"]), (["box", "loop"], ["zone:a"]))

    def test_units_and_what_the_engine_really_offers(self):
        got = self.status({"point": "u", "kind": "observation", "twin": "zone.temp_c", "unit": "cfm"}, {"point": "x", "kind": "observation", "twin": "box.outlet_temp_c", "unit": "degC"}, unavailable=["box.outlet_temp_c"])
        self.assertEqual({k: b["status"] for k, b in got.items()}, {"u": "unit", "x": "unavailable"})


class ArrivalTests(unittest.TestCase):
    def test_a_missing_arrival_is_marked_and_counted_for_each_point(self):
        head = header({"point": "T", "kind": "observation", "unit": "degC"}, {"point": "M", "kind": "observation", "unit": "degC", "interval": "mean_begin", "interval_s": 60})
        source = telemetry.MemorySource(head, [{"point": "T", "event": at(0).isoformat(), "value": 1}, row(1, 2), {"point": "M", "event": at(0).isoformat(), "value": 3}])
        self.assertEqual(source.per_point, {"T": [2, 1], "M": [1, 1]})
        self.assertEqual({(r["point"], r["value"]): r.get("receipt_assumed", False) for r in source.poll(at(9))}, {("T", 1): True, ("T", 2): False, ("M", 3): True})

    def test_of_two_values_that_arrived_together_the_later_line_counts(self):
        head = header({"point": "T", "kind": "observation", "unit": "degC"})
        known = telemetry.Known(telemetry.Header(head), {"T": "degC"})
        known.accept(telemetry.MemorySource(head, [row(1, 20), row(1, 21)]).poll(at(9)))
        self.assertEqual(known.newest("T", at(9))["value"], 21)

    def test_an_expiry_that_is_no_length_of_time_is_refused(self):
        for bad in ("600", -1, 1e300, True):
            with self.subTest(bad), self.assertRaisesRegex(ValueError, "expires_s"):
                telemetry.Header(header({"point": "C", "kind": "command", "unit": "degC", "expires_s": bad}))


class BadInputTests(unittest.TestCase):
    """Each of these once became an error of the server, or a failure after all the work was done."""

    def test_a_bad_header_is_refused_with_its_reason(self):
        point = {"point": "T", "kind": "observation"}
        for head, word in ((header({**point, "interval": "mean_begin", "interval_s": 1e300}), "interval_s"), (header({**point, "twin": ["x"]}), "texts"), (header({**point, "unit": {}}), "texts"), (header(tz=5), "time zone"),
                           (header(junk="x" * telemetry.MAX_HEADER), "characters"), (header(occupied={"from": "07:00", "to": "18:00"}), "time zone"), (header(tz="UTC", occupied={"from": "7", "to": "18:00"}), "from"),
                           (header(tz="UTC", occupied={"from": "07:00", "to": "18:00", "days": ["Mo"]}), "days")):
            with self.subTest(word), self.assertRaisesRegex(ValueError, word):
                telemetry.Header(head)

    def test_an_interval_that_ends_after_the_last_year_is_a_refused_row(self):
        head = header({"point": "T", "kind": "observation", "interval": "mean_begin", "interval_s": 60})
        self.assertEqual(len(telemetry.MemorySource(head, [{"point": "T", "event": "9999-12-31T23:59:30+00:00", "value": 1}]).refused), 1)

    def test_the_hours_of_use_take_the_zone_of_the_recording(self):
        self.assertEqual(telemetry.Header(header(tz="America/Chicago", occupied={"from": "07:00", "to": "18:00"})).doc["occupied"]["tz"], "America/Chicago")

    def test_a_bad_row_is_counted_and_the_rest_is_used(self):
        head = header(tz="America/Chicago")
        twice = {"point": "T", "event": "2026-11-01T01:30:00", "value": 68}
        source = telemetry.MemorySource(head, [{**twice, "fold": 2}, {**row(0, 1), "unit": []}, {**row(0, 1), "quality": {}}, {**row(0, 1), "point": "y" * 9999}, {**row(0, 1), "point": []}, row(1, 10 ** 400), row(2, 68)])
        self.assertEqual([x["number"] for x in source.refused], [1, 2, 3, 4, 5])
        self.assertLessEqual(max(len(x["point"]) for x in source.refused), 200)
        k = telemetry.Known(source.header, {"T": "degC"})
        k.accept(source.poll(at(10)))
        self.assertEqual((k.newest("T", at(10))["value"], k.excluded), (20.0, {"no finite number": 1}))


class StateTests(unittest.TestCase):
    def test_the_states_follow_the_setpoints_of_the_model(self):
        record = lambda t, sat: {"commands": {"zone_b.cooling_setpoint_c": {"used": 24.0}, "zone_b.heating_setpoint_c": {"used": 21.0}, "ahu.cooling_supply_setpoint_c": {"used": 13.0}}, "predictions": {"T": {"simulated": t}, "SAT": {"simulated": sat}}}
        rows = [record(24.0, 13.0)] * 40 + [record(22.5, 13.0)] * 40 + [record(21.0, 9.0)] * 40 + [record(26.0, 9.0)] * 40
        states = telemetry.states_of(rows, {"T": "zone_b.temp_c", "SAT": "ahu.supply_temp_c", "DAT": "zone_b_vav_reheat.outlet_temp_c"})
        self.assertEqual([states["T"][i] for i in (39, 40, 69, 70, 119, 159)], ["cooling", "turning", "turning", "free", "heating", "too warm"])
        self.assertEqual([states["SAT"][i] for i in (79, 80, 119)], ["cooling", "turning", "free"])
        self.assertEqual([states["DAT"][i] for i in (79, 119)], ["free / cooling", "heating / free"])


if __name__ == "__main__":
    unittest.main()
