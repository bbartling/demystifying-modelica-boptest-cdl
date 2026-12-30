"""How long EnergyPlus may take to start. A pipe without an engine stands in for it."""
import os
import sys
import time
import unittest
from multiprocessing import Pipe
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))
from twin_server import eplus_adapter as ea  # noqa: E402


class StartLimitTests(unittest.TestCase):
    def state(self):
        ours, theirs = Pipe()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        return SimpleNamespace(data={"conn": ours, "process": SimpleNamespace(is_alive=lambda: True, exitcode=3, join=lambda *_: None)}), theirs

    def test_a_large_building_has_ten_minutes_and_a_setting_can_change_that(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("TWIN_START_LIMIT_S", None)
            self.assertEqual(ea.start_limit(), 600)
            os.environ["TWIN_START_LIMIT_S"] = "900"
            self.assertEqual(ea.start_limit(), 900)
            for wrong in ("0", "-5", "nan", "inf", "soon"):
                os.environ["TWIN_START_LIMIT_S"] = wrong
                with self.subTest(wrong), self.assertRaisesRegex(ValueError, "TWIN_START_LIMIT_S"):
                    ea.start_limit()

    def test_the_message_names_the_time_and_the_setting(self):
        state, _ = self.state()
        with self.assertRaisesRegex(RuntimeError, r"did not answer within 0\.1 s.*TWIN_START_LIMIT_S"):
            ea.EnergyPlusAdapter._receive(state, 0.1, None, starting=True)
        with self.assertRaises(RuntimeError) as caught:
            ea.EnergyPlusAdapter._receive(state, 0.1)
        self.assertNotIn("TWIN_START_LIMIT_S", str(caught.exception))

    def test_a_crash_is_seen_at_once_whatever_the_limit(self):
        state, theirs = self.state()
        theirs.close()
        began = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "crashed"):
            ea.EnergyPlusAdapter._receive(state, 600, None, starting=True)
        self.assertLess(time.monotonic() - began, 2)


if __name__ == "__main__":
    unittest.main()
