"""Lesson 9 virtual commissioning runner."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Tutorial09RunnerTests(unittest.TestCase):
    def test_run_all_passes_or_skips_cleanly(self):
        completed = subprocess.run(
            [sys.executable, str(ROOT / "labs" / "tutorial09" / "run_all.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        output = completed.stdout + completed.stderr
        self.assertEqual(completed.returncode, 0, output)
        self.assertTrue("PASS: Lesson 9 complete" in output or "SKIP" in output, output)

    def test_lesson_files_present(self):
        for name in ("blast.py", "normal_hook.js", "models/BlastTest.mo"):
            self.assertTrue((ROOT / "labs" / "tutorial09" / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
