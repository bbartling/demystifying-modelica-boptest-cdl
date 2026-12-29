"""The folder of the package that somebody means to install keeps its app, hook, settings and page, whatever else is packaged or tested."""
import contextlib
import hashlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
from repo_paths import APP, LABS  # noqa: E402

sys.path.insert(0, str(LABS / "tutorial10"))
import deploy_nf  # noqa: E402


@unittest.skipUnless(shutil.which("node") or not deploy_nf.twin_viewer_dist_stale(), "the viewer is not built and node is not installed")
class PackageFolderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for name, value in (("OUT", self.root / "nf_app"), ("LEGACY_OUT", self.root / "nf_app_legacy")):
            patch = mock.patch.object(deploy_nf, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def run_main(self, *args):
        with mock.patch.object(sys, "argv", ["deploy_nf.py", *args]), contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(deploy_nf.main(), 0)
        return said.getvalue()

    def hashes(self, folder):
        return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*") if p.is_file()}

    def test_the_chosen_package_is_whole_and_stays(self):
        self.run_main("--package-only", "--twin", "http://twin.example:5010", "--zone-temp", "ZN-T")
        out = deploy_nf.OUT
        manifest = json.loads((out / "app.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["id"], [h["id"] for h in manifest["hooks"]][0]), ("energyplus-twin", "eplus-twin"))
        self.assertEqual({h["entryPoint"] for h in manifest["hooks"]}, {f"/{p.relative_to(out).as_posix()}" for p in (out / "hooks").iterdir()})
        self.assertIn('name="twin-backend" content="nf"', (out / "static" / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(json.loads((out / "static" / "twin_config.json").read_text(encoding="utf-8")),
                         {"twin": "http://twin.example:5010", "bindings": [{"id": "zone_temp", "real_point": "ZN-T"}]})
        before = self.hashes(out)
        self.assertIn("nf_app_legacy", self.run_main("--package-only", "--engine", "legacy-boptest"))
        self.run_main("--package-only", "--out", str(self.root / "elsewhere"))
        self.assertEqual(self.hashes(out), before)
        self.assertEqual(json.loads((deploy_nf.LEGACY_OUT / "app.json").read_text(encoding="utf-8"))["id"], "boptest-twin")

    def test_a_folder_with_other_files_is_not_replaced(self):
        mine = self.root / "mine"
        mine.mkdir()
        (mine / "notes.txt").write_text("keep")
        with self.assertRaisesRegex(SystemExit, "other files"):
            self.run_main("--package-only", "--out", str(mine))
        self.assertEqual((mine / "notes.txt").read_text(), "keep")

    def test_no_test_and_no_lesson_runner_packages_into_the_default_folder(self):
        for path in [*TESTS.glob("*.py"), *(TESTS / "js").glob("*.js"), LABS / "tutorial10" / "run_all.py", LABS / "tutorial10" / "rehearse_deploy.py"]:
            if path.name == Path(__file__).name:
                continue
            text = path.read_text(encoding="utf-8")
            self.assertEqual(re.findall(r"(?<!\")deploy_nf\.package\((?:\)|engine|settings)", text), [], path.name)
            if "--package-only" in text:
                self.assertIn("--out", text, path.name)


if __name__ == "__main__":
    unittest.main()
