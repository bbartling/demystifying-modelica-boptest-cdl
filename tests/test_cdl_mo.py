"""Parse hysteresis from HeatingThermostat.mo."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

MO = LABS / "tutorial02" / "models" / "HeatingThermostat.mo"
sys.path.insert(0, str(MO.parents[1]))
from cdl_mo import hysteresis_params


class CdlMoTests(unittest.TestCase):
    def test_default_band(self):
        low, high = hysteresis_params(MO)
        self.assertEqual((low, high), (-0.5, 0.5))

    def test_band_exercise_checks_both_instances_and_initial_state(self):
        original = MO.read_text(encoding="utf-8")
        narrow = "uLow=-0.5, uHigh=0.5"
        wide = "uLow=-1, uHigh=1"
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "example.mo"
            model.write_text(original.replace(narrow, wide), encoding="utf-8")
            self.assertEqual(hysteresis_params(model), (-1, 1))
            for invalid in (
                original.replace(narrow, wide, 1),
                original.replace("uLow=-0.5", "uLow=-1"),
                original.replace("pre_y_start=false", "pre_y_start=true"),
            ):
                model.write_text(invalid, encoding="utf-8")
                with self.assertRaises(ValueError):
                    hysteresis_params(model)


if __name__ == "__main__":
    unittest.main()
