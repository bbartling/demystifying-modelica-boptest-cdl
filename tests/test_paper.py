"""The Typst course paper compiles cleanly when the typst package is installed."""
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PaperTests(unittest.TestCase):
    def test_source_and_committed_pdf_exist(self):
        self.assertTrue((ROOT / "paper" / "main.typ").is_file())
        self.assertTrue((ROOT / "paper" / "demystifying-modelica-boptest-cdl.pdf").is_file())
        self.assertIn("paper/demystifying-modelica-boptest-cdl.pdf", (ROOT / "README.md").read_text(encoding="utf-8"))

    def test_no_masked_text_was_saved(self):
        mask = "[" + "REDACTED" + "]"
        for name in ("README.md", "paper/main.typ"):
            self.assertNotIn(mask, (ROOT / name).read_text(encoding="utf-8"), name)

    @unittest.skipUnless(importlib.util.find_spec("typst"), "typst not installed")
    def test_paper_compiles_without_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            done = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_paper.py"), "--output", str(Path(tmp) / "paper.pdf")],
                                  capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("PASS", done.stdout)
        self.assertNotIn("WARNING", done.stdout)


if __name__ == "__main__":
    unittest.main()
