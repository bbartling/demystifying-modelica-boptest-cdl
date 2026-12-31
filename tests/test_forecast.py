"""One-minute forecasts: nothing that arrives after the decision time can change them, and stored ones never change."""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import json
import multiprocessing
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path[:0] = [str(APP), str(APP / "examples" / "forecast")]

import synthetic  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from twin_server import api_forecast, eplus_worker, experiments, forecast, telemetry  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402
from twin_server.store import SqliteRepository  # noqa: E402

ADAPTER = EnergyPlusAdapter()
READY = ADAPTER.health().ok
UTC = dt.timezone.utc
FAR = dt.datetime(2099, 1, 1, tzinfo=UTC)
MODEL = synthetic.MODEL.read_text(encoding="utf-8")
T0 = dt.datetime(2026, 7, 15, 12, 0, tzinfo=UTC)
at = lambda minutes: T0 + dt.timedelta(minutes=minutes)


def never_ready(*_):
    """An engine whose start takes longer than anybody waits."""
    time.sleep(120)


class Box:
    """A zone that follows outdoor air and one setpoint. Stands in for EnergyPlus where only the order of events matters."""
    engine, engine_version = "test double", "1"

    def start(self, run):
        self.given = []
        return SimpleNamespace(data={"missing": []}, t=20.0, sp=None)

    def read_points(self, s):
        return {"zone.temp_c": s.t}

    def advance(self, s, seconds, inputs):
        self.given.append(dict(inputs))
        s.sp = inputs.get("zone.setpoint_c")
        s.t += 0.05 * (inputs["weather.dry_bulb_c"] - s.t) + (0.2 * (s.sp - s.t) if s.sp is not None else 0.0)
        return SimpleNamespace(points={"zone.temp_c": s.t, "weather_used.dry_bulb_c": inputs["weather.dry_bulb_c"]})

    def applied(self, s):
        return {"zone.setpoint_c": s.sp}

    def stop(self, s):
        pass


HEAD = {"format": telemetry.FORMAT, "origin": "synthetic", "points": [{"point": "OA", "kind": "observation", "twin": "weather.dry_bulb_c", "unit": "degC"}, {"point": "OA-F", "kind": "forecast", "twin": "weather.dry_bulb_c", "unit": "degC"},
                                                                     {"point": "T", "kind": "observation", "twin": "zone.temp_c", "unit": "degC"}, {"point": "SP", "kind": "command", "twin": "zone.setpoint_c", "unit": "degC", "expires_s": 1800}]}


def r(point, minute, value, late=0.0, **more):
    return {"point": point, "event": at(minute).isoformat(), "receipt": at(minute + late).isoformat(), "value": value, **more}


def double(rows, intervals=10, lead_in=5, weather="persistence", head=HEAD, inputs=None, profile="generic", stop_at=None, stored=(), **more):
    """Records of a forecast with the test double, and the double itself."""
    source, adapter = telemetry.MemorySource(head, rows), Box()
    cfg = {**forecast.DEFAULTS, "weather": weather, "intervals": intervals, "lead_in_minutes": lead_in, "first_issue_at": at(lead_in).isoformat(), **more}
    table = {"points": [{"name": "zone.temp_c", "direction": "output", "unit": "degC", "value_type": "number", "writable": False, "variable": "x", "key": "y"},
                        {"name": "zone.setpoint_c", "direction": "input", "unit": "degC", "value_type": "number", "writable": True, "low": 10, "high": 30, "senses": "zone.temp_c", "actuator": ["a", "b", "c"]},
                        {"name": "weather.dry_bulb_c", "direction": "input", "unit": "degC", "value_type": "number", "writable": True, "low": -60, "high": 60, "actuator": ["w", "b", "c"]}], "profile": profile}
    if inputs is not None:
        table["points"] = [p for p in table["points"] if p["name"] != "zone.setpoint_c"] + [{"direction": "input", "unit": "degC", "value_type": "number", "writable": True, "low": 10, "high": 30, "actuator": ["a", "b", p["name"]], **p} for p in inputs]
    planned = {"config": cfg, "begin": at(0).isoformat(), "first": at(lead_in).isoformat(), "utc_offset_h": 0, "table": table, "bindings": telemetry.bind(source.header, table["points"]), "targets": ["T"],
               "weather_points": {"observation": {"dry_bulb_c": "OA"}, "forecast": {"dry_bulb_c": "OA-F"}}}
    kept = []
    with mock.patch.object(forecast, "made_weather", lambda epw, v: b"w"), mock.patch.object(forecast.model, "live_idf", lambda text, day: text):
        f = forecast.Forecaster(adapter, "text", b"epw", source, {}, planned)
        stop = threading.Event()

        def keep(k, rec, chain, ms):
            kept.append({**rec, "chain": chain})
            if k == stop_at:
                stop.set()
        try:
            f.result = f.run(keep, stop, stored)
        except forecast.Interrupted:
            f.result = None
    return kept, adapter, f


STEADY = [r("OA", i, 30.0) for i in range(-1, 20)] + [r("T", i, 21.0 + 0.01 * i, late=0.1) for i in range(0, 20)]


class CausalTests(unittest.TestCase):
    def test_a_value_that_arrives_later_leaves_every_earlier_record_as_it_was(self):
        base, _, _ = double(STEADY)
        for extra, matters in ((r("OA", 9, 5.0, revision=1), True), (r("T", 8, 99.0, late=0.5), True), (r("SP", 8, 15.0, late=0.5), True),
                               (r("OA", 3, 5.0, late=5.5, revision=1), False), (r("OA", 8, 5.0, late=0.5), False), (r("T", 7.5, 99.0, late=1), False)):  # newer readings are there already
            with self.subTest(extra["point"], event=extra["event"]):
                changed, _, _ = double(STEADY + [extra])
                self.assertEqual(changed[:9], base[:9])  # decisions up to minute 8
                self.assertEqual(changed[9:] != base[9:], matters)

    # --- a reading that was used and then corrected or withdrawn ---
    OA = [r("OA", i, 20.0) for i in range(60)]  # the zone of the double stays at 20

    def shifts(self, readings, minutes=6, **more):
        kept, _, f = double(self.OA + readings, lead_in=1, intervals=minutes, **more)
        return [p["predictions"]["T"] for p in kept], kept, f

    def test_a_corrected_or_withdrawn_reading_stops_driving_the_next_forecast(self):
        for quality, minutes in ((q, m) for q in ("good", "bad") for m in (5, 0)):
            with self.subTest(quality, correction_minutes=minutes):
                got, *_ = self.shifts([r("T", 0, 30.0), r("T", 0, 20.0, late=2, revision=1, quality=quality)], correction_minutes=minutes)
                self.assertEqual([(p["value"], p["correction"]) for p in got[:2]], [(30.0, 10.0)] * 2)  # issued before the correction arrived
                self.assertEqual({(p["value"], p["correction"], p["last"]) for p in got[2:]}, {(20.0, 0.0, 20.0) if quality == "good" else (20.0, None, None)})
                self.assertEqual([("quality bad" in p.get("no_correction", "")) for p in got], [quality == "bad" and k >= 2 for k in range(len(got))])

    def test_a_correction_of_an_older_reading_gives_what_the_right_value_would_have_given(self):
        right = [r("T", i, 21.0) for i in range(10)]
        wrong = [r("T", i, 29.0 if i == 3 else 21.0) for i in range(10)]
        for quality, value in (("good", 21.0), ("bad", 29.0)):
            fixed, *_ = self.shifts(wrong + [r("T", 3, value, late=4, revision=1, quality=quality)], 9)
            plain, *_ = self.shifts(right if quality == "good" else [x for n, x in enumerate(right) if n != 3], 9)
            spoilt, *_ = self.shifts(wrong, 9)
            self.assertEqual(fixed[:7], spoilt[:7])
            self.assertEqual([p["correction"] for p in fixed[7:]], [p["correction"] for p in plain[7:]])
            self.assertNotEqual(spoilt[7]["correction"], plain[7]["correction"])

    def test_a_withdrawn_reading_that_is_given_back_counts_again(self):
        rows = [r("T", 0, 21.0), r("T", 1, 29.0), r("T", 1, 29.0, late=1, revision=1, quality="bad"), r("T", 1, 25.0, late=3, revision=2)]
        got, *_ = self.shifts(rows, correction_minutes=0)
        self.assertEqual([p["correction"] for p in got], [1.0, 9.0, 1.0, 1.0, 5.0, 5.0, 5.0])

    def test_two_versions_that_arrive_together_count_as_their_order_says(self):
        got, *_ = self.shifts([r("T", 0, 30.0), r("T", 0, 25.0, late=2), r("T", 0, 22.0, late=2)], correction_minutes=0)
        self.assertEqual([p["correction"] for p in got], [10.0, 10.0, 2.0, 2.0, 2.0, 2.0, 2.0])

    def test_corrections_come_out_the_same_after_an_interruption_and_do_not_change_what_was_issued(self):
        rng = random.Random(5)
        rows = [r("T", i, 21 + rng.random()) for i in range(30)]
        rows += [r("T", i, 21 + rng.random(), late=rng.choice((1, 3, 8)), revision=1, quality=rng.choice(("good", "bad"))) for i in range(0, 30, 3)]
        whole = double(self.OA + rows, lead_in=1, intervals=30)[0]
        cut = double(self.OA + rows, lead_in=1, intervals=30, stop_at=14)[0]
        rest = double(self.OA + rows, lead_in=1, intervals=30, stored=cut)[0]
        self.assertEqual(cut + rest, whole)
        for t in range(2, 30, 5):  # nothing that arrives after minute t changes a decision up to t
            known = [x for x in rows if x["receipt"] <= at(t).isoformat()]
            self.assertEqual(double(self.OA + known, lead_in=1, intervals=30)[0][:t + 1], whole[:t + 1])

    @staticmethod
    def bands(rows, minutes=40):
        records = [{"k": i, "issue_at": at(i).isoformat(), "target": at(i + 1).isoformat(), "status": "issued", "predictions": {"T": {"value": 20.0}}} for i in range(minutes)]
        known = telemetry.Known(telemetry.MemorySource(HEAD, rows).header, {"T": "degC"})
        known.accept(telemetry.MemorySource(HEAD, rows).poll(at(100000)))
        return [x["band"] for x in api_forecast.series(records, known, "T")]

    def test_a_later_version_of_a_reading_changes_no_earlier_band(self):
        plain = [r("T", i, 21.0) for i in range(1, 41)]
        base = self.bands(plain)
        self.assertEqual((base[29], base[30], base[31]), (None, 2.0, 2.0))
        self.assertEqual(self.bands(plain + [r("T", 1, 22.0, late=99, revision=1)]), base)
        self.assertEqual(self.bands(plain + [r("T", 1, 22.0, late=99, revision=1, quality="bad")]), base)
        fixed = self.bands(plain + [r("T", 1, 26.0, late=34, revision=1)])  # known from minute 35 on
        self.assertEqual(fixed[:35], base[:35])
        self.assertEqual(fixed[35], round(2 * ((34 + 36) / 35) ** 0.5, 4))
        gone = self.bands(plain + [r("T", 1, 21.0, late=29, revision=1, quality="bad")])  # at minute 30, when 30 errors would be there
        self.assertEqual((gone[29], gone[30], gone[31]), (None, None, 2.0))

    def test_the_window_of_the_band_is_the_last_240_errors(self):
        rng = random.Random(3)
        value = {i: 20 + rng.random() * 9 for i in range(1, 601) if i % 13}
        got = self.bands([r("T", i, v) for i, v in value.items()], 600)
        for k in range(600):
            last = [value[i] - 20 for i in range(1, k + 1) if i in value][-api_forecast.BAND_WINDOW:]
            self.assertEqual(got[k], round(2 * (sum(e * e for e in last) / len(last)) ** 0.5, 4) if len(last) >= api_forecast.BAND_LEAST else None, k)

    def test_a_reading_with_a_clock_ahead_does_not_judge_its_own_minute(self):
        plain = [r("T", i, 21.0) for i in range(1, 36)]
        early = {"point": "T", "event": (at(35) + dt.timedelta(seconds=1)).isoformat(), "receipt": (at(35) - dt.timedelta(seconds=0.5)).isoformat(), "value": 29.0}
        got, base = self.bands(plain + [early]), self.bands(plain)
        self.assertEqual(got[:36], base[:36])  # minute 35 is the one it belongs to
        self.assertGreater(got[36], base[36])

    def test_bands_of_random_corrections_never_look_ahead(self):
        rng = random.Random(8)
        rows = [r("T", i, 21 + rng.random(), late=rng.choice((0, 0, 2))) for i in range(1, 70)]
        rows += [r("T", rng.randrange(1, 70), 21 + rng.random(), late=rng.randrange(0, 40), revision=n, quality=rng.choice(("good", "bad"))) for n in range(1, 40)]
        whole = self.bands(rows, 70)
        for t in range(28, 70, 6):
            self.assertEqual(self.bands([x for x in rows if x["receipt"] <= at(t).isoformat()], 70)[:t + 1], whole[:t + 1])

    def test_the_prediction_is_stored_before_the_measurement_is_taken_from_the_source(self):
        order, source_poll = [], telemetry.MemorySource.poll
        with mock.patch.object(telemetry.MemorySource, "poll", lambda self, t: order.append(("poll", t)) or source_poll(self, t)):
            source, adapter = None, None
            with mock.patch.object(forecast.Forecaster, "record", autospec=True, side_effect=forecast.Forecaster.record) as rec:
                rec.side_effect = lambda *a, _r=forecast.Forecaster.__dict__["record"]: {"k": a[1], "status": "issued", "target": forecast.iso(a[2] + forecast.STEP)} if not order.append(("record", a[2])) else None
                double(STEADY, intervals=3, lead_in=1)
        steps = order[1:]
        self.assertEqual([k for k, _ in steps], ["poll", "record"] * 4)
        self.assertTrue(all(p[1] == q[1] for p, q in zip(steps[::2], steps[1::2])))  # never polled beyond the decision time

    def test_which_weather_is_used_and_what_it_may_be_called(self):
        rows = STEADY + [r("OA", 9, 33.0, revision=1), {"point": "OA-F", "event": at(9).isoformat(), "receipt": at(-60).isoformat(), "value": 31.5}]
        used = {m: double(rows, weather=m)[0][8]["weather"]["dry_bulb_c"] for m in ("persistence", "forecast", "retrospective")}
        self.assertEqual({m: w["value"] for m, w in used.items()}, {"persistence": 30.0, "forecast": 31.5, "retrospective": 33.0})
        self.assertEqual({m: forecast.MODES[m]["claim"] for m in forecast.MODES}, {"persistence": "causal", "forecast": "causal", "retrospective": "retrospective", "weather_file": "conditional"})

    def test_a_silent_weather_station_withholds_the_forecast(self):
        kept, _, _ = double([x for x in STEADY if x["point"] != "OA" or x["event"] <= at(3).isoformat()], intervals=10, lead_in=2, weather_max_age_s=300)
        self.assertEqual([k["status"] for k in kept], ["lead-in"] * 2 + ["issued"] * 7 + ["withheld"] * 3)
        self.assertIn("older than 300 s", kept[-1]["why"][0])

    def test_the_target_is_never_an_input_of_the_simulation(self):
        a, box, _ = double(STEADY)
        b, other, _ = double([{**x, "value": x["value"] + 3} if x["point"] == "T" else x for x in STEADY])
        self.assertEqual(box.given, other.given)
        self.assertEqual([x["predictions"]["T"]["simulated"] for x in a], [x["predictions"]["T"]["simulated"] for x in b])
        self.assertAlmostEqual(b[-1]["predictions"]["T"]["value"] - a[-1]["predictions"]["T"]["value"], 3, places=3)


class CommandTests(unittest.TestCase):
    def test_requested_used_and_held_are_three_things(self):
        kept, box, _ = double(STEADY + [r("SP", 0, 18.0), r("SP", 6, 99.0), r("SP", 8, 19.0), r("SP", 10, None)])
        seen = {k["k"]: k["commands"]["zone.setpoint_c"] for k in kept}
        self.assertEqual([(seen[k]["requested"], seen[k]["used"], seen[k]["rule"].split(":")[0]) for k in (0, 6, 8, 10)], [(18.0, 18.0, "used"), (99.0, 18.0, "refused"), (19.0, 19.0, "used"), (None, None, "released by the controller")])
        self.assertEqual([k["applied"]["zone.setpoint_c"] for k in kept][5:11], [18.0, 18.0, 18.0, 19.0, 19.0, None])

    def test_a_controller_that_fell_silent_does_not_hold_the_model(self):
        kept, _, _ = double([r("OA", i, 30.0) for i in range(-1, 60)] + [r("SP", 0, 18.0)], intervals=40)
        rules = [k["commands"]["zone.setpoint_c"] for k in kept]
        self.assertEqual((rules[30]["used"], rules[31]["used"]), (18.0, None))
        self.assertIn("older than 1800 s", rules[31]["rule"])

    def test_no_command_yet_is_not_zero(self):
        self.assertEqual(double(STEADY)[0][0]["commands"]["zone.setpoint_c"], {"requested": None, "used": None, "rule": "no command yet"})


def sp(second, value, late=0, point="SP", **more):
    """A command whose event is this many seconds after the start."""
    return r(point, second / 60, value, late=late, **more)


OUTDOOR = [r("OA", i, 30.0) for i in range(-1, 120)]
PAIR = {**HEAD, "points": HEAD["points"][:3] + [{"point": p, "kind": "command", "twin": t, "unit": "degC", "expires_s": x} for p, t, x in (("AH", "a.heat", 1800), ("AC", "a.cool", 600), ("BH", "b.heat", 1800))]}
TERMINALS = [{"name": "a.heat", "below": "a.cool", "senses": "a.h"}, {"name": "a.cool", "senses": "a.c"}, {"name": "b.heat", "senses": "b.h"}]


def command(kept, k, twin="zone.setpoint_c"):
    return next(x for x in kept if x["k"] == k)["commands"][twin]


class ExpiryTests(unittest.TestCase):
    def run_sp(self, *rows, **more):
        return double(OUTDOOR + list(rows), **{"intervals": 33, "lead_in": 1, **more})

    def test_a_refused_command_does_not_keep_the_old_one_alive(self):
        kept, box, _ = self.run_sp(sp(0, 22.0), sp(29 * 60, 80.0))
        self.assertEqual([command(kept, k)["used"] for k in (29, 30, 31, 32)], [22.0, 22.0, None, None])
        self.assertIsNone(kept[31]["applied"]["zone.setpoint_c"])
        self.assertEqual(command(kept, 31)["requested"], 80.0)

    def test_the_accepted_command_expires_by_its_own_event_time(self):
        for event, age, used in ((61, 1799, 22.0), (60, 1800, 22.0), (59, 1801, None)):
            with self.subTest(age=age):
                kept, _, _ = self.run_sp(sp(event, 22.0), sp(29 * 60, 80.0))
                self.assertEqual(command(kept, 31)["used"], used)
                if used:
                    self.assertEqual(command(kept, 31)["accepted"]["age_s"], age)

    def test_requested_accepted_used_and_applied_are_kept_apart(self):
        kept, _, _ = self.run_sp(sp(0, 22.0, late=1), sp(29 * 60, 80.0))
        got = command(kept, 30)
        self.assertEqual((got["requested"], got["used"], kept[30]["applied"]["zone.setpoint_c"]), (80.0, 22.0, 22.0))
        self.assertEqual(got["accepted"], {"value": 22.0, "point": "SP", "event": at(0).isoformat(), "receipt": at(1).isoformat(), "revision": 0, "expires_at": at(30).isoformat(), "age_s": 1800.0})

    def test_a_correction_replaces_the_accepted_command_and_keeps_its_event(self):
        kept, _, _ = self.run_sp(sp(0, 22.0), sp(0, 23.0, late=10, revision=1))
        self.assertEqual([command(kept, k)["used"] for k in (9, 10, 30, 31)], [22.0, 23.0, 23.0, None])
        self.assertEqual(command(kept, 10)["accepted"]["revision"], 1)
        kept, _, _ = self.run_sp(sp(0, 22.0), sp(0, 80.0, late=10, revision=1))
        self.assertEqual([command(kept, k)["used"] for k in (10, 30, 31)], [22.0, 22.0, None])

    def test_an_accepted_reading_marked_bad_later_is_not_used_any_more(self):
        kept, _, _ = self.run_sp(sp(0, 22.0), sp(0, 22.0, late=10, revision=1, quality="bad"))
        self.assertEqual([command(kept, k)["used"] for k in (9, 10)], [22.0, None])

    def test_a_release_gives_the_point_back_also_after_a_refusal(self):
        kept, _, _ = self.run_sp(sp(0, 22.0), sp(5 * 60, 80.0), sp(8 * 60, None), sp(10 * 60, 80.0))
        self.assertEqual([command(kept, k)["used"] for k in (7, 8, 10)], [22.0, None, None])
        self.assertEqual(command(kept, 8)["rule"], "released by the controller")
        self.assertNotIn("accepted", command(kept, 10))

    def test_a_refusal_every_minute_does_not_hold_the_model(self):
        kept, _, _ = self.run_sp(sp(0, 22.0), *[sp(i * 60, 80.0) for i in range(1, 100)], intervals=99)
        self.assertEqual([command(kept, k)["used"] for k in range(100)], [22.0] * 31 + [None] * 69)

    def test_a_refused_command_hides_nothing_that_was_said_before_it(self):
        first, bad = sp(180, 22.0), sp(360, 99.0)
        for name, more, want in (("correction", [sp(180, 18.0, late=4, revision=1)], 18.0), ("correction to a release", [sp(180, None, late=4, revision=1)], None),
                                 ("release in the same minute", [sp(330, None)], None), ("command in the same minute", [sp(330, 18.0)], 18.0),
                                 ("late release", [sp(300, None, late=3)], None), ("late command", [sp(300, 18.0, late=3)], 18.0), ("late refused command", [sp(300, 5.0, late=3)], 22.0),
                                 ("late command from before the one in force", [sp(120, 18.0, late=6)], 22.0)):
            with self.subTest(name):
                kept, _, _ = self.run_sp(first, bad, *more, intervals=14)
                self.assertEqual([command(kept, k)["used"] for k in (4, 8, 12)], [22.0, want, want])
                self.assertIn("refused", command(kept, 12)["rule"])

    def test_of_a_pair_the_newest_is_refused_first(self):
        rows = [sp(0, 20.0, point="AH"), sp(0, 26.0, point="AC"), sp(300, 23.0, point="AH"), sp(310, 22.0, point="AC")]
        kept, _, _ = double(OUTDOOR + rows, intervals=8, lead_in=1, head=PAIR, inputs=TERMINALS)
        self.assertEqual([command(kept, 6, t)["used"] for t in ("a.heat", "a.cool")], [23.0, 26.0])
        self.assertEqual(command(kept, 6, "a.heat")["rule"], "used")
        self.assertIn("refused", command(kept, 6, "a.cool")["rule"])
        # Both in one minute, and right only together.
        rows = [sp(0, 20.0, point="AH"), sp(0, 22.0, point="AC"), sp(300, 24.0, point="AH"), sp(310, 27.0, point="AC")]
        kept, _, _ = double(OUTDOOR + rows, intervals=8, lead_in=1, head=PAIR, inputs=TERMINALS)
        self.assertEqual([command(kept, 6, t)["used"] for t in ("a.heat", "a.cool")], [24.0, 27.0])

    def test_one_terminal_refused_does_not_disturb_the_other(self):
        rows = [sp(0, 20.0, point="AH"), sp(0, 26.0, point="AC"), sp(0, 19.0, point="BH"), sp(300, 27.0, point="AH"), sp(300, 21.0, point="BH")]
        kept, _, _ = double(OUTDOOR + rows, intervals=8, lead_in=1, head=PAIR, inputs=TERMINALS)
        self.assertEqual([command(kept, 5, t)["used"] for t in ("a.heat", "a.cool", "b.heat")], [20.0, 26.0, 21.0])
        self.assertIn("refused", command(kept, 5, "a.heat")["rule"])

    def test_a_refused_pair_does_not_keep_the_one_that_expires(self):
        rows = [sp(0, 20.0, point="AH"), sp(0, 26.0, point="AC"), sp(300, 27.0, point="AH")]
        kept, _, _ = double(OUTDOOR + rows, intervals=33, lead_in=1, head=PAIR, inputs=TERMINALS)
        self.assertEqual((command(kept, 10, "a.heat")["used"], command(kept, 10, "a.cool")["used"]), (20.0, 26.0))
        # The cooling command is 600 s old at minute 10. After it, the newer heating command is judged without it.
        got = command(kept, 11, "a.heat")
        self.assertEqual((command(kept, 11, "a.cool")["used"], got["used"], got["accepted"]["event"]), (None, 27.0, at(5).isoformat()))

    def test_both_equipment_calls_are_not_accepted_together(self):
        head = {**HEAD, "points": HEAD["points"][:3] + [{"point": p, "kind": "command", "twin": t, "unit": "1"} for p, t in (("H", "heat_call"), ("C", "cool_call"))]}
        calls = [{"name": n, "unit": "1", "value_type": "integer", "low": 0, "high": 1} for n in ("heat_call", "cool_call")]
        kept, _, _ = double(OUTDOOR + [sp(0, 1, point="H"), sp(300, 1, point="C")], intervals=6, lead_in=1, head=head, inputs=calls, profile=forecast.profiles.HOUSE)
        self.assertEqual((command(kept, 5, "heat_call")["used"], command(kept, 5, "cool_call")["used"]), (1, None))

    def test_a_resumed_forecast_keeps_the_origin_of_what_it_had_accepted(self):
        rows = OUTDOOR + [sp(0, 22.0), sp(29 * 60, 80.0)]
        whole, _, f = double(rows, intervals=33, lead_in=1)
        for k in range(27, 34):
            with self.subTest(stopped_after=k):
                half, _, _ = double(rows, intervals=33, lead_in=1, stop_at=k)
                rest, _, g = double(rows, intervals=33, lead_in=1, stored=json.loads(json.dumps(half)))
                self.assertEqual(half + rest, whole)
                self.assertEqual(g.result["chain"], f.result["chain"])

    def test_steps_of_an_earlier_version_are_not_guessed_at(self):
        half, _, _ = double(OUTDOOR + [sp(0, 22.0)], intervals=10, lead_in=1, stop_at=5)
        old = [{k: v for k, v in x.items() if k != "format"} for x in half]
        with self.assertRaisesRegex(RuntimeError, "earlier version"):
            double(OUTDOOR + [sp(0, 22.0)], intervals=10, lead_in=1, stored=old)


class SummaryTests(unittest.TestCase):
    ROWS = [x for x in STEADY if x["point"] != "OA" or x["event"] <= at(3).isoformat()]
    KW = {"intervals": 10, "lead_in": 2, "weather_max_age_s": 300}

    def test_withheld_minutes_are_not_counted_as_issued(self):
        kept, _, f = double(self.ROWS, **self.KW)
        got = {k: f.result[k] for k in ("steps", "lead_in", "issued", "withheld", "coverage")}
        self.assertEqual(got, {"steps": 12, "lead_in": 2, "issued": 7, "withheld": 3, "coverage": 0.7})

    def test_the_counts_cover_the_steps_stored_before_an_interruption(self):
        _, _, f = double(self.ROWS, **self.KW)
        for k in (1, 8, 10):
            with self.subTest(stopped_after=k):
                half, _, _ = double(self.ROWS, stop_at=k, **self.KW)
                _, _, g = double(self.ROWS, stored=half, **self.KW)
                self.assertEqual([g.result[x] for x in ("lead_in", "issued", "withheld", "coverage")], [f.result[x] for x in ("lead_in", "issued", "withheld", "coverage")])


class BandTests(unittest.TestCase):
    def test_a_withheld_minute_raises_no_alarm_and_does_not_move_the_band(self):
        from twin_server import api_forecast
        rows = [r("OA", i, 30.0) for i in range(-1, 80)] + [r("T", i, 21.0 + 0.1 * (i % 2)) for i in range(0, 60)] + [r("T", i, 40.0) for i in range(60, 80)]
        kept, _, f = double(rows, intervals=70, lead_in=5)
        known = telemetry.Known(f.source.header, f.known.units)
        known.accept(telemetry.MemorySource(HEAD, rows).poll(at(9999)))
        jump = lambda recs: [x["outside"] for x in api_forecast.series(recs, known, "T")][60:]
        self.assertIn(True, jump(kept))
        self.assertEqual(set(jump([{**k, "status": "withheld"} if k["k"] >= 60 else k for k in kept])), {None})


class ArrivalTests(unittest.TestCase):
    def test_recorded_arrivals_are_named_as_such(self):
        _, _, f = double(STEADY)
        self.assertEqual((f.result["availability"], f.result["assumed_receipts"]), ("recorded", {}))
        self.assertNotIn("claim_condition", f.result)

    def test_a_reading_filled_in_without_its_arrival_is_reported_as_assumed(self):
        # The reading of minute 3 came hours later, and the file does not say so.
        rows = [{k: v for k, v in x.items() if k != "receipt"} if (x["point"], x["event"]) == ("OA", at(3).isoformat()) else x for x in STEADY]
        kept, _, f = double(rows)
        self.assertIs(kept[3]["weather"]["dry_bulb_c"]["receipt_assumed"], True)
        self.assertNotIn("receipt_assumed", kept[2]["weather"]["dry_bulb_c"])
        self.assertEqual(f.result["assumed_receipts"], {"OA": 1})
        self.assertRegex(f.result["availability"], r"^assumed for 1 of \d+ readings$")
        self.assertIn("had arrived by its event time", f.result["claim_condition"])

    def test_commands_and_sensors_without_arrival_count_too_also_after_a_resume(self):
        rows = [{k: v for k, v in x.items() if k != "receipt"} if x["point"] in ("T", "SP") else x for x in STEADY + [sp(0, 22.0)]]
        kept, _, f = double(rows)
        self.assertIs(command(kept, 0)["accepted"]["receipt_assumed"], True)
        self.assertIs(kept[2]["predictions"]["T"]["last_receipt_assumed"], True)
        self.assertEqual(sorted(f.result["assumed_receipts"]), ["SP", "T"])
        half, _, _ = double(rows, stop_at=7)
        _, _, g = double(rows, stored=half)
        self.assertEqual((g.result["availability"], g.result["assumed_receipts"]), (f.result["availability"], f.result["assumed_receipts"]))


class ScoreTests(unittest.TestCase):
    def test_all_three_are_judged_on_the_same_minutes(self):
        rows = [x for x in STEADY if not (x["point"] == "T" and x["event"] in (at(8).isoformat(), at(9).isoformat()))]
        kept, _, f = double(rows, intervals=10)
        known = telemetry.Known(f.source.header, f.known.units)
        known.accept(telemetry.MemorySource(HEAD, rows).poll(FAR))
        s = forecast.score(kept, known, ["T"], {"T": "degC"})["T"]
        self.assertEqual((s["intervals"], s["scored"], s["not_scored"]), (10, 8, {"no measurement": 2}))
        self.assertEqual({v["n"] for v in s["periods"]["all"].values()}, {8})
        self.assertEqual(s["coverage"], 0.8)

    def test_periods_follow_the_clock_of_the_building(self):
        rule = {"from": "07:00", "to": "18:00", "days": [0, 1, 2, 3, 4], "tz": "America/Chicago"}
        part = lambda text: forecast.period_of(dt.datetime.fromisoformat(text), rule)
        self.assertEqual([part(x) for x in ("2026-07-15T06:59-05:00", "2026-07-15T07:10-05:00", "2026-07-15T12:00-05:00", "2026-07-15T18:15-05:00", "2026-07-18T12:00-05:00", "2026-12-15T13:10+00:00")], ["unoccupied", "transition", "occupied", "transition", "unoccupied", "transition"])


class StorageTests(unittest.TestCase):
    def test_a_stored_step_can_not_become_another_one(self):
        repo = SqliteRepository(":memory:")
        store = forecast.Store(repo)
        store.keep("a", 0, {"target": "x"}, "c1", 1.0)
        store.keep("a", 0, {"target": "x"}, "c1", 1.0)
        with self.assertRaisesRegex(RuntimeError, "another content"):
            store.keep("a", 0, {"target": "y"}, "c2", 1.0)
        self.assertEqual(store.steps("a"), [{"target": "x", "chain": "c1"}])
        repo.close()

    def test_full_storage_refuses_and_deletes_nothing(self):
        repo = SqliteRepository(":memory:")
        store = forecast.Store(repo)
        store.add_trace("x" * 1000, {})
        with mock.patch.object(forecast, "MAX_STORED_MB", 0), self.assertRaises(forecast.Overfull):
            store.room()
        self.assertEqual(len(store.traces()), 1)
        repo.close()

    def test_a_long_header_counts_as_storage(self):
        repo = SqliteRepository(":memory:")
        self.addCleanup(repo.close)
        store = forecast.Store(repo)
        store.add_trace("x", {"header": "y" * 1_500_000})
        with mock.patch.object(forecast, "MAX_STORED_MB", 1), self.assertRaises(forecast.Overfull):
            store.room()

    def test_the_made_weather_holds_nothing_of_the_file(self):
        lines = ADAPTER.weather() if READY else ("\n".join(["LOCATION,A,B,C,TMY,1,41.9,-87.9,-6.0,201.0", *["H"] * 7, *["2025,1,1,1,60,x,77.7"] * 8760])).encode()
        made = forecast.made_weather(lines, {"dry_bulb_c": 25.0, "relative_humidity_pct": 50.0, "wind_direction_deg": 0.0, "wind_speed_m_s": 3.0}).decode("latin-1").splitlines()
        self.assertEqual(len(made), 8768)
        self.assertEqual(len({x.split(",", 6)[6] for x in made[8:]}), 1)
        self.assertEqual(made[8].split(",")[6], "25.0")


# --- with EnergyPlus -------------------------------------------------------------------------------
LEAD, COUNT = 45, 60


def real(rows, head, k_stop=None, stored=(), day="07-15", **more):
    source, kept = telemetry.MemorySource(head, rows), []
    first = synthetic.window(day, LEAD)[1]
    f = forecast.Forecaster(ADAPTER, MODEL, ADAPTER.weather(), source, {"first_issue_at": first.isoformat(), "lead_in_minutes": LEAD, "intervals": COUNT, **more})
    stop = threading.Event()

    def keep(k, record, chain, ms):
        kept.append({**record, "chain": chain})
        if k == k_stop:
            stop.set()
    try:
        return kept, f, f.run(keep, stop, stored)
    except forecast.Interrupted:
        return kept, f, None


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed")
class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The setpoints change once inside the window, at minute 30 of the predictions.
        cls.begin, cls.first = synthetic.window("07-15", LEAD)
        def commands(t):
            return {**synthetic.schedule(t), "zone_a.heating_setpoint_c": 23.0 if t >= cls.first + dt.timedelta(minutes=30) else 16.0}
        cls.head, cls.rows, cls.states = synthetic.make(ADAPTER, 3, "07-15", LEAD, COUNT, commands=commands)
        cls.kept, cls.f, cls.result = real(cls.rows, cls.head)

    def test_every_minute_has_one_prediction_with_its_evidence(self):
        self.assertEqual([k["k"] for k in self.kept], list(range(self.f.lead_in + COUNT)))
        self.assertEqual(sum(k["status"] == "issued" for k in self.kept), COUNT)
        for k in self.kept:
            for w in k["weather"].values():
                if "receipt" in w:
                    self.assertLessEqual(w["receipt"], k["cutoff"])
            for c in k["commands"].values():
                if "receipt" in c:
                    self.assertLessEqual(c["receipt"], k["cutoff"])
            for p in k["predictions"].values():
                self.assertLess(p["last_event"] or "", k["target"])

    def test_energyplus_used_the_weather_it_was_given(self):
        for k in self.kept[1:]:
            for name in ("dry_bulb_c", "relative_humidity_pct", "wind_speed_m_s"):
                self.assertAlmostEqual(k["weather_used"][name], k["weather"][name]["value"], places=2)

    def test_changed_futures_leave_earlier_forecasts_identical(self):
        cut = self.first + dt.timedelta(minutes=20)
        n = self.f.lead_in + 21  # decisions up to and including the cut
        for kind in ("weather", "measurement", "command"):
            def change(row):
                p = next(p for p in self.head["points"] if p["point"] == row["point"])
                mine = {"weather": p["twin"].startswith("weather."), "command": p["kind"] == "command"}.get(kind, p["kind"] == "observation" and not p["twin"].startswith("weather."))
                return {**row, "value": row["value"] * 0.9} if mine and row["value"] is not None and dt.datetime.fromisoformat(row["receipt"]) > cut else row
            changed, _, _ = real([change(row) for row in self.rows], self.head)
            with self.subTest(kind):
                self.assertEqual(changed[:n], self.kept[:n])
                self.assertNotEqual(changed[-1]["chain"], self.kept[-1]["chain"])

    def test_a_command_changes_the_response_after_it_and_only_then(self):
        point = "ZA-HSP"
        without = [x for x in self.rows if not (x["point"] == point and x["event"] > self.first.astimezone(UTC).isoformat())]
        other, _, _ = real(without, self.head)
        temp = lambda ks: [k["predictions"]["ZA-T"]["simulated"] for k in ks]
        turn = self.f.lead_in + 30
        self.assertEqual(temp(other)[:turn], temp(self.kept)[:turn])
        self.assertGreater(temp(self.kept)[-1] - temp(other)[-1], 1.0)

    def test_an_interrupted_forecast_goes_on_as_if_nothing_had_happened(self):
        half, _, none = real(self.rows, self.head, k_stop=70)
        self.assertIsNone(none)
        self.assertEqual(half, self.kept[:71])
        rest, _, result = real(self.rows, self.head, stored=half)
        self.assertEqual(half + rest, self.kept)
        self.assertEqual((result["repeated_after_interruption"], result["largest_repeat_difference"], result["chain"]), (71, 0.0, self.result["chain"]))

    def test_a_changed_stored_step_stops_the_repetition(self):
        half, _, _ = real(self.rows, self.head, k_stop=20)
        bad = json.loads(json.dumps(half))
        bad[10]["predictions"]["ZA-T"]["value"] += 0.01
        with self.assertRaisesRegex(RuntimeError, "does not fit"):
            real(self.rows, self.head, stored=bad)
        bad = json.loads(json.dumps(half))
        bad[10]["predictions"]["ZA-T"]["simulated"] += 0.1
        with self.assertRaisesRegex(RuntimeError, "can not be repeated"):
            real(self.rows, self.head, stored=bad)

    def test_the_plan_says_which_readings_have_no_arrival_time(self):
        plan = lambda rows: forecast.plan(ADAPTER, MODEL, ADAPTER.weather(), telemetry.MemorySource(self.head, rows), {"first_issue_at": self.first.isoformat(), "lead_in_minutes": LEAD, "intervals": COUNT})
        self.assertEqual((plan(self.rows)["availability"], plan(self.rows)["assumed_receipts"]), ("recorded", {}))
        point = "ZA-T"
        got = plan([{k: v for k, v in x.items() if k != "receipt"} if x["point"] == point else x for x in self.rows])
        self.assertEqual(got["assumed_receipts"], {point: sum(x["point"] == point for x in self.rows)})
        self.assertRegex(got["availability"], r"^assumed for \d+ of \d+ readings$")

    def test_what_is_not_supported_is_refused_before_it_starts(self):
        source = telemetry.MemorySource(self.head, self.rows)
        go = lambda **c: forecast.plan(ADAPTER, MODEL, ADAPTER.weather(), source, {"lead_in_minutes": 60, "intervals": 60, **c})
        for text, cfg in (("one year", {"first_issue_at": "2026-12-31T23:30:00-06:00"}), ("29 February", {"first_issue_at": "2028-02-29T12:00:00-06:00"}), ("whole minute", {"first_issue_at": "2026-07-15T12:00:30-06:00"}),
                          ("not usable as a target", {"first_issue_at": "2026-07-15T12:00:00-06:00", "targets": ["ZA-CSP"]})):
            with self.subTest(text), self.assertRaisesRegex(ValueError, text):
                go(**cfg)

    def test_the_clocks_change_between_two_minutes_and_no_minute_is_lost(self):
        begin = dt.datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
        head = {**self.head, "tz": "America/Chicago"}
        local = lambda t: t.astimezone(telemetry.clock.zone("America/Chicago"))
        rows = [{"point": p, "event": (h := local(begin + dt.timedelta(minutes=i))).replace(tzinfo=None).isoformat(), "fold": h.fold, "value": v} for i in range(121) for p, v in (("OA-T", 50 + i / 10), ("ZA-T", 70))]
        source, kept = telemetry.MemorySource(head, rows), []
        self.assertEqual(source.refused, [])
        f = forecast.Forecaster(ADAPTER, MODEL, ADAPTER.weather(), source, {"first_issue_at": begin.isoformat(), "lead_in_minutes": 0, "intervals": 120, "targets": ["ZA-T"]})
        f.run(lambda k, rec, c, ms: kept.append(rec))
        self.assertEqual({k["weather"]["dry_bulb_c"]["age_s"] for k in kept}, {0.0})
        self.assertEqual(kept[-1]["target"], (begin + dt.timedelta(minutes=120)).isoformat())


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed")
class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.path = Path(cls.folder.name) / "runs.sqlite"
        cls.head, cls.rows, _ = synthetic.make(ADAPTER, 5, "07-15", LEAD, COUNT)
        cls.text = "\n".join(json.dumps(x) for x in (cls.head, *cls.rows)) + "\n"
        cls.body = {"first_issue_at": synthetic.window("07-15", LEAD)[1].isoformat(), "lead_in_minutes": LEAD, "intervals": COUNT}

    def client(self):
        app = create_app(EnergyPlusAdapter(), SqliteRepository(str(self.path)))
        return TestClient(app)

    def ready(self, c):
        """The two-zone model as a candidate, and the trace. The active model stays the house."""
        doc = c.post("/api/model/imports", json={"kind": "fresh", "model": {"name": "m.idf", "text": MODEL}}).json()
        candidate = c.post(f"/api/model/imports/{doc['id']}/candidate").json()
        trace = c.post("/api/traces", json={"text": self.text})
        self.assertEqual(trace.status_code, 201, trace.text)
        return {**self.body, "version": f"candidate:{candidate['id']}", "trace_id": trace.json()["trace_id"]}

    def wait(self, c, key, *states):
        end = time.monotonic() + 60
        while (doc := c.get(f"/api/forecasts/{key}").json())["state"] not in states:
            self.assertLess(time.monotonic(), end, doc)
            time.sleep(0.05)
        return doc

    def test_a_forecast_over_http_from_trace_to_evidence(self):
        with self.client() as c:
            body = self.ready(c)
            self.assertTrue(c.post("/api/traces", json={"text": self.text}).json()["already_stored"])
            house = c.get(f"/api/traces/{body['trace_id']}").json()["bindings"]
            self.assertEqual({b["status"] for b in house if b["point"].startswith("Z")}, {"missing"})  # the active model is another building, and nothing of it stands in
            self.assertEqual(c.post("/api/forecasts", json={**body, "version": "active"}).status_code, 422)
            bound = c.get(f"/api/traces/{body['trace_id']}", params={"version": body["version"]}).json()["bindings"]
            self.assertEqual({b["status"] for b in bound}, {"ok"})
            sent = c.post("/api/forecasts", json=body, headers={"Idempotency-Key": "one"})
            self.assertEqual(sent.status_code, 202, sent.text)
            key = sent.json()["forecast_id"]
            self.assertEqual(c.post("/api/forecasts", json=body, headers={"Idempotency-Key": "one"}).json()["forecast_id"], key)
            doc = self.wait(c, key, "done", "failed")
            self.assertEqual((doc["state"], doc["claim"], doc["origin"], doc["steps_stored"]), ("done", "causal", "synthetic", doc["steps"]), doc["error"])
            self.assertEqual(doc["model"]["sha256"], next(iter({f["model"]["sha256"] for f in c.get("/api/forecasts").json()["forecasts"]})))
            self.assertEqual(set(doc["result"]["score"]), set(doc["targets"]))
            rows = c.get(f"/api/forecasts/{key}/series", params={"point": "ZB-T"}).json()["rows"]
            self.assertEqual(len(rows), COUNT)
            self.assertTrue(all(r["band"] is None for r in rows[:forecast_band()]))
            self.assertIsNotNone(rows[-1]["band"])
            step = c.get(f"/api/forecasts/{key}/steps/{rows[0]['k']}").json()
            self.assertEqual((step["target"], step["predictions"]["ZB-T"]["value"]), (rows[0]["target"], rows[0]["predicted"]))
            self.assertTrue(c.get(f"/api/forecasts/{key}/commands").json()["changes"])
            self.assertEqual(len(c.get(f"/api/forecasts/{key}/graph").json()["zones"]), 2)
            for path in (f"/api/forecasts/{key}/steps/99999", f"/api/forecasts/{key}/steps/-1", f"/api/forecasts/{key}/series?point=nope", "/api/forecasts/00000000-0000-4000-8000-000000000000"):
                self.assertEqual(c.get(path).status_code, 404, path)

    def test_a_stopped_server_leaves_a_forecast_that_can_go_on(self):
        with self.client() as c:
            body = {**self.ready(c), "title": "interrupted"}
            whole = self.wait(c, c.post("/api/forecasts", json=body).json()["forecast_id"], "done")
            real_keep = forecast.Store.keep
            def slow(store, key, k, *rest):
                real_keep(store, key, k, *rest)
                if k > 40:
                    time.sleep(0.05)
            with mock.patch.object(forecast.Store, "keep", slow):
                key = c.post("/api/forecasts", json=body).json()["forecast_id"]
                while c.get(f"/api/forecasts/{key}").json()["steps_stored"] < 45:
                    time.sleep(0.01)
                self.assertEqual(c.post(f"/api/forecasts/{key}/resume").status_code, 409)
                c.__exit__(None, None, None)
        with self.client() as c:
            doc = c.get(f"/api/forecasts/{key}").json()
            self.assertEqual(doc["state"], "interrupted")
            self.assertLess(doc["steps_stored"], doc["steps"])
            self.assertEqual(c.post(f"/api/forecasts/{key}/resume").status_code, 202)
            done = self.wait(c, key, "done", "failed")
            self.assertEqual((done["state"], done["result"]["chain"], done["result"]["score"]), ("done", whole["result"]["chain"], whole["result"]["score"]), done["error"])
            self.assertEqual(done["result"]["largest_repeat_difference"], 0.0)

    def test_cancel_keeps_what_is_stored(self):
        with self.client() as c:
            body = {**self.ready(c), "intervals": 600}
            key = c.post("/api/forecasts", json=body).json()["forecast_id"]
            while c.get(f"/api/forecasts/{key}").json()["steps_stored"] < 5:
                time.sleep(0.01)
            c.delete(f"/api/forecasts/{key}")
            doc = self.wait(c, key, "cancelled", "done")
            self.assertEqual(doc["state"], "cancelled")
            self.assertGreaterEqual(doc["steps_stored"], 5)

    def test_cancel_ends_an_engine_that_is_still_starting(self):
        with mock.patch.object(eplus_worker, "main", never_ready), self.client() as c:
            key = c.post("/api/forecasts", json=self.ready(c)).json()["forecast_id"]
            deadline = time.monotonic() + 30
            while not (engines := [p for p in multiprocessing.active_children() if p.name.startswith("Spawn")]):
                self.assertLess(time.monotonic(), deadline, "no engine was started")
                time.sleep(0.01)
            began = time.monotonic()
            c.delete(f"/api/forecasts/{key}")
            doc = self.wait(c, key, "cancelled", "failed", "done")
            self.assertEqual((doc["state"], doc["steps_stored"]), ("cancelled", 0))
            while any(p.is_alive() for p in engines) and time.monotonic() < began + 20:
                time.sleep(0.05)
            self.assertLess(time.monotonic() - began, 10, "the engine outlived the cancel")

    def test_bad_bodies_are_refused_with_a_reason(self):
        with self.client() as c:
            body = self.ready(c)
            for change, status, text in (({"intervals": 99999}, 422, "intervals"), ({"first_issue_at": "2026-07-15"}, 422, ""), ({"trace_id": "00000000-0000-4000-8000-000000000000"}, 404, "no such trace"), ({"targets": ["nope"]}, 422, "nope"), ({"weather": "tomorrow"}, 422, "")):
                with self.subTest(change):
                    got = c.post("/api/forecasts", json={**body, **change})
                    self.assertEqual(got.status_code, status, got.text)
                    self.assertIn(text, got.text)
            self.assertEqual(c.post("/api/traces", json={"text": "{}"}).status_code, 422)

            head = {**self.head, "points": [{**p, "twin": ["x"]} for p in self.head["points"]]}
            self.assertEqual(c.post("/api/traces", json={"text": json.dumps(head)}).status_code, 422)

    def test_a_name_given_twice_changes_no_prediction(self):
        with self.client() as c:
            body = {**self.ready(c), "intervals": 40}
            chains = []
            for targets in (["ZB-T"], ["ZB-T", "ZB-T"]):
                doc = self.wait(c, c.post("/api/forecasts", json={**body, "targets": targets}).json()["forecast_id"], "done", "failed")
                self.assertEqual((doc["state"], doc["targets"]), ("done", ["ZB-T"]), doc["error"])
                self.assertEqual(doc["reference_score"]["status"], c.get(f"/api/model/score?version={body['version']}").json()["score"]["status"])
                self.assertIs(doc["reference_score"]["applies"], False)  # the two-zone model was never scored
                chains.append([x["predicted"] for x in c.get(f"/api/forecasts/{doc['forecast_id']}/series?point=ZB-T").json()["rows"]])
                self.assertEqual(c.get(f"/api/forecasts/{doc['forecast_id']}/steps/99999999999999999999").status_code, 404)
            self.assertEqual(*chains)

    def test_a_start_that_found_the_queue_full_begins_when_it_is_sent_again(self):
        with self.client() as c:
            body, key = {**self.ready(c), "intervals": 5}, {"Idempotency-Key": "again"}
            with mock.patch("twin_server.experiments.Lab.submit", side_effect=experiments.Full("the queue is full")):
                self.assertEqual(c.post("/api/forecasts", json=body, headers=key).status_code, 429)
            first = c.post("/api/forecasts", json=body, headers=key)
            self.assertEqual(first.status_code, 202, first.text)
            self.assertEqual(self.wait(c, first.json()["forecast_id"], "done", "failed")["state"], "done")
            self.assertEqual(len(c.get("/api/forecasts").json()["forecasts"]), len({f["forecast_id"] for f in c.get("/api/forecasts").json()["forecasts"]}))
            self.assertEqual(c.post("/api/forecasts", json=body, headers=key).json()["forecast_id"], first.json()["forecast_id"])

    def full(self, c, body, key):
        with mock.patch("twin_server.experiments.Lab.submit", side_effect=experiments.Full("the queue is full")):
            self.assertEqual(c.post("/api/forecasts", json=body, headers=key).status_code, 429)
        return c.get("/api/forecasts").json()["forecasts"][-1]["forecast_id"]

    def test_the_same_start_sent_twice_at_once_runs_once(self):
        with self.client() as c:
            body, key = {**self.ready(c), "intervals": 5}, {"Idempotency-Key": "both"}
            first, submitted, real = self.full(c, body, key), [], experiments.Lab.submit

            def slow(lab, *args):
                submitted.append(1)
                time.sleep(0.2)
                return real(lab, *args)
            with mock.patch("twin_server.experiments.Lab.submit", slow), concurrent.futures.ThreadPoolExecutor(4) as pool:
                got = list(pool.map(lambda _: c.post("/api/forecasts", json=body, headers=key), range(4)))
            self.assertEqual(({g.status_code for g in got}, {g.json()["forecast_id"] for g in got}, len(submitted)), ({202}, {first}, 1))
            self.assertEqual(self.wait(c, first, "done", "failed")["state"], "done")

    def test_a_start_that_was_cancelled_is_not_begun_by_sending_it_again(self):
        with self.client() as c:
            body, key = {**self.ready(c), "intervals": 5}, {"Idempotency-Key": "stopped"}
            first = self.full(c, body, key)
            self.assertEqual(c.delete(f"/api/forecasts/{first}").json()["state"], "cancelled")
            self.assertEqual(c.post("/api/forecasts", json=body, headers=key).json()["state"], "cancelled")
            self.assertEqual(c.post(f"/api/forecasts/{first}/resume").status_code, 202)
            self.assertEqual(self.wait(c, first, "done", "failed")["state"], "done")


def forecast_band() -> int:
    from twin_server import api_forecast
    return api_forecast.BAND_LEAST


if __name__ == "__main__":
    unittest.main()
