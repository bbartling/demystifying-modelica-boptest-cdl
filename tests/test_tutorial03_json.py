"""Lesson 3: CDL JSON fixture -> graph JSONL."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
T03 = ROOT / "labs" / "tutorial03"
sys.path.insert(0, str(T03))

from check_fixture import compare  # noqa: E402
from json_to_graph import (  # noqa: E402
    DEFAULT_JSON,
    cdl_json_to_graph_records,
    load_graph_jsonl,
    write_graph_jsonl,
)

MO = ROOT / "labs" / "tutorial02" / "models" / "HeatingThermostat.mo"


class FixtureTests(unittest.TestCase):
    def test_fixture_has_instances_and_connections(self):
        doc = json.loads(DEFAULT_JSON.read_text(encoding="utf-8"))
        self.assertIn("instances", doc)
        self.assertIn("connections", doc)
        names = {i["name"] for i in doc["instances"]}
        self.assertEqual(
            names,
            {
                "TSetHeat",
                "TSetCool",
                "TRoom",
                "errHea",
                "hysHea",
                "errCoo",
                "hysCoo",
                "heating",
                "cooling",
            },
        )

    def test_fixture_matches_modelica_source(self):
        doc = json.loads(DEFAULT_JSON.read_text(encoding="utf-8"))
        problems = compare(MO.read_text(encoding="utf-8"), doc)
        self.assertEqual(problems, [])


class GraphConversionTests(unittest.TestCase):
    def test_jsonl_nodes_and_edges(self):
        doc = json.loads(DEFAULT_JSON.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "g.jsonl"
            write_graph_jsonl(doc, out)
            rows = load_graph_jsonl(out)
        nodes = [r for r in rows if r["op"] == "node"]
        edges = [r for r in rows if r["op"] == "edge"]
        types = {n["cdl"] for n in nodes}
        self.assertIn("CDL.Reals.Subtract", types)
        self.assertIn("CDL.Reals.Hysteresis", types)
        self.assertGreaterEqual(len(edges), 3)
        records = cdl_json_to_graph_records(doc)
        self.assertEqual(len(records), len(rows))


class RunAllTests(unittest.TestCase):
    def test_run_all_writes_graph(self):
        completed = subprocess.run(
            [sys.executable, str(T03 / "run_all.py")],
            cwd=T03,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        graph = T03 / "results" / "HeatingThermostat.graph.jsonl"
        self.assertTrue(graph.is_file())
        self.assertIn("PASS: Lesson 3 complete", completed.stdout)


if __name__ == "__main__":
    unittest.main()
