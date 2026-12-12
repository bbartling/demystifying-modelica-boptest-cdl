"""The Lesson 04 published figures use the envelope UA and C and match the README."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "labs" / "tutorial04"))
import plot_figures  # noqa: E402


class Lesson04FigureTests(unittest.TestCase):
    def test_closed_loop_matches_readme(self):
        ua, c = plot_figures.house_ua_c()
        metrics = plot_figures.reference_metrics(ua, c)
        plot_figures.assert_reference(ua, c, metrics)
        self.assertAlmostEqual(metrics["mild"]["duty"], 0.487, places=3)
        self.assertEqual(metrics["mild"]["cycles"], 11)
        self.assertEqual(metrics["cold"]["cycles"], 2)

    def test_open_loop_switches_at_the_four_times(self):
        times, temps, commands = plot_figures.open_loop_schedule()
        changes = []
        previous = commands[0]
        for t, command in zip(times, commands):
            if command != previous:
                changes.append(t)
                previous = command
        self.assertEqual(changes, [60.0, 180.0, 360.0, 480.0])
        self.assertAlmostEqual(temps[30], 21.0)
        self.assertEqual(commands[30], 0.0)
        self.assertEqual(commands[90], 1.0)


if __name__ == "__main__":
    unittest.main()
