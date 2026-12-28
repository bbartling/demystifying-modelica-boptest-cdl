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
    return found, {c["cause"] for c in detect.diagnose(d, found)}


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
        self.assertIn("less cooling from the coil", detect.diagnose(d, found)[0]["possible"])
        self.assertTrue(detect.diagnose(d, found)[0]["measure"])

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
        causes = detect.diagnose(d, found)
        self.assertEqual({c["cause"] for c in causes}, {None})
        self.assertTrue(any("zone air sensor" in c["possible"] for c in causes), causes)


if __name__ == "__main__":
    unittest.main()
