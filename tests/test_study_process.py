"""A simulation runs in a process of its own. What is said when that process does not answer. No EnergyPlus needed."""
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401

APP = Path(__file__).resolve().parents[1] / "energyplus-twin"
sys.path.insert(0, str(APP))
from twin_server import study  # noqa: E402

HOUSE = (APP / "model" / "house.idf").read_text(encoding="utf-8")


def dies(*_):
    os._exit(9)


def hangs(*_):
    time.sleep(60)


class ProcessTests(unittest.TestCase):
    def reason(self, engine, **options) -> str:
        with mock.patch.object(study, "_engine", engine), self.assertRaises(RuntimeError) as caught:
            study.simulate(HOUSE, b"", Path("."), **options)
        return str(caught.exception)

    def test_a_process_that_was_killed_is_not_called_slow(self):
        began = time.perf_counter()
        said = self.reason(dies)
        self.assertIn("exit code 9", said)
        self.assertNotIn("longer", said)
        self.assertLess(time.perf_counter() - began, 30)

    def test_a_process_that_takes_too_long_is_named_with_its_limit(self):
        self.assertIn("longer than 1 s", self.reason(hangs, timeout=1))

    def test_a_cancelled_simulation_says_so(self):
        stop = threading.Event()
        stop.set()
        self.assertEqual(self.reason(hangs, stop=stop), "the simulation was cancelled")

    def test_what_a_killed_program_leaves_behind_is_inside_the_folder_of_this_test_process(self):
        self.assertEqual(Path(tempfile.gettempdir()), Path(os.environ["TWIN_MODEL_DB"]).parent)
        self.assertEqual({os.environ[n] for n in ("TMPDIR", "TEMP", "TMP")}, {tempfile.gettempdir()})


if __name__ == "__main__":
    unittest.main()
