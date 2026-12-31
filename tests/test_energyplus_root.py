"""One EnergyPlus for guards and service: what counts as absent, and what is an error."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
import energyplus_root as er  # noqa: E402
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))
from twin_server import convert, model  # noqa: E402


class RootTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.full, self.bare = Path(tmp.name) / "full", Path(tmp.name) / "bare"
        for root in (self.full, self.bare):
            (root / "WeatherData").mkdir(parents=True)
            for name in (er.EXE, "Energy+.schema.epJSON"):
                (root / name).write_bytes(b"")
        (self.full / "PreProcess" / "IDFVersionUpdater").mkdir(parents=True)

    def test_a_usual_folder_is_told_to_the_service_too(self):
        env = {}
        self.assertEqual(er.resolve(env, ("nowhere", str(self.bare))), self.bare)
        self.assertEqual(env["ENERGYPLUS_DIR"], str(self.bare))

    def test_nothing_installed_is_no_error_and_sets_nothing(self):
        env = {}
        self.assertTrue(er.missing(er.resolve(env, ("nowhere",))))
        self.assertEqual(env, {})

    def test_a_wrong_name_is_an_error_and_never_a_skip(self):
        with self.assertRaisesRegex(RuntimeError, "is not there"):
            er.resolve({"ENERGYPLUS_DIR": str(self.full / "typo")}, (str(self.full),))

    def test_what_is_asked_for_has_to_be_there(self):
        ask = {"TWIN_TESTS_REQUIRE": "energyplus,converters"}
        self.assertEqual(er.resolve(dict(ask), (str(self.full),)), self.full)
        for usual in ((), (str(self.bare),)):
            with self.assertRaisesRegex(RuntimeError, "asks for"):
                er.resolve(dict(ask), usual)

    def test_guard_and_service_look_in_the_same_folder(self):
        if er.HAS_EP:
            self.assertEqual(model.energyplus_dir(), er.ROOT)
        self.assertEqual(convert.folder(model.energyplus_dir()), convert.folder(er.ROOT))


if __name__ == "__main__":
    unittest.main()
