"""export_sequence.py self-check tracks hysteresis in HeatingThermostat.mo."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
T02 = ROOT / "labs" / "tutorial02"
MO = T02 / "models" / "HeatingThermostat.mo"
_DEFAULT = "uLow=-0.5, uHigh=0.5"
_WIDE = "uLow=-1, uHigh=1"


class ExportSequenceTests(unittest.TestCase):
    def test_self_check_with_default_band(self):
        subprocess.run(
            [sys.executable, str(T02 / "export_sequence.py")],
            cwd=T02,
            check=True,
        )

    def test_self_check_after_plus_minus_one_band_edit(self):
        text = MO.read_text(encoding="utf-8")
        if _DEFAULT not in text:
            self.skipTest("tracked .mo is not at default band")
        wide = text.replace(_DEFAULT, _WIDE)
        MO.write_text(wide, encoding="utf-8", newline="\n")
        try:
            subprocess.run(
                [sys.executable, str(T02 / "export_sequence.py")],
                cwd=T02,
                check=True,
            )
        finally:
            MO.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    unittest.main()