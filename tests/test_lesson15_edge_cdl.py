"""Edge CDL schedule logic (no EnergyPlus / OMC required for most tests)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

LESSON = Path(__file__).resolve().parents[1] / "demystifying-modelica-boptest-cdl" / "labs" / "tutorial15"
sys.path.insert(0, str(LESSON))


class Lesson15EdgeCdlTests(unittest.TestCase):
    def test_cdl_edge_turns_off_when_zone_hot(self) -> None:
        from cdl_edge import EdgeMemory, step  # noqa: WPS433

        heat_sp = 21.0 + 273.15
        cool_sp = 24.0 + 273.15
        mem = EdgeMemory()
        uh0, uc0 = step(mem, heat_sp_k=heat_sp, cool_sp_k=cool_sp, zone_k=heat_sp - 1.0)
        uh1, uc1 = step(mem, heat_sp_k=heat_sp, cool_sp_k=cool_sp, zone_k=heat_sp + 3.0)
        self.assertTrue(uh0)
        self.assertTrue(uc1 or not uh1)
        self.assertFalse(uh1 and uc1)

    def test_modelica_simulation_binary_resolves_platform_name(self) -> None:
        import os
        from unittest import mock

        from omc_util import modelica_simulation_binary  # noqa: WPS433

        work = LESSON / "build" / "binary_name_test"
        work.mkdir(parents=True, exist_ok=True)
        posix = work / "LittleHouse.Stage06_CosimStep"
        posix.write_text("", encoding="utf-8")
        with mock.patch.object(os, "name", "posix"):
            path = modelica_simulation_binary(work, "LittleHouse.Stage06_CosimStep")
        self.assertEqual(path.name, "LittleHouse.Stage06_CosimStep")
        win_exe = work / "LittleHouse.Stage06_CosimStep.exe"
        win_exe.write_text("", encoding="utf-8")
        with mock.patch.object(os, "name", "nt"):
            path = modelica_simulation_binary(work, "LittleHouse.Stage06_CosimStep")
        self.assertEqual(path.name, "LittleHouse.Stage06_CosimStep.exe")


if __name__ == "__main__":
    unittest.main()