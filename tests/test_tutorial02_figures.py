"""Lesson 2 open-loop figure schedule matches the CDL deadband bench test."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

sys.path.insert(0, str(LABS / "tutorial02"))
import plot_figures  # noqa: E402


class Lesson02FigureTests(unittest.TestCase):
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
