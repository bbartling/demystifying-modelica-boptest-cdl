"""How examples/diagnosis/evaluate.py compares an answer with its label, and what its report says. No EnergyPlus."""
from __future__ import annotations

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "energyplus-twin"), str(ROOT / "energyplus-twin" / "examples" / "diagnosis"), str(ROOT / "energyplus-twin" / "examples" / "forecast")]

import isolated_twin  # noqa: E402,F401
import evaluate  # noqa: E402
import scenarios  # noqa: E402

T0 = dt.datetime(2026, 7, 15, 6, tzinfo=dt.timezone.utc)
TARGETS = [(T0 + dt.timedelta(minutes=i)).isoformat() for i in range(1440)]
at = TARGETS.__getitem__


def event(key: str, point: str, minute: int, since: int | None = None) -> dict:
    return {"id": key, "kind": "deviation", "point": point, "alarm": minute, "alarm_at": at(minute), "since": max(0, minute - 14) if since is None else since}


def cause(name, events, points, possible=None) -> dict:
    return {"cause": name, "points": points, "event_ids": events, "possible": possible or [name], "decided_at": at(1439)}


def label(where="telemetry", affects=("T",), onset=300, name="zone air sensor", visible=..., observable=..., possible=None) -> dict:
    return {"where": where, "affects": list(affects), "onset": None if where is None else at(onset), "visible": None if where is None or visible is None else at(onset if visible is ... else visible),
            "observable": list(affects) if observable is ... else list(observable), "cause": name, "possible": possible}


def judge(what: dict, events=(), causes=()) -> dict:
    return evaluate.judge(what, {"events": list(events), "causes": list(causes), "judged": {"T": 1.0, "OTHER": 0.5}}, TARGETS)


class JudgeTests(unittest.TestCase):
    def test_right_cause(self):
        j = judge(label(), [event("a", "T", 320)], [cause("zone air sensor", ["a"], ["T"])])
        self.assertEqual((j["verdict"], j["detected"], j["delay_min"], j["diagnosis_min"], j["false_alarms"], j["false_diagnoses"]), ("right cause", True, 20, 1139, 0, 0))

    def test_a_diagnosis_about_another_point_is_not_the_right_one(self):
        j = judge(label(), [event("a", "T", 320)], [cause("zone air sensor", ["a"], ["OTHER"])])
        self.assertEqual((j["verdict"], j["false_diagnoses"]), ("no answer", 1))

    def test_a_diagnosis_on_an_unrelated_event_is_false(self):
        j = judge(label(), [event("a", "T", 320), event("b", "OTHER", 400)], [cause("zone air sensor", ["b"], ["T"]), cause("air flow restriction", ["b"], ["OTHER"])])
        self.assertEqual((j["verdict"], j["false_alarms"], j["false_diagnoses"]), ("no answer", 1, 2))

    def test_an_early_event(self):
        j = judge(label(), [event("a", "T", 200)], [cause("zone air sensor", ["a"], ["T"])])
        self.assertEqual((j["verdict"], j["detected"], j["false_alarms"], j["false_diagnoses"], j["delay_min"]), ("missed", False, 1, 1, None))

    def test_an_event_that_began_before_the_fault_is_no_sign_of_it(self):
        for since, found in ((299, False), (300, True)):
            j = judge(label(), [event("a", "T", 314, since)], [cause("zone air sensor", ["a"], ["T"])])
            self.assertEqual((j["detected"], j["false_alarms"], j["false_diagnoses"]), (found, int(not found), int(not found)), since)

    def test_an_unrelated_event(self):
        j = judge(label(), [event("b", "OTHER", 400)])
        self.assertEqual((j["verdict"], j["detected"], j["false_alarms"]), ("missed", False, 1))

    def test_a_late_event_counts_and_its_delay_is_shown(self):
        j = judge(label(), [event("a", "T", 1400)], [cause("zone air sensor", ["a"], ["T"])])
        self.assertEqual((j["verdict"], j["delay_min"]), ("right cause", 1100))

    def test_several_events_of_one_fault_are_one_detection(self):
        events = [event("a", "T", 320), event("b", "T", 500), event("c", "T", 700)]
        j = judge(label(), events, [cause("zone air sensor", ["a", "b", "c"], ["T"])])
        self.assertEqual((j["verdict"], j["delay_min"], j["false_alarms"], j["further_events"]), ("right cause", 20, 0, 2))
        j = judge(label(), events, [cause("zone air sensor", ["b"], ["T"])])  # not linked to the event that was matched
        self.assertEqual((j["verdict"], j["false_diagnoses"]), ("no answer", 1))

    def test_overlapping_faults_need_an_event_each(self):
        two = {**label(), "faults": [label(affects=("T", "OTHER")), label(affects=("T",), name="stuck sensor")]}
        events = [event("a", "T", 320), event("b", "OTHER", 340)]
        both = judge(two, events, [cause("zone air sensor", ["b"], ["OTHER"]), cause("stuck sensor", ["a"], ["T"])])
        self.assertEqual([f["verdict"] for f in both["faults"]], ["right cause", "right cause"])
        self.assertEqual(both["false_diagnoses"], 0)
        one = judge(two, events[:1], [cause("zone air sensor", ["a"], ["T"])])
        self.assertEqual(sorted(f["detected"] for f in one["faults"]), [False, True])

    def test_an_unobservable_fault(self):
        hidden = label(where="plant", visible=None, observable=())
        self.assertEqual(judge(hidden)["verdict"], "unobservable")
        j = judge(hidden, [event("a", "T", 320)], [cause("zone air sensor", ["a"], ["T"])])
        self.assertEqual((j["verdict"], j["detected"], j["false_alarms"], j["false_diagnoses"]), ("unobservable", False, 1, 1))

    def test_no_cause_where_none_can_be_known(self):
        unclear = label(name=None, possible="zone air sensor")
        self.assertEqual(judge(unclear, [event("a", "T", 320)], [cause(None, ["a"], ["T"], ["zone air sensor"])])["verdict"], "abstained")

    def test_a_healthy_day(self):
        healthy = label(where=None, name=None, affects=())
        self.assertEqual(judge(healthy)["verdict"], "quiet")
        j = judge(healthy, [event("a", "T", 20)], [cause("stuck sensor", ["a"], ["T"])])
        self.assertEqual((j["verdict"], j["false_alarms"], j["false_diagnoses"]), ("false alarm", 1, 1))

    def test_every_made_fault_names_the_points_it_can_move(self):
        for kind, spec in {**scenarios.KINDS, **scenarios.HARD}.items():
            if spec["where"]:
                self.assertTrue(scenarios.AFFECTS.get(spec.get("like", kind)), kind)


class BlindTests(unittest.TestCase):
    def test_the_name_of_a_recording_says_nothing_about_its_case(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(evaluate.scenarios, "make", return_value=({}, [], {})), mock.patch.object(evaluate, "EnergyPlusAdapter"):
            for sub in ("recordings", "labels"):
                (Path(folder) / sub).mkdir()
            job = (folder, "sensor bias", 11, "07-14", None, None)
            self.assertNotEqual(evaluate.write_case(job)["name"], evaluate.write_case(job)["name"])


def rows(days: int) -> list[tuple]:
    out = []
    for n in range(days):
        base = {"day": f"d{n}", "seed": n, "kind": "x", "size": None, "outdoor": [20, 30]}
        for what, events, causes in ((label(where=None, name=None, affects=()), [event("a", "T", 20)] if n == 0 else [], []),
                                     (label(), [event("a", "T", 300 + 10 * (n + 1), 300)], [cause("zone air sensor", ["a"], ["T"])])):
            answer = {"events": events, "causes": causes, "judged": {"T": 1.0, "OTHER": 0.5}}
            out.append(({**what, **base}, evaluate.judge(what, answer, TARGETS), answer))
    return out


NORMAL = {"points": {"T": {"parts": {"day": {"usual": 0.0, "limit": 0.1, "outdoor": [20, 30]}}, "longest_still": 5}}, "days": 2}


class ReportTests(unittest.TestCase):
    def test_counts_and_denominators_and_no_interval_for_few_days(self):
        text = evaluate.report(rows(3), NORMAL, "EnergyPlus x, 2 reference days, 6 earlier-judged days")
        for wanted in ("| Independent base days (date and seed) | 3 |", "| Seeds | 3 |", "| Scenarios | 6 |", "| Days without a fault | 3 |", "| Eligible minutes, of all points | 17280 |", "| Judged share of them | 75.0 % |",
                       "| False alarms per eligible day without a fault | 0.33 (1 events on 3 days) |", "| Faults missed | 0 of 3 |", "| Faults with no cause named | 0 of 3 |", "| Wrong cause named | 0 of 3 |",
                       "| Online detection delay after the start of the fault, minutes: median, 90th percentile, largest | 20, 30, 30 |",
                       "| Online detection delay after the true values had visibly moved, minutes: the same | 20, 30, 30 |", "No intervals are given"):
            self.assertIn(wanted, text)
        self.assertNotIn(" to 100 %", text)

    def test_twelve_base_days_give_a_bootstrap_that_repeats(self):
        first = evaluate.report(rows(12), NORMAL, "EnergyPlus x, 2 reference days, 24 earlier-judged days")
        self.assertEqual(first, evaluate.report(rows(12), NORMAL, "EnergyPlus x, 2 reference days, 24 earlier-judged days"))
        self.assertIn("bootstrap over the 12 base days", first)


if __name__ == "__main__":
    unittest.main()
