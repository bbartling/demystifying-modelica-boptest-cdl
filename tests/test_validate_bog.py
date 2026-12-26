"""Check fallback archive validation without replacing the learner's .bog."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

T04 = LABS / "tutorial04"
sys.path.insert(0, str(T04))
sys.path.insert(0, str(T04 / "graph_pipeline"))

import generate_bog
import json_to_graph
import validate_bog


class ValidateBogTests(unittest.TestCase):
    def test_fallback_validates_only_with_matching_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            graph = out / "HeatingThermostat.graph.jsonl"
            fixture = json.loads(json_to_graph.DEFAULT_JSON.read_text(encoding="utf-8"))
            json_to_graph.write_graph_jsonl(fixture, graph)
            files = generate_bog.write_outputs(graph, out)
            stamp = out / "bog_source.txt"
            with patch.multiple(validate_bog, BOG=files["bog"], WIRE=files["json"], SOURCE=stamp):
                stamp.write_text("fallback", encoding="utf-8")
                log = io.StringIO()
                with redirect_stdout(log):
                    self.assertEqual(validate_bog.main(), 0)
                self.assertIn("control:Link", log.getvalue())
                stamp.write_text("pybog", encoding="utf-8")
                with self.assertRaisesRegex(SystemExit, "source="):
                    validate_bog.main()


if __name__ == "__main__":
    unittest.main()
