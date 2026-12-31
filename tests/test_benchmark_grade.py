"""The judging rules of examples/benchmark, and what run_detector.py reads, freezes and checks. No EnergyPlus."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "energyplus-twin"), str(ROOT / "energyplus-twin" / "examples" / "benchmark")]

import isolated_twin  # noqa: E402,F401
import grade  # noqa: E402
import run_detector  # noqa: E402

T0 = dt.datetime(2026, 7, 15, 6, tzinfo=dt.timezone.utc)
TARGETS = [(T0 + dt.timedelta(minutes=i)).isoformat() for i in range(1440)]
at = TARGETS.__getitem__
BUILD = {"name": "test double", "version": "1", "build": "a"}


def event(key: str, point: str, minute: int, end: int | None = None, sign: int = 1) -> dict:
    return {"id": key, "kind": "deviation", "point": point, "sign": sign, "from": minute - 20, "since": minute - 14, "alarm": minute, "end": end or minute + 30, "alarm_at": at(minute), "onset_estimate": at(minute - 20), "arrived_at": at(minute)}


def cause(name, events, points) -> dict:
    return {"cause": name, "points": points, "event_ids": events, "possible": [name or "unknown"], "decided_at": at(1439)}


def fault(name="zone air sensor", affects=("T",), onset=300, **more) -> dict:
    return {"where": "telemetry", "cause": name, "affects": list(affects), "onset": at(onset), "observable": True, "visible": {affects[0]: at(onset)}, "first_visible": at(onset), "alike": [name], **more}


def label(*faults, **more) -> dict:
    return {"base_day": "07-15", "season": "summer", "kind": "sensor bias", "where": "telemetry" if faults else None, "faults": list(faults), "matched_healthy": None, "nuisance": False, **more}


def answer(events=(), causes=()) -> dict:
    return {"targets": TARGETS, "points": ["OTHER", "T", "U"], "judged": {"T": 1.0, "OTHER": 0.5, "U": 0.0}, "events": list(events), "diagnosis": {"causes": list(causes), "decided_at": at(1439)}}


def one(what: dict, events=(), causes=()) -> dict:
    return grade.score({"d": what}, {"d": answer(events, causes)})[0]


def verdicts(row: dict) -> list[str]:
    return [f["verdict"] for f in row["faults"]]


class RuleTests(unittest.TestCase):
    def test_right_cause_and_delay_from_the_first_visible_minute(self):
        r = one(label(fault(first_visible=at(310))), [event("a", "T", 340)], [cause("zone air sensor", ["a"], ["T"])])
        self.assertEqual((verdicts(r), r["faults"][0]["delay_min"], r["false"], r["unsupported"]), (["right cause"], 30, [], []))
        self.assertEqual((r["eligible"], r["judged"]), (3 * 1440, 1.5 * 1440))

    def test_an_unrelated_early_event_is_a_false_alarm_and_no_detection(self):
        r = one(label(fault()), [event("early", "T", 200), event("other", "OTHER", 400)], [cause("zone air sensor", ["early"], ["T"])])
        self.assertEqual((verdicts(r), [e["id"] for e in r["false"]], len(r["unsupported"])), (["missed"], ["early", "other"], 1))

    def test_two_overlapping_faults_need_two_events(self):
        both = label(fault(affects=("T", "U")), fault("supply air sensor", affects=("T",), onset=400))
        r = one(both, [event("a", "T", 450)])
        self.assertEqual(sorted(verdicts(r)), ["missed", "no answer"])
        r = one(both, [event("a", "U", 350), event("b", "T", 450), event("c", "T", 600)], [cause("zone air sensor", ["a"], ["U"]), cause("supply air sensor", ["b"], ["T"])])
        self.assertEqual((verdicts(r), r["further"], r["false"]), (["right cause", "right cause"], 1, []))

    def test_an_event_that_the_healthy_twin_raises_too_is_no_evidence(self):
        labels = {"f": label(fault(), matched_healthy="h"), "h": label(kind="healthy")}
        rows = grade.score(labels, {"f": answer([event("a", "T", 340)]), "h": answer([event("z", "T", 350)])})
        f, h = rows
        self.assertEqual((f["faults"][0]["detected"], f["faults"][0]["alone"], f["shared_matched"]), (True, False, 1))
        self.assertEqual([e["id"] for e in h["false"]], ["z"])
        rows = grade.score(labels, {"f": answer([event("a", "T", 340)]), "h": answer([event("z", "T", 350, sign=-1)])})
        self.assertEqual((rows[0]["faults"][0]["alone"], rows[0]["shared_matched"]), (True, 0))
        later = event("b", "T", 900)
        rows = grade.score(labels, {"f": answer([event("a", "T", 340), later]), "h": answer([event("z", "T", 350)])})
        self.assertTrue(rows[0]["faults"][0]["alone"], "a second fitting event that the twin does not have still counts")

    def test_an_unobservable_fault(self):
        hidden = label(fault(observable=False, visible={}, first_visible=None))
        r = one(hidden)
        self.assertEqual((verdicts(r), r["false"]), (["unobservable"], []))
        self.assertEqual([e["id"] for e in one(hidden, [event("a", "T", 340)])["false"]], ["a"])
        text = grade.report([r], {"files": {}, "energyplus": BUILD, "reference": {}, "limits": {"points": {}}}, None, "graded")
        self.assertIn("| Recall when unobservable faults count as missed | 0 of 1 (0 %) |", text)
        self.assertIn("| Recall: observable faults noticed | 0 of 0 |", text)

    def test_a_cause_named_for_another_fault_does_not_count_for_an_unobservable_one(self):
        hidden = fault(observable=False, visible={}, first_visible=None, cause="coil", affects=["U"])
        for named, says in (((), "1 of 1 (100 %)"), ((cause("leak", ["b"], ["T"]),), "1 of 1 (100 %)"), ((cause("leak", ["b"], ["U"]),), "0 of 1 (0 %)"), ((cause("coil", ["b"], ["T"]),), "0 of 1 (0 %)")):
            r = one(label(fault(), hidden), [event("a", "T", 340), event("b", "T", 700), event("c", "T", 800)], named)
            text = grade.report([r], {"files": {}, "energyplus": BUILD, "reference": {}, "limits": {"points": {}}}, None, "graded")
            self.assertIn(f"| Unobservable faults for which no cause was named, on days that have an observable fault as well | {says} |", text)
            self.assertIn("| Unobservable faults for which no cause was named, on days without an observable fault | 0 of 0 |", text)
            self.assertIn("| First events of a fault among all events (further events counted as well) | 1 of 3 (33 %) |", text)
            self.assertIn("would have seen 3 events: 1 first events of a fault, 2 further", text)

    def test_a_late_event_is_a_detection_with_its_delay(self):
        r = one(label(fault()), [event("a", "T", 1400)])
        self.assertEqual((r["faults"][0]["detected"], r["faults"][0]["delay_min"], r["false"]), (True, 1100, []))

    def test_a_wrong_cause_and_abstention(self):
        r = one(label(fault()), [event("a", "T", 340)], [cause("stuck sensor", ["a"], ["T"])])
        self.assertEqual((verdicts(r), len(r["unsupported"])), (["wrong cause"], 1))
        none = [cause(None, ["a"], ["T"])]
        self.assertEqual(verdicts(one(label(fault()), [event("a", "T", 340)], none)), ["abstained"])
        self.assertEqual(verdicts(one(label(fault(alike=["zone air sensor", "another load"])), [event("a", "T", 340)], none)), ["right abstention"])
        self.assertEqual(verdicts(one(label(fault(cause=None, alike=[])), [event("a", "T", 340)], none)), ["right abstention"])

    def test_nuisance_days_are_counted_apart(self):
        rows = grade.score({"h": label(kind="healthy"), "n": label(kind="gaps", nuisance=True)}, {"h": answer(), "n": answer([event("a", "T", 340)])})
        text = grade.report(rows, {"files": {}, "energyplus": BUILD, "reference": {}, "limits": {"points": {}}}, None, "graded")
        self.assertIn("| False alarms per eligible healthy day | 0.00 (0 events on 1 days) |", text)
        self.assertIn("| False alarms per eligible nuisance day | 1.00 (1 events on 1 days) |", text)

    def test_an_interval_needs_twelve_base_days_and_keeps_each_together(self):
        self.assertEqual(grade.interval([(1, 2)] * 11), "—")
        self.assertEqual(grade.interval([(1, 2)] * 12), "50 to 50 %")
        rows = [{"base": str(i % 3), "x": i} for i in range(9)]
        self.assertEqual(grade.per_base(rows, lambda r: (1, 2)), [(3, 6)] * 3)

    def test_a_missing_required_field_fails(self):
        for key in ("base_day", "season", "kind", "faults"):
            what = label(fault())
            del what[key]
            with self.assertRaises(SystemExit, msg=key):
                one(what)


def generated(*faults, **more) -> dict:
    """A label as generate.py writes it."""
    true = [f["cause"] for f in faults]
    return {"split": "graded", "day": "07-15", "base": "b00", "season": "summer", "kind": "two faults", "healthy": not faults, "nuisance": None, "faults": list(faults),
            "true_causes": true, "causes_not_told_apart": true, "twin": "h", **more}


def made(name="zone air sensor", affected=("T",), **more) -> dict:
    return {"kind": "zone sensor bias", "where": "telemetry", "size": -0.5, "zone": "B", "cause": name, "onset": at(300), "affected": list(affected), "first_observable": {affected[0]: at(310)}, "observable": True, **more}


class GeneratorLabelTests(unittest.TestCase):
    def test_its_names_are_read_and_the_twin_is_used(self):
        rows = grade.score({"d": generated(made()), "h": generated(kind="healthy twin")}, {"d": answer([event("a", "T", 340)]), "h": answer()})
        d, h = rows
        self.assertEqual((d["base"], d["twin"], d["faults"][0]["delay_min"], h["twin"], h["healthy"]), ("b00", True, 30, False, True))

    def test_two_faults_are_not_unknowable_for_being_two(self):
        two = generated(made(), made("supply air sensor", ("U",)))
        r = one(two, [event("a", "T", 340), event("b", "U", 340)], [cause(None, ["a"], ["T"])])
        self.assertEqual([f["unknowable"] for f in r["faults"]], [False, False])
        self.assertIn("abstained", verdicts(r))
        r = one(generated(made(), causes_not_told_apart=["zone air sensor", "another load in the zone", "no fault"]), [event("a", "T", 340)], [cause(None, ["a"], ["T"])])
        self.assertEqual(verdicts(r), ["right abstention"])

    def test_a_delay_does_not_count_the_lead_in(self):
        early = (T0 - dt.timedelta(hours=10)).isoformat()
        r = one(generated(made(onset=early, first_observable={"T": early})), [event("a", "T", 40)])
        self.assertEqual(r["faults"][0]["delay_min"], 40)


def recording(path: Path, offset: float) -> None:
    head = {"format": "twin-telemetry/v1", "origin": "synthetic", "points": [{"point": "T", "kind": "observation", "twin": "zone_b.temp_c", "unit": "degC"}]}
    rows = [{"point": "T", "event": at(i), "receipt": at(i + 1), "value": 20 + (offset if i >= 100 else 0.0) + 0.01 * (i % 3)} for i in range(240)]
    path.write_text("\n".join(json.dumps(x) for x in (head, *rows)) + "\n", encoding="utf-8")


def fake_day(job, peek: bool = False) -> dict:
    """Stands in for the forecast: the model says 20 °C all day."""
    rows = [json.loads(x) for x in Path(job[0]).read_text(encoding="utf-8").splitlines()][1:]
    by = {r["event"]: r for r in rows}
    got = [by.get(t) for t in TARGETS[:240]]
    model = 20.0 + (max(r["value"] for r in rows) - 20 if peek else 0.0)  # peeking reads the whole day
    return {"targets": TARGETS[:240], "withheld": [False] * 240, "modes": ["m"] * 240, "outdoor": [20.0] * 240,
            "points": {"T": {"twin": "zone_b.temp_c", "simulated": [model] * 240, "measured": [r["value"] if r else None for r in got], "arrived": [r["receipt"] if r else None for r in got]}}}


def peeking_day(job) -> dict:
    return fake_day(job, peek=True)


OPENED: list[str] = []
WATCH = [False]
sys.addaudithook(lambda name, args: OPENED.append(str(args[0])) if WATCH[0] and name == "open" else None)


class RunTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        (self.folder / "recordings").mkdir()
        (self.folder / "sealed").mkdir()
        days = [("aa", "reference", 0.0), ("bb", "reference", 0.0), ("cc", "graded", 3.0), ("dd", "graded", 0.0)]
        for name, _, offset in days:
            recording(self.folder / "recordings" / f"{name}.jsonl", offset)
        labels = {"cc": label(fault(onset=100), matched_healthy="dd"), "dd": label(kind="healthy")}
        sealed = {}
        for name, doc in (("labels.json", labels), ("manifest.json", {})):
            (self.folder / "sealed" / name).write_text(json.dumps(doc), encoding="utf-8")
            sealed[name] = hashlib.sha256((self.folder / "sealed" / name).read_bytes()).hexdigest()
        (self.folder / "index.json").write_text(json.dumps({"days": [{"name": n, "day": "07-15", "split": s} for n, s, _ in days], "sealed": sealed}), encoding="utf-8")

    def go(self, see=fake_day, **more):
        return run_detector.run(self.folder, workers=0, see=see, build=lambda: BUILD, **more)

    def checked(self):
        return grade.check(self.folder, self.folder, "graded", build=lambda: BUILD)

    def test_the_sealed_folder_is_never_opened(self):
        WATCH[0] = True
        try:
            self.go()
        finally:
            WATCH[0] = False
        self.assertTrue(any("index.json" in p for p in OPENED))
        self.assertEqual([p for p in OPENED if "sealed" in p or "labels" in p], [])

    def test_runs_without_the_sealed_folder_then_grades_end_to_end(self):
        hidden = self.folder / "elsewhere"
        (self.folder / "sealed").rename(hidden)
        doc = self.go()
        hidden.rename(self.folder / "sealed")
        first = doc["days"]["cc"]["events"][0]
        self.assertEqual((first["point"], first["onset_estimate"], first["issue_cutoff"], first["alarm_minute"], first["arrived_at"], first["witnesses"]),
                         ("T", at(first["from"]), at(first["alarm"] - 1).replace("Z", "+00:00"), at(first["alarm"]), at(first["alarm"] + 1), []))
        self.assertEqual((doc["online_check"]["violations"], doc["online_check"]["days"]), ([], ["cc", "dd"]))
        self.assertGreater(doc["online_check"]["events_compared"], 0)
        self.assertFalse((self.folder / "online").exists())
        _, frozen, answers, notes = self.checked()
        text = grade.report(grade.score(answers["labels"], answers["days"]), frozen, answers["online_check"], "graded", notes)
        self.assertIn("| Recall: observable faults noticed | 1 of 1 (100 %) |", text)
        self.assertIn("**0 differences.**", text)

    def test_a_detector_that_reads_ahead_is_found(self):
        self.assertTrue(self.go(see=peeking_day)["online_check"]["violations"])

    def test_a_second_run_uses_what_is_stored_and_other_hashes_are_refused(self):
        self.go(sample=0)
        calls = []
        self.go(see=lambda job: calls.append(job) or fake_day(job), sample=0)
        self.assertEqual(calls, [])
        with self.assertRaises(SystemExit) as refused:
            run_detector.run(self.folder, workers=0, see=fake_day, build=lambda: {**BUILD, "build": "b"})
        self.assertIn("energyplus", str(refused.exception))
        recording(self.folder / "recordings" / "aa.jsonl", 0.5)
        with self.assertRaises(SystemExit) as refused:
            self.go()
        self.assertIn("reference recordings", str(refused.exception))

    def test_the_index_of_generate_py_is_read(self):
        self.go(sample=0)
        index = json.loads((self.folder / "index.json").read_text(encoding="utf-8"))
        index["sealed_sha256"] = index.pop("sealed")
        (self.folder / "index.json").write_text(json.dumps(index), encoding="utf-8")
        self.checked()

    def test_development_days_are_the_short_ones_of_generate_py(self):
        self.assertEqual((run_detector.times_of("development"), run_detector.times_of("graded")), (run_detector.generate.SHORT, run_detector.generate.FULL))

    def test_grading_refuses_every_changed_file(self):
        self.go(sample=0)
        self.checked()
        for name in ("sealed/labels.json", "sealed/manifest.json", "recordings/cc.jsonl", "frozen.json"):
            path = self.folder / name
            before = path.read_bytes()
            path.write_bytes(before + b" ")
            with self.assertRaises(SystemExit, msg=name):
                self.checked()
            path.write_bytes(before)
        frozen = json.loads((self.folder / "frozen.json").read_text(encoding="utf-8"))
        frozen["files"]["detect.py"] = "0" * 64
        run_detector.write_json(self.folder / "frozen.json", frozen)
        answers = json.loads((self.folder / "answers.json").read_text(encoding="utf-8"))
        run_detector.write_json(self.folder / "answers.json", {**answers, "frozen_sha256": run_detector.sha256(self.folder / "frozen.json")})
        with self.assertRaises(SystemExit) as refused:
            self.checked()
        self.assertIn("detect.py", str(refused.exception))


if __name__ == "__main__":
    unittest.main()
