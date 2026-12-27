import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP as EPLUS_APP, COURSE, LABS

sys.path.insert(0, str(EPLUS_APP))
from twin_server.weather_label import friendly_weather_location, from_epw_header  # noqa: E402


class WeatherLabelTests(unittest.TestCase):
    def test_chicago_ohare_epw_header(self):
        line = "LOCATION,Chicago Ohare Intl Ap,IL,USA,TMY3,725300,41.98,-87.92,-6.0,201.0"
        self.assertEqual(from_epw_header(line), "Chicago O'Hare, IL")

    def test_friendly_shortens_intl_ap(self):
        self.assertEqual(friendly_weather_location("Chicago Ohare Intl Ap", "IL", "USA"), "Chicago O'Hare, IL")
