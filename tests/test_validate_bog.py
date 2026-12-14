"""validate_bog.py on fallback .bog."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
T04 = ROOT / "labs" / "tutorial04"
GRAPH = T04 / "results" / "HeatingThermostat.graph.jsonl"


class ValidateBogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        gp = T04 / "graph_pipeline"
        if not GRAPH.is_file():
            subprocess.run([sys.executable, str(gp / "run_all.py")], cwd=gp, check=True)
        subprocess.run(
            [sys.executable, str(T04 / "generate_bog.py"), "--graph", str(GRAPH)],
            cwd=T04,
            check=True,
        )
        (T04 / "results" / "bog_source.txt").write_text("fallback\n", encoding="utf-8")

    def test_fallback_validates(self):
        completed = subprocess.run(
            [sys.executable, str(T04 / "validate_bog.py")],
            cwd=T04,
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("control:Link", completed.stdout)


if __name__ == "__main__":
    unittest.main()