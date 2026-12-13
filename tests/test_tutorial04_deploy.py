"""Lesson 4 deploy outputs come from Lesson 3 graph JSONL."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
T03 = ROOT / "labs" / "tutorial03"
T04 = ROOT / "labs" / "tutorial04"
sys.path.insert(0, str(T04))

import generate_bog  # noqa: E402
import reference  # noqa: E402


def ensure_graph() -> Path:
    graph = T03 / "results" / "HeatingThermostat.graph.jsonl"
    if not graph.is_file():
        completed = subprocess.run(
            [sys.executable, str(T03 / "run_all.py")],
            cwd=T03,
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(completed.stdout + completed.stderr)
    return graph


class ReferenceStaircaseTests(unittest.TestCase):
    def test_staircase_matches_lesson2_expected(self):
        rows = reference.staircase_cases(t_set_C=21.0)
        self.assertEqual(len(rows), 9)
        for row in rows:
            self.assertEqual(row["heating"], row["expected"], msg=row)


class BogGeneratorTests(unittest.TestCase):
    def test_bog_zip_contains_xml_and_mapped_blocks(self):
        graph_path = ensure_graph()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            paths = generate_bog.write_outputs(graph_path, out)
            self.assertTrue(paths["bog"].is_file())
            with zipfile.ZipFile(paths["bog"]) as zf:
                names = set(zf.namelist())
                self.assertIn("file.xml", names)
                xml = zf.read("file.xml").decode("utf-8")
            self.assertIn("kitControl:NumericSubtract", xml)
            self.assertIn("kitControl:Hysteresis", xml)
            self.assertTrue(
                "STARTER" in xml.upper() or "verify" in xml.lower() or "HAND" in xml.upper()
            )
            wire = json.loads(paths["json"].read_text(encoding="utf-8"))
            cdl_types = {b["cdl"] for b in wire["nodes"]}
            self.assertIn("CDL.Reals.Subtract", cdl_types)
            self.assertIn("CDL.Reals.Hysteresis", cdl_types)
            self.assertGreaterEqual(len(wire["edges"]), 3)


class NormalHookTests(unittest.TestCase):
    def test_node_hook_matches_python_reference(self):
        ensure_graph()
        # Regenerate hook so CI does not depend on a stale committed file
        subprocess.run(
            [sys.executable, str(T04 / "generate_nf_hook.py")],
            cwd=T04,
            check=True,
            capture_output=True,
            text=True,
        )
        hook = T04 / "normal_hook.js"
        completed = subprocess.run(
            ["node", str(hook)],
            cwd=T04,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, msg=completed.stdout + completed.stderr)
        rows = reference.staircase_cases(t_set_C=21.0)
        heats = []
        for line in completed.stdout.splitlines():
            if "heating=" in line:
                heats.append(line.strip().endswith("heating=true"))
        self.assertEqual(heats, [r["heating"] for r in rows])


if __name__ == "__main__":
    unittest.main()
