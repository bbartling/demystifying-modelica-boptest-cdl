"""Lesson 12: the offline replay reports bad data as bad data and never turns a residual into a capacity claim."""
from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

LAB = LABS / "tutorial12"
sys.path.insert(0, str(LAB))
import replay  # noqa: E402

TRUTH = json.loads((LAB / "data" / "synthetic_truth.json").read_text(encoding="utf-8"))


class FieldReplayTests(unittest.TestCase):
    def setUp(self):
        self.manifest, self.log, self.twin = replay.load_manifest(), replay.load(replay.FIELD), replay.load(replay.TWIN)

    def compare(self, log=None, twin=None, manifest=None):
        return replay.compare(log or self.log, twin or self.twin, manifest or self.manifest)

    def after_start(self, result):
        return [w for w in result["windows"] if w["start_h"] >= self.manifest["periods_h"]["storage_unknown"][1]]

    # --- data ---
    def test_record_is_labelled_synthetic_and_anonymous(self):
        self.assertIn("no building and no client data", self.manifest["origin"])
        self.assertTrue(self.manifest["record_id"].startswith("SITE-A/"))
        self.assertEqual((self.log["t_h"][0], len(self.log["t_h"])), (0.0, 384))
        self.assertLessEqual(set(self.log) | set(self.twin) - {"t_h"}, set(self.manifest["columns"]) | {"t_h"})

    def test_replay_has_no_network_code(self):
        for name in ("replay.py", "run_all.py"):
            tree = ast.parse((LAB / name).read_text(encoding="utf-8"))
            used = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
            used |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
            self.assertFalse(used & {"socket", "urllib", "urllib.request", "http.client", "requests", "boptest_client"}, name)

    def test_empty_cell_is_missing_not_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.csv"
            path.write_text("t_h,heat_w\n0,5\n0.25,\n", encoding="utf-8")
            self.assertTrue(np.isnan(replay.load(path)["heat_w"][1]))

    # --- control replay ---
    def test_design_routes_agree_and_overrides_are_counted_apart(self):
        c = replay.control_replay(self.log)
        self.assertTrue(c["routes_agree"]["Python port"])
        if shutil.which("node"):
            self.assertTrue(c["routes_agree"]["generated JavaScript"])
        self.assertGreater(c["differ"], 0)  # the stand-in BAS uses a narrower band on purpose
        differs = c["design"] != (self.log["bas_heat_call"] > 0)
        self.assertEqual(c["differ"] + c["differ_during_override"], int(differs.sum()))
        self.assertEqual(c["override"], 28)

    def test_control_replay_refuses_a_gap(self):
        self.log["zone_c"][50] = np.nan
        with self.assertRaises(ValueError):
            replay.control_replay(self.log)

    def test_fmu_calls_reproduce(self):
        try:
            import fmpy  # noqa: F401
            from run_cosim import FMU_PATH
        except ImportError:
            self.skipTest("FMPy not installed")
        if not FMU_PATH.is_file():
            self.skipTest("exported FMU is not on this machine")
        saved = replay.load(replay.FMU_CALLS)
        self.assertEqual(replay.fmu_calls(self.log)[0], [(bool(h), bool(c)) for h, c in zip(saved["heating"], saved["cooling"])])

    # --- plant replay ---
    def test_clean_log_is_usable_and_start_is_excluded(self):
        r = self.compare()
        self.assertTrue(r["usable"])
        self.assertEqual(r["lag"], 0)
        self.assertEqual([w["status"] for w in r["windows"][:3]], ["invalid"] * 3)
        self.assertEqual({x for w in self.after_start(r) for x in w["reasons"]}, set())
        for w in r["windows"]:
            if w["status"] == "no load":
                self.assertIsNone(w["water_balance"])

    def test_clock_shift_is_found_in_both_directions(self):
        r = self.compare(replay.with_fault(self.log, "clock 30 min late"))
        self.assertEqual(r["lag"], 2)
        self.assertFalse(r["usable"])
        self.assertTrue(all(w["status"] == "invalid" for w in r["windows"]))
        self.assertTrue(r["calibration"]["decision"].startswith("not fitted"))
        early = {k: v.copy() for k, v in self.log.items()}
        for c in replay.REQUIRED[1:]:
            early[c][:-3] = self.log[c][3:]
        self.assertEqual(self.compare(early)["lag"], -3)

    def test_missing_flow_only_invalidates_its_windows(self):
        r = self.compare(replay.with_fault(self.log, "flow missing for 6 h"))
        bad = {w["start_h"]: w["reasons"] for w in self.after_start(r) if w["status"] == "invalid"}
        self.assertEqual(bad, {56.0: ["missing flow_kg_s"], 60.0: ["missing flow_kg_s"]})

    def test_supply_sensor_error_is_a_measurement_problem(self):
        r = self.compare(replay.with_fault(self.log, "supply sensor +1 K after hour 48"))
        self.assertFalse(r["usable"])
        reasons = {x for w in self.after_start(r) for x in w["reasons"]}
        self.assertEqual(reasons, {"heat meter and flow x dT disagree"})
        self.assertTrue(all(w["status"] != "invalid" for w in self.after_start(r) if w["start_h"] < 48))

    def test_command_the_twin_cannot_take_is_supervisory_only(self):
        for bad in (45.0, np.nan):
            log = {k: v.copy() for k, v in self.log.items()}
            log["setpoint_c"][100] = bad
            r = self.compare(log)
            self.assertEqual((r["kind"], r["usable"], r["windows"]), ("supervisory only", False, []))

    def test_other_weather_or_other_intervals_do_not_count(self):
        twin = {**self.twin, "outdoor_c": self.twin["outdoor_c"] + 2}
        self.assertIn("weather does not match", self.compare(twin=twin)["windows"][5]["reasons"])
        with self.assertRaises(ValueError):
            self.compare(twin={k: v[:-1] for k, v in self.twin.items()})

    # --- correction and capacity ---
    def test_correction_finds_the_known_offset_on_held_out_data(self):
        c = self.compare()["calibration"]
        self.assertEqual(c["decision"], "proposed for review")
        self.assertEqual(c["prior"], {"zone_offset_k": 0.0, "heat_gain": 1.0})
        self.assertAlmostEqual(c["fitted"]["zone_offset_k"], TRUTH["zone_sensor_offset_k"], delta=0.03)
        self.assertAlmostEqual(c["fitted"]["heat_gain"], TRUTH["heat_meter_gain"], delta=0.03)
        for column in ("zone_c", "heat_w"):
            self.assertLess(c["held_out_rmse"]["fitted"][column], c["held_out_rmse"]["prior"][column])

    def test_correction_at_its_limit_is_rejected(self):
        c = self.compare({**self.log, "zone_c": self.log["zone_c"] - 2})["calibration"]
        self.assertEqual(c["fitted"]["zone_offset_k"], -0.5)
        self.assertEqual(c["decision"], "rejected: keep the prior")

    def test_correction_does_not_use_the_evaluation_period(self):
        log = {k: v.copy() for k, v in self.log.items()}
        log["zone_c"][log["t_h"] >= 48] += 0.4
        c = self.compare(log)["calibration"]
        self.assertEqual(c["fitted"], self.compare()["calibration"]["fitted"])
        self.assertEqual(c["decision"], "rejected: keep the prior")

    def test_capacity_stays_inconclusive(self):
        cases = replay.run()[4]
        self.assertEqual({c["capacity"]["verdict"] for c in cases.values()}, {"inconclusive"})
        full = {**self.manifest, "capacity_evidence": dict.fromkeys(self.manifest["capacity_evidence"], True)}
        self.assertIn("for an engineer to review", self.compare(manifest=full)["capacity"]["verdict"])
        slow = {**self.log, "compressor_pct": self.log["compressor_pct"] * 0.5}
        self.assertEqual(self.compare(slow, manifest=full)["capacity"]["verdict"], "inconclusive")

    # --- published result ---
    @unittest.skipUnless(shutil.which("node"), "Node.js not installed")
    def test_committed_report_is_current(self):
        manifest, _, _, control, cases = replay.run()
        text = replay.report(control, cases, manifest)
        self.assertEqual((LAB / "REPORT.md").read_text(encoding="utf-8"), text)
        self.assertNotIn("degrad", text.lower())

    def test_runner_passes(self):
        done = subprocess.run([sys.executable, str(LAB / "run_all.py")], cwd=LAB, capture_output=True, text=True,
                              timeout=120, env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("PASS: replay finished", done.stdout)


if __name__ == "__main__":
    unittest.main()
