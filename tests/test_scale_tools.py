"""The tools in energyplus-twin/examples/scale: their numbers, their source double and, with EnergyPlus, a short accelerated run."""
import isolated_twin  # noqa: F401

import datetime as dt
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path

from repo_paths import APP as LAB

SCALE = LAB / "examples" / "scale"
sys.path.insert(0, str(LAB))
UTC = dt.timezone.utc


def tool(name):
    spec = importlib.util.spec_from_file_location(f"scale_{name}", SCALE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCALE))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCALE))
    return module


class Numbers(unittest.TestCase):
    def test_percentiles_are_values_that_were_measured(self):
        large = tool("large_models")
        got = large.spread([float(v) for v in range(1, 31)])
        self.assertEqual((got["n"], got["p50"], got["p95"], got["p99"], got["max"]), (30, 15.0, 29.0, 30.0, 30.0))
        self.assertEqual(large.spread([]), {"n": 0})

    def test_slope_is_per_hour(self):
        soak = tool("soak")
        self.assertAlmostEqual(soak.slope_per_hour([(0, 100.0), (60, 101.0), (120, 102.0)]), 60.0)
        self.assertIsNone(soak.slope_per_hour([(0, 100.0)]))

    def test_events_of_a_run_do_not_overlap(self):
        soak = tool("soak")
        for minutes in (10, 30, 120, 2880):
            plan = soak.events(minutes)
            self.assertLessEqual(plan["down"][0] + plan["down"][1], plan["kill"][0], minutes)
            self.assertLess(plan["kill"][0], plan["step"][0], minutes)
            self.assertLess(plan["step"][0], minutes, minutes)
            self.assertEqual(plan["down"][1], 5)
        self.assertEqual(soak.events(3), {})

    def test_memory_of_this_process_is_seen(self):
        soak = tool("soak")
        got = soak.used(os.getpid())
        self.assertGreater(got["mb"], 5)
        self.assertGreaterEqual(got["processes"], 1)
        self.assertGreater(got["handles"], 0)


class Source(unittest.TestCase):
    def setUp(self):
        self.soak = tool("soak")
        self.t0 = dt.datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
        self.now = self.t0
        rows = [{"point": "T", "event": (self.t0 + dt.timedelta(minutes=i)).isoformat(), "receipt": (self.t0 + dt.timedelta(minutes=i, seconds=2)).isoformat(), "value": float(i)} for i in range(10)]
        self.double = self.soak.Double(lambda: self.now, rows)
        self.addCleanup(self.double.close)
        self.source = self.soak.source_for(self.double.url, {"format": "twin-telemetry/v1", "origin": "synthetic", "points": [{"point": "T", "kind": "observation", "unit": "degC"}]})

    def test_readings_come_when_they_have_arrived_and_not_while_the_source_is_down(self):
        self.now = self.t0 + dt.timedelta(minutes=2, seconds=30)
        self.assertEqual([r["value"] for r in self.source.poll(None, 100)["readings"]], [0.0, 1.0, 2.0])
        self.double.down()
        with self.assertRaises(OSError):
            self.source.poll(None, 100)
        self.double.up()
        self.assertEqual(len(self.source.poll(None, 100)["readings"]), 3)

    def test_a_clock_step_moves_the_stamps_of_the_source_only_inside_its_window(self):
        self.double.step(self.t0 + dt.timedelta(minutes=3), self.t0 + dt.timedelta(minutes=5), 90)
        self.now = self.t0 + dt.timedelta(minutes=4, seconds=30)
        page = self.source.poll(None, 100)
        stamps = [dt.datetime.fromisoformat(r["event"]) - self.t0 for r in page["readings"]]
        self.assertEqual([s.total_seconds() for s in stamps], [0, 60, 120, 270, 330])
        self.assertEqual(dt.datetime.fromisoformat(page["source_time"]) - self.now, dt.timedelta(seconds=90))
        self.double.outage(self.now, self.now + dt.timedelta(minutes=1))
        with self.assertRaises(urllib.error.HTTPError):
            self.source.poll(None, 100)


@unittest.skipUnless(os.environ.get("ENERGYPLUS_DIR"), "needs EnergyPlus")
class Accelerated(unittest.TestCase):
    def test_a_short_run_says_simulated_and_elapsed_time_and_verifies_its_chains(self):
        soak = tool("soak")
        with tempfile.TemporaryDirectory(prefix="scale-test-", ignore_cleanup_errors=True) as folder:
            out = Path(folder)
            began = time.perf_counter()
            report = soak.accelerated(out, days=2, minutes_per_day=30, lead_in=60)
            self.assertEqual(report["simulated_s"], 2 * 30 * 60)
            self.assertLessEqual(report["elapsed_s"], time.perf_counter() - began + 1)
            self.assertIn("not real time", report["mode"])
            self.assertTrue(report["inbox_chain"]["ok"], report["inbox_chain"])
            self.assertEqual([c["ok"] for c in report["forecast_chains"]], [True, True])
            self.assertEqual(report["steps_judged"], 60)
            self.assertGreater(report["missed_minutes"], 0)
            self.assertEqual(report["failures"], [])
            lines = [json.loads(x) for x in (out / "progress.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertTrue(all("elapsed_s" in x and "simulated_s" in x for x in lines))


if __name__ == "__main__":
    unittest.main()
