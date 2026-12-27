"""Offline project intake preserves input and never overwrites an existing project."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "energyplus-twin/examples"))
from prepare_project import HOUSE, prepare


class IntakeTests(unittest.TestCase):
    def test_existing_idf_preserves_exact_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "input.idf"
            raw = b"Version,26.1;\r\n! original bytes\r\n"
            source.write_bytes(raw)
            out = prepare(root / "review", idf=source)
            self.assertEqual((out / "candidate.idf").read_bytes(), raw)
            record = json.loads((out / "project.json").read_text(encoding="utf-8"))
            self.assertEqual(record["model"]["sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(record["calibration"]["status"], "unverified")
            self.assertEqual(record["readiness"]["field_writes"], "disabled")
            self.assertIn("Map simulator points", (out / "AGENT_NOTES.md").read_text(encoding="utf-8"))
            with self.assertRaises(FileExistsError):
                prepare(out, idf=source)
            self.assertEqual((out / "candidate.idf").read_bytes(), raw)

    def test_new_seed_is_explicitly_uncalibrated(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = prepare(Path(tmp) / "new", new=True)
            self.assertEqual((out / "candidate.idf").read_bytes(), HOUSE.read_bytes())
            record = json.loads((out / "project.json").read_text(encoding="utf-8"))
            self.assertEqual(record["calibration"], {"status": "uncalibrated", "evidence": []})
            self.assertEqual(record["readiness"]["simulation"], "not_run")

    def test_invalid_inputs_leave_no_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty = root / "empty.idf"
            empty.write_bytes(b"  ")
            for kwargs in ({}, {"new": True, "idf": empty}, {"idf": empty}):
                with self.assertRaises(ValueError):
                    prepare(root / "out", **kwargs)
                self.assertFalse((root / "out").exists())


if __name__ == "__main__":
    unittest.main()
