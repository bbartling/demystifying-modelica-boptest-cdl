"""The outlet of a reheat coil without a limit: the cause of the largest forecast error, kept as a regression."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path[:0] = [str(APP), str(APP / "examples" / "forecast")]
import reheat_start as study  # noqa: E402


@unittest.skipUnless(os.environ.get("ENERGYPLUS_DIR"), "needs EnergyPlus")
class ReheatStartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from twin_server.eplus_adapter import EnergyPlusAdapter
        cls.found = study.study(EnergyPlusAdapter())

    def test_the_error_is_one_of_timing_and_no_error_of_a_node(self):
        v = self.found["as it is"]
        i = v["worst"]
        ours, theirs = v["ours"][i], v["theirs"][i]
        self.assertGreater(v["largest"], 70)
        self.assertGreater(v["hottest"], 140)
        self.assertGreater(ours[study.POWER], 2000)
        self.assertEqual(theirs[study.POWER], 0)  # one coil is on and the other is off
        self.assertGreater(v["theirs"][i - 1][study.POWER], 2000)  # a minute before both were on
        self.assertGreater(ours[study.FLOW], study.airside.LOW_FLOW)
        self.assertLess(v["balance"], 15)  # the heat is where it should be
        self.assertLess(abs(ours[study.T] - theirs[study.T]), 0.3)  # and the zones hardly differ
        self.assertGreater(v["last_largest"], v["largest"])  # "nothing changes" is no better

    def test_with_a_limit_the_outlet_stays_below_it(self):
        v = self.found["with a limit"]
        self.assertLessEqual(v["hottest"], study.LIMIT_C + 0.05)
        self.assertLess(v["largest"], study.LIMIT_C - 12)

    def test_the_model_check_names_the_missing_limit(self):
        from twin_server import validate
        text = study.synthetic.MODEL.read_text(encoding="utf-8")
        found = lambda idf: [f["message"].split("'")[1] for f in validate.check(idf, Path(os.environ["ENERGYPLUS_DIR"]))["findings"] if f["code"] == "no-reheat-limit"]
        self.assertEqual(found(text), ["Zone A VAV Reheat", "Zone B VAV Reheat"])
        self.assertEqual(found(study.limited(text)), [])


if __name__ == "__main__":
    unittest.main()
