"""The made days of the benchmark: reproducible, matched in pairs, and nothing outside sealed/ says what was done."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path[:0] = [str(APP), str(APP / "examples" / "benchmark")]

import generate  # noqa: E402

PLAN = {"base": [("summer", "usual", ["zone sensor bias", "two faults"]), ("winter", "usual", ["unobservable"])], "reference": [("summer", "usual", None)]}
TIMES = {"lead_in": 30, "start": 600, "minutes": 150}
SEED = 5


def rows(out: Path, name: str) -> list[dict]:
    return [json.loads(x) for x in (out / "recordings" / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()][1:]


class Design(unittest.TestCase):
    def test_graded_design_is_balanced_and_complete(self):
        groups = generate.design(1, "graded", generate.FULL)
        graded = [g for g in groups if g["split"] == "graded"]
        reference = [g for g in groups if g["split"] == "reference"]
        self.assertEqual(14, len(graded))
        self.assertEqual({8}, {len(g["cases"]) for g in graded})
        for season in ("winter", "summer", "shoulder"):
            self.assertGreaterEqual(sum(g["base"]["season"] == season and g["base"]["condition"] == "usual" for g in graded), 4)
            self.assertGreaterEqual(sum(g["base"]["season"] == season for g in reference), 5)
        self.assertLessEqual({"low load", "early start"}, {g["base"]["condition"] for g in graded})
        days = [g["base"]["day"] for g in groups]
        self.assertEqual(len(days), len(set(days)))
        kinds = [c["kind"] for g in graded for c in g["cases"] if c["kind"] != "healthy twin"]
        self.assertEqual(generate.QUOTA, {k: kinds.count(k) for k in generate.QUOTA})
        for g in graded:
            self.assertEqual(len(g["cases"]), len({c["kind"] for c in g["cases"]}))

    def test_seed_fixes_the_design(self):
        self.assertEqual(generate.design(3, "graded", generate.FULL), generate.design(3, "graded", generate.FULL))
        self.assertNotEqual(generate.design(3, "graded", generate.FULL), generate.design(4, "graded", generate.FULL))


@unittest.skipUnless(os.environ.get("ENERGYPLUS_DIR"), "needs EnergyPlus")
class Made(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="bench-")
        cls.addClassCleanup(folder.cleanup)
        # The worker processes look for "generate" by name, and examples/two_zone has one too. Another test may have put that folder first.
        cls.enterClassContext(mock.patch.object(sys, "path", [str(Path(generate.__file__).parent), *sys.path]))
        cls.out, cls.again = Path(folder.name) / "a", Path(folder.name) / "b"
        cls.index = generate.generate(cls.out, "development", SEED, 3, TIMES, PLAN, say=lambda *a, **k: None)
        generate.generate(cls.again, "development", SEED, 2, TIMES, PLAN, say=lambda *a, **k: None)
        cls.labels = json.loads((cls.out / "sealed" / "labels.json").read_text(encoding="utf-8"))

    def files(self, out: Path) -> dict[str, bytes]:
        return {str(p.relative_to(out)): p.read_bytes() for p in sorted(out.rglob("*")) if p.is_file()}

    def case(self, kind: str) -> tuple[str, dict]:
        return next((n, v) for n, v in self.labels.items() if v["kind"] == kind)

    def test_same_seed_gives_the_same_files(self):
        self.assertEqual(self.files(self.out), self.files(self.again))

    def test_a_stopped_run_goes_on(self):
        before = self.files(self.again)
        name, label = self.case("unobservable")
        (self.again / "recordings" / f"{name}.jsonl").unlink()
        (self.again / "sealed" / "parts" / f"{label['base']}.json").unlink()
        generate.generate(self.again, "development", None, 1, TIMES, PLAN, say=lambda *a, **k: None)
        self.assertEqual(before, self.files(self.again))

    def test_nothing_outside_sealed_names_the_case(self):
        words = {"healthy", "fault", "bias", "drift", "stuck", "restriction", "loss", "unobservable", "ambiguous", "twin\"", "nuisance", "two faults", "dropout", "deadband"}
        for name, data in self.files(self.out).items():
            if name.startswith("sealed"):
                continue
            text = data.decode("utf-8").casefold().replace("twin-telemetry", "").replace("twin-benchmark", "").replace('"twin":', "")
            for word in words:
                self.assertNotIn(word, text + name.casefold(), name)
        for day in self.index["days"]:
            self.assertEqual({"name", "day", "split"}, set(day))
            self.assertRegex(day["name"], "^[0-9a-f]{16}$")
            head = json.loads((self.out / "recordings" / f"{day['name']}.jsonl").read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(day["name"], head["title"])
        self.assertEqual(len(self.index["days"]), len(list((self.out / "recordings").iterdir())))

    def test_the_twin_has_the_same_weather_commands_and_noise(self):
        kept = set(generate.WEATHER_POINTS) | {n for n, p in generate.synthetic.POINTS.items() if p[0] == "command"}
        for name, label in self.labels.items():
            if not label["faults"]:
                continue
            mine, twin = rows(self.out, name), rows(self.out, label["twin"])
            self.assertEqual([r for r in mine if r["point"] in kept], [r for r in twin if r["point"] in kept], label["kind"])

    def test_an_unobservable_fault_leaves_the_recording_as_it_was(self):
        name, label = self.case("unobservable")
        self.assertFalse(label["observable"])
        self.assertIn("no fault", label["causes_not_told_apart"])
        self.assertEqual(rows(self.out, label["twin"]), rows(self.out, name))

    def test_labels_of_a_sensor_bias(self):
        name, label = self.case("zone sensor bias")
        fault = label["faults"][0]
        point = f"Z{fault['zone']}-T"
        self.assertEqual("telemetry", fault["where"])
        if abs(fault["size"]) >= 0.5:
            self.assertEqual([point], label["affected"])
            self.assertGreaterEqual(dt.datetime.fromisoformat(fault["first_observable"][point]), dt.datetime.fromisoformat(fault["onset"]))
        self.assertEqual(2, len(self.case("two faults")[1]["faults"]))

    def test_the_index_holds_the_hashes_of_the_sealed_files(self):
        for name, value in self.index["sealed_sha256"].items():
            self.assertEqual(value, hashlib.sha256((self.out / "sealed" / name).read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()
