"""Fast regressions for calibration trial selection (no EnergyPlus required)."""
import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import LABS  # noqa: E402

TUTORIAL00 = LABS / "tutorial00"
sys.path.insert(0, str(TUTORIAL00))
from selection import best_pass_then_score  # noqa: E402


class BestPassThenScoreTests(unittest.TestCase):
    def test_feasible_trial_wins_over_lower_score_failure(self):
        trials = pd.DataFrame({
            "score": [2.0, 8.0, 10.0],
            "meets_gl14_monthly": [False, True, True],
        }, index=["lower-score-fail", "first-pass", "second-pass"])

        self.assertEqual(best_pass_then_score(trials), "first-pass")

    def test_lowest_score_is_fallback_when_no_trial_passes(self):
        trials = pd.DataFrame({
            "score": [2.0, 8.0],
            "meets_gl14_monthly": [False, False],
        }, index=["lowest", "higher"])

        self.assertEqual(best_pass_then_score(trials), "lowest")


if __name__ == "__main__":
    unittest.main()
