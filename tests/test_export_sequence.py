"""export_sequence.py self-check tracks hysteresis in HeatingThermostat.mo."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

T02 = LABS / "tutorial02"
MO = T02 / "models" / "HeatingThermostat.mo"
_DEFAULT = "uLow=-0.5, uHigh=0.5"
_WIDE = "uLow=-1, uHigh=1"


class ExportSequenceTests(unittest.TestCase):
    def check_export(self, model, width):
        # Running tests must not alter the source timestamp, FMU or lesson results.
        with tempfile.TemporaryDirectory() as tmp:
            lab = Path(tmp) / "tutorial02"
            (lab / "models").mkdir(parents=True)
            for script in ("export_sequence.py", "house_setpoint.py", "cdl_mo.py"):
                shutil.copyfile(T02 / script, lab / script)
            shutil.copyfile(T02.parent / "house.json", lab.parent / "house.json")
            (lab / "models" / MO.name).write_text(model, encoding="utf-8")
            subprocess.run([sys.executable, "export_sequence.py"], cwd=lab, check=True)
            data = json.loads((lab / "results" / "sequence.json").read_text(encoding="utf-8"))
            bounds = [(b["uLow_K"], b["uHigh_K"]) for b in data["blocks"] if "uHigh_K" in b]
            self.assertEqual(bounds, [(-width, width)] * 2)

    def test_self_check_with_default_band(self):
        self.check_export(MO.read_text(encoding="utf-8"), 0.5)

    def test_self_check_after_plus_minus_one_band_edit(self):
        self.check_export(MO.read_text(encoding="utf-8").replace(_DEFAULT, _WIDE), 1.0)


if __name__ == "__main__":
    unittest.main()
