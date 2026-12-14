"""Teaching checks without requiring a Modelica compiler or a local FMU."""
from __future__ import annotations

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

LABS = Path(__file__).resolve().parents[1] / "labs"
sys.path.insert(0, str(LABS / "tutorial02"))
sys.path.insert(0, str(LABS / "tutorial04"))
import compare_fmu  # noqa: E402
import try_fmu  # noqa: E402
from run_cosim import PythonHysteresisController  # noqa: E402


class FmuLabTests(unittest.TestCase):
    def test_custom_points_keep_previous_call_at_equality(self):
        with redirect_stdout(io.StringIO()):
            calls = try_fmu.exercise(PythonHysteresisController(),
                                     [(21, 24, 20), (21, 24, 21.5), (21, 24, 21.6)])
        self.assertEqual(calls, [(True, False), (True, False), (False, False)])

    def test_bench_rejects_a_controller_that_loses_memory(self):
        class Forgetful:
            def advance(self, *sample):
                return PythonHysteresisController().advance(*sample)

        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(RuntimeError, "Step 3"):
            try_fmu.exercise(Forgetful())

    def test_two_rooms_detects_shared_state(self):
        first = PythonHysteresisController()
        with redirect_stdout(io.StringIO()):
            try_fmu.two_rooms(first, PythonHysteresisController())
            with self.assertRaisesRegex(RuntimeError, "independent"):
                try_fmu.two_rooms(first, first)

    def test_invalid_points_fail_before_loading_an_fmu(self):
        for inputs in (["22", "21", "20"], ["21", "24", "nan"]):
            with patch.object(try_fmu, "make_controller") as factory, redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    try_fmu.main(["--point", *inputs])
                factory.assert_not_called()

    def test_comparison_rejects_javascript_with_incorrect_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            hook = Path(tmp) / "wrong.js"
            hook.write_text("module.exports = {resetHvac() {}, "
                            "stepHvac() {return {heating:false, cooling:false}}}", encoding="utf-8")
            with patch.object(compare_fmu, "FMU_PATH", Path(tmp) / "test.fmu"), \
                    patch.object(compare_fmu, "make_controller",
                                 return_value=(PythonHysteresisController(), "test")), \
                    redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(SystemExit, "Step 2"):
                    compare_fmu.compare_hook(hook)


if __name__ == "__main__":
    unittest.main()
