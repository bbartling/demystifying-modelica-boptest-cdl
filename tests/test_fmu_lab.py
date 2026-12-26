"""Teaching checks without requiring a Modelica compiler or a local FMU."""
from __future__ import annotations

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import LABS  # noqa: E402
sys.path.insert(0, str(LABS / "tutorial02"))
sys.path.insert(0, str(LABS / "tutorial04"))
import compare_fmu  # noqa: E402
import try_fmu  # noqa: E402
from run_cosim import PythonHysteresisController, check_fmu_hysteresis  # noqa: E402


class FmuLabTests(unittest.TestCase):
    def test_wider_band_still_exercises_both_calls_and_memory(self):
        with patch.object(try_fmu, "U_HIGH", 1.0), redirect_stdout(io.StringIO()):
            calls = try_fmu.exercise(PythonHysteresisController(half_band=1.0))
            self.assertEqual(calls[1:3], [(True, False)] * 2)
            self.assertEqual(calls[4:6], [(False, True)] * 2)
            try_fmu.two_rooms(PythonHysteresisController(1), PythonHysteresisController(1))

    def test_reject_stale_fmu_parameters_before_running(self):
        params = [SimpleNamespace(causality="parameter", name=f"{block}.{key}", start=value)
                  for block in ("hysHea", "hysCoo")
                  for key, value in (("uLow", "-1"), ("uHigh", "1"), ("pre_y_start", "false"))]
        check_fmu_hysteresis(params, 1)
        for index, value in ((0, "-0.5"), (4, "0.5"), (5, "true")):
            with patch.object(params[index], "start", value), self.assertRaisesRegex(RuntimeError, "Rebuild"):
                check_fmu_hysteresis(params, 1)
        with self.assertRaisesRegex(RuntimeError, "hysCoo.pre_y_start"):
            check_fmu_hysteresis(params[:-1], 1)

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
