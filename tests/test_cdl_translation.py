"""The JavaScript of the thermostat is made from HeatingThermostat.mo and from nothing else. Translating again needs the tools; that the source did not move on without it does not."""
from __future__ import annotations

import json
import re
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP / "controller"))
import build_fmu  # noqa: E402
import translate_cdl  # noqa: E402

MADE = translate_cdl.TARGET.read_text(encoding="utf-8")
CODE = 'const hysteresis_1 = require("./Buildings/Controls/OBC/CDL/Reals/Hysteresis");\nmodule.exports = () => {\n  const aFn = hysteresis_1({ pre_y_start: false, uHigh: 0.5, uLow: -0.5 });\n  return ({ u }) => ({ y: aFn({ u }).y });\n}'


class TranslationTests(unittest.TestCase):
    def test_the_committed_file_was_made_from_the_mo_file_of_today(self):
        self.assertIn(f"// source sha256: {translate_cdl.fingerprint()}\n", MADE, "HeatingThermostat.mo changed: run controller/translate_cdl.py")

    def test_the_committed_fmu_was_made_from_the_mo_file_of_today_and_runs_on_both_systems(self):
        with zipfile.ZipFile(build_fmu.TARGET) as z:
            self.assertEqual(json.loads(z.read("provenance.json"))["source_sha256"], translate_cdl.fingerprint(), "HeatingThermostat.mo changed: run controller/build_fmu.py")
            self.assertTrue(z.read("binaries/linux64/HeatingThermostat.so").startswith(b"\x7fELF"))
            self.assertTrue(z.read("binaries/win64/HeatingThermostat.dll").startswith(b"MZ"))
            for name in z.namelist():  # no path of the computer that made it
                self.assertNotRegex(z.read(name), rb"(?i)(c:[\\/]+users|/home)[\\/]+\w")

    def test_its_limits_are_those_of_the_mo_file(self):
        source = translate_cdl.read(translate_cdl.SOURCE)
        said = re.findall(r"uLow=(-?[\d.]+), uHigh=(-?[\d.]+)", source)
        made = re.findall(r"uHigh: (-?[\d.]+), uLow: (-?[\d.]+)", MADE)
        self.assertEqual([(high, low) for low, high in said], made)
        self.assertEqual(len(made), 2)

    def test_both_tools_are_named_with_their_commits_and_the_licence_is_there(self):
        for text in (translate_cdl.MODELICA_JSON[:12], translate_cdl.OBC[:12], "Buildings 13.0.1", "Copyright (c) 2024-2026 Normal Software, Inc.", "DO NOT EDIT"):
            self.assertIn(text, MADE)

    def test_a_block_whose_memory_nobody_looked_at_stops_the_translation(self):
        with self.assertRaisesRegex(SystemExit, "TrueDelay"):
            translate_cdl.bundle(CODE.replace("Reals/Hysteresis", "Logical/TrueDelay"), Path("."), "")


if __name__ == "__main__":
    unittest.main()
