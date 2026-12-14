"""Lesson 8 BOPTEST placeholder runner."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Tutorial08PlaceholderTests(unittest.TestCase):
    def test_run_all_exits_zero_with_skip_message(self):
        completed = subprocess.run(
            [sys.executable, str(ROOT / "labs" / "tutorial08" / "run_all.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("SKIP", completed.stdout)
        self.assertIn("BOPTEST", completed.stdout)


if __name__ == "__main__":
    unittest.main()