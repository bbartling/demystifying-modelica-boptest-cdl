"""Lesson 01 must not silently use a failed Lesson 00 calibration."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

sys.path.insert(0, str(LABS / "tutorial01"))
import house_parameters  # noqa: E402


class CalibratedParameterHandoffTests(unittest.TestCase):
    def test_failed_calibration_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "best_model.json"
            path.write_text(json.dumps({"gl14_pass": False, "infiltration_ach": 0.5,
                                        "lighting_w_per_m2": 9.0}), encoding="utf-8")
            with patch.object(house_parameters, "BEST_MODEL_JSON", path):
                with self.assertRaisesRegex(ValueError, "does not record a passing"):
                    house_parameters.load_house_parameters()


if __name__ == "__main__":
    unittest.main()
