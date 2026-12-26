"""Lesson 8 functional performance testing & Normal Framework hook runner."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS



class Tutorial08RunnerTests(unittest.TestCase):
    def test_run_all_passes_or_skips_cleanly(self):
        completed = subprocess.run(
            [sys.executable, str(LABS / "tutorial08" / "run_all.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        output = completed.stdout + completed.stderr
        self.assertEqual(completed.returncode, 0, output)
        self.assertTrue("PASS: Lesson 8 complete" in output or "SKIP" in output, output)

    def test_lesson_files_present_and_nf_hook_synced(self):
        t8 = LABS / "tutorial08"
        for name in (
            "blast.py",
            "normal_hook.js",
            "models/BlastTest.mo",
            "nf_app/app.json",
            "nf_app/hooks/fpt_blast.js",
            "nf_app/deploy_nf.py",
        ):
            self.assertTrue((t8 / name).is_file(), name)
        self.assertEqual(
            (t8 / "normal_hook.js").read_text(encoding="utf-8"),
            (t8 / "nf_app" / "hooks" / "fpt_blast.js").read_text(encoding="utf-8"),
            "normal_hook.js and nf_app/hooks/fpt_blast.js should stay identical",
        )


if __name__ == "__main__":
    unittest.main()
