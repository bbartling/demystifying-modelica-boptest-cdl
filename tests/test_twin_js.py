"""Run the Node tests in tests/js (Lesson 10 hook, browser bar and in-page Unity bridge) from unittest."""
import shutil
import subprocess
import unittest
from pathlib import Path

JS = Path(__file__).resolve().parent / "js"


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TwinJavaScriptTests(unittest.TestCase):
    def test_node_suites(self):
        suites = sorted(JS.glob("*.test.js"))
        self.assertTrue(suites)
        for suite in suites:
            with self.subTest(suite=suite.name):
                done = subprocess.run(["node", "--test", "--test-reporter=tap", str(suite)], capture_output=True, text=True, timeout=180)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
