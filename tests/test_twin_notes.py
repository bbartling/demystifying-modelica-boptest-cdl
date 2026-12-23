"""Checks for the Lesson 13 and 14 notes: privacy wording, lesson links and the schema sketch."""
from __future__ import annotations

import re
import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOTES = [ROOT / "labs" / "tutorial13" / "README.md", ROOT / "labs" / "tutorial14" / "README.md"]
# Private names, funding-program terms, local paths and placeholder markers, built from parts
# so this test file does not itself contain them.
FORBIDDEN_WORDS = ["ac" + "me", "slip" + "stream", "do" + "e", "sb" + "ir", "st" + "tr", "red" + "acted"]
FORBIDDEN_PATHS = ["/work" + "space", "/home/" + "box", "c:" + "\\" + "users"]
TABLES = {"buildings", "models", "runs", "run_jobs", "run_points", "point_values", "overrides", "residuals"}


def sql_blocks(text: str) -> list[str]:
    return re.findall(r"~~~sql\n(.*?)~~~", text, flags=re.S)


class TwinNotesTests(unittest.TestCase):
    def test_notes_exist_and_are_linked_from_course_home(self):
        home = (ROOT / "README.md").read_text(encoding="utf-8")
        for note in NOTES:
            self.assertTrue(note.is_file(), note)
            self.assertIn(f"]({note.relative_to(ROOT).as_posix()})", home)

    def test_no_private_or_local_wording(self):
        for note in NOTES:
            text = note.read_text(encoding="utf-8")
            lower = text.lower()
            for word in FORBIDDEN_WORDS:
                self.assertIsNone(re.search(rf"\b{word}\b", lower), f"{note.name}: forbidden word")
            for path in FORBIDDEN_PATHS:
                self.assertNotIn(path, lower, f"{note.name}: local path")

    def test_schema_sketch_keys_and_residuals(self):
        blocks = sql_blocks(NOTES[1].read_text(encoding="utf-8"))
        self.assertEqual(len(blocks), 4)
        self.assertIn("lease_expires_at < now()", blocks[2])  # a dead worker's job is queued again
        db = sqlite3.connect(":memory:")
        db.execute("PRAGMA foreign_keys = ON")
        # SQLite accepts the sketch except Postgres-only bigserial.
        db.executescript(blocks[0].replace("bigserial", "integer").replace("now()", "CURRENT_TIMESTAMP"))
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertEqual(tables, TABLES)
        model_cols = {r[1] for r in db.execute("PRAGMA table_info(models)")}
        self.assertTrue({"building_id", "engine", "engine_version", "sha256"} <= model_cols)
        run_cols = {r[1] for r in db.execute("PRAGMA table_info(runs)")}
        self.assertTrue({"building_id", "model_id", "lease_expires_at"} <= run_cols)
        db.execute("INSERT INTO buildings (building_id, name) VALUES ('b1', 'house')")
        db.execute("INSERT INTO buildings (building_id, name) VALUES ('b2', 'office')")
        db.execute("INSERT INTO models (model_id, building_id, name, engine, engine_version, sha256) "
                   "VALUES ('m1', 'b1', 'house', 'energyplus', '26.1.0', ?)", ("a" * 64,))
        db.execute("INSERT INTO runs (run_id, building_id, model_id, status, clock_mode, step_seconds) "
                   "VALUES ('r1', 'b1', 'm1', 'running', 'external', 300)")
        db.execute("INSERT INTO run_points VALUES ('r1', 'zone_t', 'output', 'degC', NULL)")
        db.execute("INSERT INTO residuals (run_id, point_name, sim_time, sim_value, meas_value) "
                   "VALUES ('r1', 'zone_t', '2019-01-02 00:01', 21.5, 21.0)")
        self.assertAlmostEqual(db.execute("SELECT residual FROM residuals").fetchone()[0], 0.5)
        rows = db.execute(blocks[3].replace("$1", "?"), ("r1",)).fetchall()
        self.assertEqual(rows[0][0:2], ("zone_t", 1))
        self.assertAlmostEqual(rows[0][3], 0.5)
        self.assertIn("FOR UPDATE SKIP LOCKED", blocks[1])


if __name__ == "__main__":
    unittest.main()
