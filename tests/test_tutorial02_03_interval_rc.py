"""Regression checks for inherited infiltration and interval-consistent 1R1C logic."""
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "labs" / "tutorial02"))
sys.path.insert(0, str(ROOT / "labs" / "tutorial01"))
from house_rc import HOUSE, interval_rc, sampled_interval_means, envelope  # noqa: E402
from house_parameters import load_house_parameters as shared_parameters  # noqa: E402


class IntervalRcTests(unittest.TestCase):
    def test_first_interval_is_conditioned_and_future_state_is_carried(self):
        times = np.array([0.0, 3600.0, 7200.0])
        outdoor = np.array([-10.0, -5.0, 0.0])
        solar = np.array([0.0, 400.0, 0.0])
        means, states = interval_rc(7200.0, times, outdoor, solar, 20.0, capacitance_value=1.0e6)
        self.assertAlmostEqual(means[0], 20.0, places=12)
        self.assertEqual(len(states), 4)
        self.assertNotAlmostEqual(means[1], 20.0, places=5)
        self.assertNotAlmostEqual(means[2], 20.0, places=5)

    def test_constant_forcing_interval_mean_matches_closed_form(self):
        tau, dt, u, x0 = 5000.0, 900.0, 12.0, 25.0
        factor = tau / dt * (1 - np.exp(-dt / tau))
        expected = u + (x0 - u) * factor
        means, states = interval_rc(tau, [0.0, dt], [u, u], [0.0, 0.0], expected, capacitance_value=1.0)
        self.assertAlmostEqual(means[0], expected, places=12)
        self.assertAlmostEqual(states[1], u + (x0 - u) * np.exp(-dt/tau), places=10)

    def test_sampled_interval_means_integrate_trajectory_and_reject_bad_coverage(self):
        times = np.array([0.0, 0.5, 1.0, 1.5, 2.0])
        values = times * 2.0 + 1.0
        means = sampled_interval_means(times, values, [0.0, 1.0], 1.0)
        np.testing.assert_allclose(means, [2.0, 4.0], atol=1e-12)
        with self.assertRaises(ValueError):
            sampled_interval_means(times[:-1], values[:-1], [1.5], 1.0)
        with self.assertRaises(ValueError):
            sampled_interval_means([0.0, 1.0], [1.0, np.nan], [0.0], 1.0)

    def test_lesson02_ua_uses_same_winning_or_default_infiltration_as_energyplus(self):
        shared_house, _metadata = shared_parameters()
        rows, _attic = envelope()
        actual_infiltration_ua = next(row[3] for row in rows if row[0] == "Infiltration")
        volume = HOUSE["length_m"] * HOUSE["width_m"] * HOUSE["height_m"]
        expected = 1.2 * 1005.0 * volume * shared_house["infiltration_ach"] / 3600.0
        self.assertAlmostEqual(actual_infiltration_ua, expected, places=10)


if __name__ == "__main__":
    unittest.main()
