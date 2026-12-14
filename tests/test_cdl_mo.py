"""Parse hysteresis from HeatingThermostat.mo."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MO = ROOT / "labs" / "tutorial02" / "models" / "HeatingThermostat.mo"


class CdlMoTests(unittest.TestCase):
    def test_default_band(self):
        import sys

        sys.path.insert(0, str(ROOT / "labs" / "tutorial02"))
        from cdl_mo import hysteresis_params  # noqa: WPS433

        low, high = hysteresis_params(MO)
        self.assertEqual((low, high), (-0.5, 0.5))


if __name__ == "__main__":
    unittest.main()