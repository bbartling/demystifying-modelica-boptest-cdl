"""Lesson 4: CDL JSON fixture -> graph JSONL."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

GRAPH_PIPELINE = LABS / "tutorial04" / "graph_pipeline"
sys.path.insert(0, str(GRAPH_PIPELINE))

from check_fixture import compare  # noqa: E402
from verify_cxf import course_document, graph_signature  # noqa: E402
from json_to_graph import (  # noqa: E402
    DEFAULT_JSON,
    cdl_json_to_graph_records,
    load_graph_jsonl,
    write_graph_jsonl,
)

MO = LABS / "tutorial02" / "models" / "HeatingThermostat.mo"


class FixtureTests(unittest.TestCase):
    def test_wrapper_writes_to_the_course_graph_results_directory(self):
        import try_modelica_json as translator
        self.assertEqual(translator.OUT.parent, GRAPH_PIPELINE.parent / "results")

    def test_skipped_translator_does_not_reuse_a_previous_run(self):
        import try_modelica_json as translator
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            stale = Path(tmp) / "stale.json"
            stale.write_text("{}", encoding="utf-8")
            with patch.object(translator, "OUT", stale), patch.dict("os.environ", MODELICA_JSON_CMD=""):
                self.assertEqual(translator.main(), 0)
            self.assertFalse(stale.exists())


    def test_changed_input_unit_and_commented_wires_fail(self):
        source = MO.read_text(encoding="utf-8")
        fixture = json.loads(DEFAULT_JSON.read_text(encoding="utf-8"))
        self.assertTrue(compare(source.replace('unit="K"', 'unit="degC"', 1), fixture))
        self.assertTrue(compare(source.replace("connect(", "// connect(", 1), fixture))

    def test_incomplete_source_parameters_are_reported_as_a_mismatch(self):
        source = MO.read_text(encoding="utf-8").replace("uLow=-0.5, ", "")
        fixture = json.loads(DEFAULT_JSON.read_text(encoding="utf-8"))
        self.assertTrue(any("missing uLow" in p for p in compare(source, fixture)))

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

    def test_fixture_check_rejects_missing_hysteresis_parameter(self):
        doc = json.loads(DEFAULT_JSON.read_text(encoding="utf-8"))
        hysteresis = next(i for i in doc["instances"] if i["name"] == "hysHea")
        del hysteresis["parameters"]["pre_y_start"]
        self.assertTrue(any("parameters must include exactly" in p for p in compare(
            MO.read_text(encoding="utf-8"), doc
        )))

    def test_fixture_check_rejects_false_initialization(self):
        doc = json.loads(DEFAULT_JSON.read_text(encoding="utf-8"))
        next(i for i in doc["instances"] if i["name"] == "hysCoo")["parameters"]["pre_y_start"] = True
        self.assertTrue(any("pre_y_start" in p for p in compare(
            MO.read_text(encoding="utf-8"), doc
        )))


class GraphConversionTests(unittest.TestCase):
    def test_unsupported_json_never_passes_as_an_empty_graph(self):
        for bad in ({"@graph": []}, {"blocks": []}, {"instances": [], "connections": []}, []):
            with self.assertRaisesRegex(ValueError, "CXF"):
                cdl_json_to_graph_records(bad)

    def test_graph_keeps_units_and_compares_directed_endpoints(self):
        doc = json.loads(DEFAULT_JSON.read_text(encoding="utf-8"))
        rows = cdl_json_to_graph_records(doc)
        self.assertEqual([n["unit"] for n in rows if n.get("kind") == "input"], ["K"] * 3)
        original = graph_signature(doc)
        doc["connections"].reverse()
        self.assertEqual(original, graph_signature(doc))
        edge = doc["connections"][0]
        edge["from"], edge["to"] = edge["to"], edge["from"]
        self.assertNotEqual(original, graph_signature(doc))

    def test_cxf_adapter_requires_kelvin_in_the_exchange_file(self):
        flat = {"name": "HeatingThermostat", "inputs": [{"name": "TRoom", "type": "real"}],
                "outputs": [], "blocks": [], "connections": []}
        port = {"@id": "ex:HeatingThermostat.TRoom", "@type": "S231:RealInput",
                "qudt:hasUnit": {"@id": "unit:K"},
                "qudt:hasQuantityKind": {"@id": "q:ThermodynamicTemperature"}}
        result = course_document(flat, {"@graph": [port]})
        self.assertEqual(result["instances"][0]["unit"], "K")
        port["qudt:hasUnit"]["@id"] = "unit:DEG_C"
        with self.assertRaisesRegex(ValueError, "kelvin"):
            course_document(flat, {"@graph": [port]})

    def test_graph_rejects_a_missing_initial_state(self):
        doc = json.loads(DEFAULT_JSON.read_text(encoding="utf-8"))
        hys = next(i for i in doc["instances"] if i["name"] == "hysHea")
        del hys["parameters"]["pre_y_start"]
        with self.assertRaisesRegex(ValueError, "pre_y_start"):
            cdl_json_to_graph_records(doc)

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
        self.assertEqual((len(nodes), len(edges)), (9, 8))
        records = cdl_json_to_graph_records(doc)
        self.assertEqual(len(records), len(rows))


class RunAllTests(unittest.TestCase):
    def test_run_all_writes_graph(self):
        t04_results = LABS / "tutorial04" / "results"
        completed = subprocess.run(
            [sys.executable, str(GRAPH_PIPELINE / "run_all.py")],
            cwd=GRAPH_PIPELINE,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        graph = t04_results / "HeatingThermostat.graph.jsonl"
        self.assertTrue(graph.is_file())
        self.assertIn("PASS: Lesson 4 graph pipeline complete", completed.stdout)


if __name__ == "__main__":
    unittest.main()
