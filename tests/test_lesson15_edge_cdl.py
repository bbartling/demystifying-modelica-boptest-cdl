"""Edge CDL schedule logic (no EnergyPlus / OMC required for most tests)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

LESSON = Path(__file__).resolve().parents[1] / "demystifying-modelica-boptest-cdl" / "labs" / "tutorial15"
sys.path.insert(0, str(LESSON))


class Lesson15EdgeCdlTests(unittest.TestCase):
    def test_cdl_edge_modulating_heat_then_cool(self) -> None:
        from cdl_edge import EdgeMemory, fractions_to_calls, step  # noqa: WPS433

        heat_sp = 21.0 + 273.15
        cool_sp = 24.0 + 273.15
        mem = EdgeMemory()
        h0, c0 = step(mem, heat_sp_k=heat_sp, cool_sp_k=cool_sp, zone_k=heat_sp - 2.0)
        h1, c1 = step(mem, heat_sp_k=heat_sp, cool_sp_k=cool_sp, zone_k=cool_sp + 2.0)
        self.assertGreater(h0, 0.1)
        self.assertEqual(c0, 0.0)
        self.assertGreater(c1, 0.1)
        self.assertEqual(h1, 0.0)
        uh, uc = fractions_to_calls(h1, c1)
        self.assertFalse(uh and uc)

    def test_modelica_simulation_binary_resolves_platform_name(self) -> None:
        import os
        from unittest import mock

        from omc_util import modelica_simulation_binary  # noqa: WPS433

        work = LESSON / "build" / "binary_name_test"
        work.mkdir(parents=True, exist_ok=True)
        posix = work / "LittleHouse.Stage06_EdgeFMU"
        posix.write_text("", encoding="utf-8")
        with mock.patch.object(os, "name", "posix"):
            path = modelica_simulation_binary(work, "LittleHouse.Stage06_EdgeFMU")
        self.assertEqual(path.name, "LittleHouse.Stage06_EdgeFMU")
        win_exe = work / "LittleHouse.Stage06_EdgeFMU.exe"
        win_exe.write_text("", encoding="utf-8")
        with mock.patch.object(os, "name", "nt"):
            path = modelica_simulation_binary(work, "LittleHouse.Stage06_EdgeFMU")
        self.assertEqual(path.name, "LittleHouse.Stage06_EdgeFMU.exe")

    def test_edge_driver_has_no_init_file_restart(self) -> None:
        text = (LESSON / "edge_fmu_loop.py").read_text(encoding="utf-8")
        body = text.split('"""', 2)[-1] if text.count('"""') >= 2 else text
        self.assertNotIn("-iif=", body)
        self.assertNotIn("init_mat", body)
        self.assertNotIn("run_cosim_step", body)


if __name__ == "__main__":
    unittest.main()