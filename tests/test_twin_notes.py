"""Checks for the Lesson 13 and 14 notes: privacy wording, lesson links and the Lesson 14 queue SQL."""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

NOTES = [LABS / "tutorial13" / "README.md", EPLUS_APP / "README.md", EPLUS_APP / "AGENTS.md"]
# Private names, funding-program terms, local paths and placeholder markers, built from parts
# so this test file does not itself contain them.
FORBIDDEN_WORDS = ["ac" + "me", "slip" + "stream", "do" + "e", "sb" + "ir", "st" + "tr", "red" + "acted"]
FORBIDDEN_PATHS = ["/work" + "space", "/home/" + "box", "c:" + "\\" + "users"]


def sql_blocks(text: str) -> list[str]:
    return re.findall(r"~~~sql\n(.*?)~~~", text, flags=re.S)


class TwinNotesTests(unittest.TestCase):
    def test_notes_exist_and_are_linked_from_course_home(self):
        homes = (ROOT / "README.md", COURSE / "README.md")
        for note in NOTES:
            self.assertTrue(note.is_file(), note)
            rel = note.relative_to(ROOT).as_posix()
            alt = rel.removeprefix("demystifying-modelica-boptest-cdl/")
            def linked(text: str) -> bool:
                return f"]({rel})" in text or (alt != rel and f"]({alt})" in text)
            self.assertTrue(any(linked(h.read_text(encoding="utf-8")) for h in homes), rel)

    def test_no_private_or_local_wording(self):
        for note in NOTES:
            text = note.read_text(encoding="utf-8")
            lower = text.lower()
            for word in FORBIDDEN_WORDS:
                self.assertIsNone(re.search(rf"\b{word}\b", lower), f"{note.name}: forbidden word")
            for path in FORBIDDEN_PATHS:
                self.assertNotIn(path, lower, f"{note.name}: local path")

    def test_lesson14_queue_sql_and_residuals(self):
        # Lesson 14 keeps its DDL in energyplus-twin/schema.sql (checked by
        # tests/test_tutorial14_contract.py); the README shows queue and residual SQL.
        blocks = sql_blocks(NOTES[1].read_text(encoding="utf-8"))
        self.assertEqual(len(blocks), 4)
        self.assertIn("FOR UPDATE SKIP LOCKED", blocks[0])
        self.assertIn("lease_token", blocks[1])  # a heartbeat only extends a lease the worker still holds
        self.assertIn("lease_expires_at < now()", blocks[2])  # a dead worker's job is queued again
        schema = (EPLUS_APP / "schema.sql").read_text(encoding="utf-8")
        for table in ("assets", "models", "runs", "run_jobs", "point_values", "overrides"):
            self.assertIn(f"CREATE TABLE {table} (", schema)
        self.assertIn("CREATE VIEW residuals AS", schema)


if __name__ == "__main__":
    unittest.main()
