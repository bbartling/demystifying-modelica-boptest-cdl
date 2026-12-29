"""Finding deviations and naming causes. Made series only, no EnergyPlus; examples/diagnosis/evaluate.py has the simulated test."""
from __future__ import annotations

import datetime as dt
import math
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "energyplus-twin")]

import isolated_twin  # noqa: E402,F401
from twin_server import detect  # noqa: E402

T0 = dt.datetime(2026, 7, 15, 6, tzinfo=dt.timezone.utc)
TWINS = {"T": "zone_b.temp_c", "FLOW": "zone_b_vav_reheat.outlet_flow_kg_s", "DAMPER": "zone_b_vav_reheat.damper_fraction", "DAT": "zone_b_vav_reheat.outlet_temp_c", "SAT": "ahu.supply_temp_c", "FAN": "ahu.supply_flow_kg_s"}
NOISE = {"T": 0.05, "FLOW": 0.003, "DAMPER": 0.003, "DAT": 0.1, "SAT": 0.1, "FAN": 0.004}


def made(seed: int, change=lambda i, n, v: v, minutes: int = 720, outdoor: float = 28.0, mode="day", without=()) -> detect.Day:
    rng = random.Random(seed)
    points = {}
    for n, twin in TWINS.items():
        if n in without:
            continue
        sim = []
        for i in range(minutes):
            wave = math.sin(i / 60)
            step = 1.0 if 200 <= i < 500 else 0.0
            sim.append({"T": 24 - step + 0.1 * wave, "FLOW": 0.1 + 0.15 * step + 0.02 * wave, "DAMPER": 0.35 + 0.3 * step + 0.05 * wave, "DAT": 13.0, "SAT": 13.0, "FAN": 0.2 + 0.15 * step + 0.02 * wave}[n])
        real = [change(i, n, v) for i, v in enumerate(sim)]
        points[n] = {"twin": twin, "simulated": sim, "measured": [None if v is None else round(v + rng.gauss(0, NOISE[n]), 4) for v in real]}
    return {"targets": [(T0 + dt.timedelta(minutes=i)).isoformat() for i in range(minutes)], "modes": [mode] * minutes, "outdoor": [outdoor] * minutes, "points": points}


NORMAL = detect.learn([made(1), made(2), made(3)])


def judge(d: detect.Day):
    found = detect.detect(d, NORMAL)
    return found, {c["cause"] for c in detect.retrospective_diagnosis(d, found)}


class LearnTests(unittest.TestCase):
    """The reference days are read by the same rule as the day that is judged."""
    def limit(self, d):
        return detect.learn([d, made(2), made(3)])["points"]["T"]["parts"]["day"]["limit"]

    def test_withheld_minutes_teach_nothing(self):
        d, usual = made(1), NORMAL["points"]["T"]["parts"]["day"]["limit"]
        d["withheld"] = [300 <= i < 312 for i in range(720)]
        for i in range(300, 312):
            d["points"]["T"]["simulated"][i] = 90.0
        self.assertLess(self.limit(d), 1.5 * usual)

    def test_a_mean_does_not_reach_across_a_gap_or_a_jump_in_the_time(self):
        for name in ("gap", "jump"):
            with self.subTest(name):
                d = made(1)
                for i in range(292, 300):  # eight wild readings: too few for a mean of their own
                    d["points"]["T"]["measured"][i] += 50
                for i in (291, 300):
                    if name == "gap":
                        d["points"]["T"]["measured"][i] = None
                if name == "jump":
                    d["targets"] = [(T0 + dt.timedelta(minutes=i + 60 * (i >= 292) + 60 * (i >= 300))).isoformat() for i in range(720)]
                self.assertLess(self.limit(d), 1.5 * NORMAL["points"]["T"]["parts"]["day"]["limit"])

    def test_the_longest_stand_still_ends_at_a_jump_in_the_time(self):
        d = made(1)
        d["points"]["T"]["measured"][280:320] = [24.0] * 40
        whole = detect.learn([d, made(2)])["points"]["T"]["longest_still"]
        d["targets"] = [(T0 + dt.timedelta(minutes=i + 60 * (i >= 300))).isoformat() for i in range(720)]
        self.assertEqual((whole, detect.learn([d, made(2)])["points"]["T"]["longest_still"]), (39, 19))


class UnjudgedTests(unittest.TestCase):
    def test_nothing_is_said_in_a_mode_that_the_reference_days_did_not_have(self):
        stuck = made(9, lambda i, n, v: 24.0 if n == "T" and i > 100 else v)
        stuck["points"]["T"]["measured"][101:] = [24.0] * 619
        slow = made(9)
        for n in ("T", "FLOW", "DAMPER", "DAT"):
            slow["points"][n]["measured"] = slow["points"][n]["measured"][20:] + [None] * 20
        for name, d, cause in (("stuck", stuck, "stuck sensor"), ("clock", slow, "clock of the controller")):
            with self.subTest(name):
                self.assertIn(cause, judge(d)[1])
                found, causes = judge({**d, "modes": ["never seen"] * 720})
                self.assertEqual((found["events"], causes, set(found["judged"].values())), ([], set(), {0.0}))

    def test_leaving_out_the_worst_readings_is_no_explanation(self):
        """The model is wrong for half an hour, and the next 45 minutes are not judged. No large shift has anything to compare the bad readings with."""
        rng = random.Random(3)
        sim = [1.0 if i < 30 else None if i < 75 else 0.02 * math.sin(i / 200) for i in range(360)]
        real = [None if v is None else rng.gauss(0, 0.01) for v in sim]
        shift, part, _, _ = detect.lag({"simulated": sim, "measured": real}, 360)
        self.assertLess(part, 0.5, shift)

    def test_too_few_judged_minutes_name_no_clock(self):
        d = made(9)
        for n in ("T", "FLOW", "DAMPER", "DAT"):
            d["points"][n]["measured"] = d["points"][n]["measured"][20:] + [None] * 20
        d["modes"] = ["day" if i % 360 >= 200 else "never seen" for i in range(720)]  # 160 judged minutes in each window of 360, half of it is 180
        self.assertNotIn("lag", {e["kind"] for e in detect.detect(d, NORMAL)["events"]})

    def test_a_sensor_that_was_silent_did_not_stand_still(self):
        def with_gap(length):
            d = made(9)
            t = d["points"]["T"]
            for i in range(100, 200 + length):
                t["measured"][i] = 24.0 if not 105 <= i < 105 + length else None
            for i in range(105 + length + 55, 720):  # it moves again after 55 equal readings
                t["measured"][i] = 24.0 + (i % 2) * 0.1
            return [e for e in detect.detect(d, NORMAL)["events"] if e["kind"] == "still"]
        self.assertEqual(with_gap(300), [])
        self.assertEqual(with_gap(detect.WINDOW), [])
        self.assertEqual(len(with_gap(detect.WINDOW - 1)), 1)

    def test_a_still_sensor_that_falls_silent_is_no_longer_followed(self):
        d = made(9)
        d["points"]["T"]["measured"][100:300] = [24.0] * 200
        d["points"]["T"]["measured"][300:] = [None] * 420
        e, = (e for e in detect.detect(d, NORMAL)["events"] if e["kind"] == "still")
        self.assertTrue(e["closed"] and "moved" not in e["closed"], e["closed"])
        self.assertLess(e["end"], 300 + detect.WINDOW)

    def test_a_still_event_begins_where_the_value_stopped(self):
        d = made(9)
        p = d["points"]["T"]
        p["measured"][100:] = [24.0 if i % 2 == 0 else None for i in range(100, 720)]
        p["arrived"] = [d["targets"][i] for i in range(720)]
        p["arrived"][102] = d["targets"][700]
        e = next(e for e in detect.detect(d, NORMAL)["events"] if e["kind"] == "still")
        self.assertEqual((e["from"], e["alarm"], e["alarm_at"]), (100, 220, d["targets"][700]))

    def test_an_assumed_arrival_stays_marked(self):
        d = made(9, lambda i, n, v: v + 2 if n == "T" and i > 200 else v)
        for assumed in (False, True):
            d["points"]["T"]["assumed"] = [assumed] * 720
            e = next(e for e in detect.detect(d, NORMAL)["events"] if e["point"] == "T")
            self.assertEqual(e.get("receipt_assumed", False), assumed)


class DetectTests(unittest.TestCase):
    def test_a_healthy_day_is_quiet(self):
        for seed in range(10, 16):
            found, causes = judge(made(seed))
            self.assertEqual((found["events"], causes), ([], set()))

    def test_both_directions_are_noticed_and_nothing_before_the_fault(self):
        for size in (0.6, -0.6):
            found, causes = judge(made(10, lambda i, n, v: v + size if n == "T" and i >= 300 else v))
            self.assertEqual([(e["point"], e["sign"]) for e in found["events"]], [("T", 1 if size > 0 else -1)])
            self.assertTrue(300 + detect.HOLD - 1 <= found["events"][0]["alarm"] <= 330, found["events"])
            self.assertEqual(causes, {"zone air sensor"})

    def test_an_alarm_does_not_use_later_readings(self):
        whole = made(10, lambda i, n, v: v + 0.6 if n == "T" and i >= 300 else v)
        first = detect.detect(whole, NORMAL)["events"][0]["alarm"]
        cut = {**whole, "points": {n: {**p, "measured": p["measured"][:first + 1] + [None] * (720 - first - 1)} for n, p in whole["points"].items()}}
        self.assertEqual(detect.detect(cut, NORMAL)["events"][0]["alarm"], first)

    def test_a_mode_or_weather_never_seen_is_not_judged(self):
        bad = lambda i, n, v: v + 3 if n == "T" else v
        for d in (made(10, bad, outdoor=36.0), made(10, bad, mode="night")):
            found, _ = judge(d)
            self.assertEqual(found["events"], [])
            self.assertEqual(found["judged"]["T"], 0)

    def test_missing_readings_are_no_deviation_and_lower_the_coverage(self):
        found, _ = judge(made(10, lambda i, n, v: None if n == "T" and i >= 360 else v))
        self.assertEqual(found["events"], [])
        self.assertLess(found["judged"]["T"], 0.52)

    def test_a_sensor_that_stands_still(self):
        d = made(10)
        d["points"]["T"]["measured"][300:] = [d["points"]["T"]["measured"][300]] * 420
        found, causes = judge(d)
        self.assertEqual(found["events"][0]["kind"], "still")
        self.assertEqual(causes, {"stuck sensor"})

    def test_a_slow_clock(self):
        d = made(10)
        for n in ("T", "FLOW", "DAMPER", "DAT"):
            seen = d["points"][n]["measured"]
            d["points"][n]["measured"] = seen[20:] + [None] * 20
        found, causes = judge(d)
        self.assertEqual(causes, {"clock of the controller"})
        self.assertEqual(next(e["largest"] for e in found["events"] if e["kind"] == "lag"), -20)

    def test_less_air_with_an_open_damper_needs_a_second_witness(self):
        less = lambda i, n, v: v - 0.06 if n in ("FLOW", "FAN") and i >= 250 else v
        self.assertEqual(judge(made(10, less))[1], {"air flow restriction"})
        only = lambda i, n, v: v - 0.06 if n == "FLOW" and i >= 250 else v
        self.assertEqual(judge(made(10, only))[1], {None})

    def test_warm_supply_air_is_named_only_with_a_second_witness(self):
        both = lambda i, n, v: v + 2 if n in ("SAT", "DAT") and i >= 250 else v
        one = lambda i, n, v: v + 2 if n == "SAT" and i >= 250 else v
        self.assertEqual(judge(made(10, both))[1], {"less cooling from the coil"})
        self.assertEqual(judge(made(10, one))[1], {"supply air sensor"})
        d = made(10, one, without=("DAT",))
        found, causes = judge(d)
        self.assertEqual(causes, {None})
        self.assertIn("less cooling from the coil", detect.retrospective_diagnosis(d, found)[0]["possible"])
        self.assertTrue(detect.retrospective_diagnosis(d, found)[0]["measure"])

    def test_a_zone_that_can_not_answer_gives_no_cause(self):
        d = made(10, lambda i, n, v: v + 0.6 if n == "T" and i >= 300 else v)
        d["points"]["DAMPER"]["simulated"] = [1.0] * 720
        d["points"]["DAMPER"]["measured"] = [None] * 720
        self.assertEqual(judge(d)[1], {None})

    def test_minutes_near_a_fault_are_not_for_fitting(self):
        d = made(10, lambda i, n, v: v + 0.6 if n == "T" and i >= 300 else v)
        found = detect.detect(d, NORMAL)
        use = detect.usable(d, found)
        self.assertEqual(sum(use), found["events"][0]["alarm"] - 180)
        self.assertFalse(any(use[300:]))
        self.assertTrue(all(detect.usable(d, {"events": []})))

    def test_one_day_is_not_enough_to_learn_from(self):
        with self.assertRaises(ValueError):
            detect.learn([made(1)])


class ArrivalTests(unittest.TestCase):
    def test_a_late_reading_makes_the_alarm_later(self):
        d = made(10, lambda i, n, v: v + 0.6 if n == "T" and i >= 300 else v)
        when = lambda late: detect.detect({**d, "points": {n: {**p, "arrived": [(T0 + dt.timedelta(minutes=i + (late if i >= 300 else 0))).isoformat() for i in range(720)]} for n, p in d["points"].items()}}, NORMAL)["events"][0]
        soon, late = when(0), when(180)
        self.assertEqual(soon["alarm"], late["alarm"])
        self.assertEqual(dt.datetime.fromisoformat(late["alarm_at"]) - dt.datetime.fromisoformat(soon["alarm_at"]), dt.timedelta(minutes=180))

    def test_a_late_reading_that_the_alarm_did_not_need_changes_nothing(self):
        d = made(10, lambda i, n, v: v + 0.6 if n == "T" and i >= 300 else v)
        arrived = lambda i: (T0 + dt.timedelta(minutes=700 if i == 5 else i)).isoformat()
        event = detect.detect({**d, "points": {n: {**p, "arrived": [arrived(i) for i in range(720)]} for n, p in d["points"].items()}}, NORMAL)["events"][0]
        self.assertEqual(dt.datetime.fromisoformat(event["alarm_at"]), T0 + dt.timedelta(minutes=event["alarm"]))

    def test_a_fault_in_the_sensor_of_the_controller_is_offered_and_not_claimed(self):
        d = made(10, lambda i, n, v: v + 0.1 if n in ("FLOW", "FAN", "DAMPER") and i >= 300 else v)
        found = detect.detect(d, NORMAL)
        causes = detect.retrospective_diagnosis(d, found)
        self.assertEqual({c["cause"] for c in causes}, {None})
        self.assertTrue(any("zone air sensor" in c["possible"] for c in causes), causes)


def shifted(seed: int = 55, size: float = 2.0, until: int = 720, **more) -> detect.Day:
    return made(seed, lambda i, n, v: v + size if n == "T" and i < until else v, **more)


def judged_only(d: detect.Day, *spans) -> detect.Day:
    """The same day, with a known mode only inside the spans (first and last minute)."""
    return {**d, "modes": ["day" if any(a <= i <= b for a, b in spans) else "never seen" for i in range(len(d["targets"]))]}


def on_t(d: detect.Day, normal=NORMAL):
    return [e for e in detect.detect(d, normal)["events"] if e["point"] == "T" and e["kind"] == "deviation"]


def cut(d: detect.Day, t: int) -> detect.Day:
    """What had happened before minute t."""
    out = {k: v[:t] for k, v in d.items() if k != "points"}
    out["points"] = {n: {k: v if k == "twin" else v[:t] for k, v in p.items()} for n, p in d["points"].items()}
    return out


def spoiled(d: detect.Day, t: int) -> detect.Day:
    """The same day up to minute t, and other things after it."""
    n = len(d["targets"])
    out = {**d, "modes": d["modes"][:t] + ["never seen"] * ((n - t) // 2) + ["day"] * (n - t - (n - t) // 2), "outdoor": d["outdoor"][:t] + [28.0] * (n - t)}
    out["points"] = {name: {**p, "measured": p["measured"][:t] + [(None if i % 17 == 0 else (i % 5) - 2.0) for i in range(t, n)], "simulated": p["simulated"][:t] + [1.0] * (n - t)} for name, p in d["points"].items()}
    return out


class SegmentTests(unittest.TestCase):
    """Evidence from apart may not be added up: a minute that is not judged ends the stretch."""

    def test_separate_stretches_are_not_added_up(self):
        for spans in (((9, 22), (130, 130)), ((0, 22), (130, 130)), ((0, 22), (130, 152))):
            self.assertEqual(on_t(judged_only(shifted(until=140), *spans)), [], spans)

    def test_fourteen_judged_minutes_are_too_few_and_fifteen_are_enough(self):
        d = shifted()
        self.assertEqual(on_t(judged_only(d, (100, 122))), [])  # 23 readings: a mean from the 10th, so 14 judged minutes
        event, = on_t(judged_only(d, (100, 123)))
        self.assertEqual((event["alarm"], event["from"]), (123, 100))

    def test_the_mean_uses_only_readings_of_its_stretch(self):
        d = shifted(size=4.0, until=100)  # a large error that ends as the unjudged minutes end
        self.assertEqual(on_t(judged_only(d, (99, 160))), [])

    def test_one_missing_reading_starts_again(self):
        d = shifted()
        d["points"]["T"]["measured"][18] = None
        event = on_t(d)[0]
        self.assertEqual((event["alarm"], event["from"]), (19 + 9 + 14, 19))

    def test_a_gap_in_the_time_and_a_withheld_row_end_the_stretch(self):
        d = shifted()
        late = [dt.datetime.fromisoformat(t) + dt.timedelta(minutes=90 if i >= 18 else 0) for i, t in enumerate(d["targets"])]
        event = on_t({**d, "targets": [t.isoformat() for t in late]})[0]
        self.assertEqual((event["alarm"], event["from"]), (41, 18))
        event = on_t({**d, "withheld": [i == 18 for i in range(720)]})[0]
        self.assertEqual((event["alarm"], event["from"]), (42, 19))

    def test_an_open_event_is_closed_where_judging_stops(self):
        d = judged_only(shifted(), (0, 99), (300, 719))
        first, second = on_t(d)[:2]
        self.assertEqual((first["end"], first["closed"]), (99, f"not judged from {d['targets'][100]}"))
        self.assertEqual((second["alarm"], second["from"]), (323, 300))
        self.assertIsNone(second["closed"])

    def test_a_change_between_two_known_modes_keeps_the_stretch(self):
        normal = {**NORMAL, "points": {n: {**v, "parts": {**v["parts"], "evening": v["parts"]["day"]}} for n, v in NORMAL["points"].items()}}
        d = {**shifted(), "modes": ["day"] * 16 + ["evening"] * 704}
        event = on_t(d, normal)[0]
        self.assertEqual((event["alarm"], event["from"]), (23, 0))

    def test_a_reversal_of_the_sign_ends_one_event_and_needs_its_own_time(self):
        first, second = on_t(made(10, lambda i, n, v: v + (0.6 if i < 300 else -0.6) if n == "T" else v))[:2]
        self.assertEqual((first["sign"], second["sign"]), (1, -1))
        self.assertEqual(first["closed"], "deviation of the other sign")
        self.assertGreaterEqual(second["alarm"], 300 + detect.HOLD - 1)

    def test_day_marks_rows_whose_forecast_was_withheld(self):
        class Nothing:
            def newest(self, *_):
                return None
        record = lambda i, status: {"status": status, "target": (T0 + dt.timedelta(minutes=i)).isoformat(), "commands": {}, "weather": {}, "predictions": {"T": {"simulated": 24.0}}}
        d = detect.day([record(0, "lead-in"), record(1, "issued"), record(2, "withheld")], Nothing(), [{"point": "T", "status": "ok", "kind": "observation", "twin": "zone_b.temp_c"}])
        self.assertEqual(d["withheld"], [False, True])


class OnlineTests(unittest.TestCase):
    """What is said at minute t does not change with what happens later."""

    def check(self, d: detect.Day, times) -> None:
        whole = detect.detect(d, NORMAL)["events"]
        self.assertTrue(whole)
        fixed = ("id", "kind", "point", "sign", "limit", "from", "alarm", "alarm_at")
        for t in times:
            short = detect.detect(cut(d, t), NORMAL)["events"]
            other = [e for e in detect.detect(spoiled(d, t), NORMAL)["events"] if e["alarm"] < t]
            wanted = [e for e in whole if e["alarm"] < t]
            for found in (short, other):
                self.assertEqual([[e[k] for k in fixed] for e in found], [[e[k] for k in fixed] for e in wanted], t)
            for then, now in zip(wanted, short):
                if then["closed_at"] is not None and then["closed_at"] < t:
                    self.assertEqual(now, then, t)
                else:
                    self.assertIsNone(now["closed"], t)
                    self.assertLess(now["end"], t)

    def near(self, d: detect.Day, step: int) -> list[int]:
        """Every step-th minute, and the minutes around each alarm."""
        alarms = [e["alarm"] + more for e in detect.detect(d, NORMAL)["events"] for more in (0, 1, 2)]
        return sorted({*range(5, 721, step), *(t for t in alarms if t <= 720)})

    def test_deviations_at_every_minute(self):
        d = made(10, lambda i, n, v: v + (0.6 if i < 120 else -0.6 if i < 170 else 0.0) if n == "T" and i >= 40 else v, minutes=240)
        d["points"]["T"]["measured"][90] = None
        d["points"]["T"]["arrived"] = [(T0 + dt.timedelta(minutes=i + 3)).isoformat() for i in range(240)]
        self.check(d, range(1, 241))

    def test_a_still_sensor_and_a_slow_clock(self):
        d = made(10)
        d["points"]["T"]["measured"][300:600] = [d["points"]["T"]["measured"][300]] * 300
        self.check(d, self.near(d, 61))
        d = made(10)
        for n in ("T", "FLOW", "DAMPER", "DAT"):
            d["points"][n]["measured"] = d["points"][n]["measured"][20:] + [None] * 20
        self.check(d, self.near(d, 61))


class ReviewTests(unittest.TestCase):
    def test_a_diagnosis_names_its_events_and_when_it_was_decided(self):
        d = made(10, lambda i, n, v: v + 0.6 if n == "T" and i >= 300 else v)
        found = detect.detect(d, NORMAL)
        cause, = detect.retrospective_diagnosis(d, found)
        self.assertEqual(cause["event_ids"], [e["id"] for e in found["events"]])
        self.assertEqual(cause["decided_at"], d["targets"][-1])
        self.assertEqual(cause["evidence"]["T"], "deviates upwards")
        self.assertEqual(cause["evidence"]["FLOW"], "as expected")


if __name__ == "__main__":
    unittest.main()
