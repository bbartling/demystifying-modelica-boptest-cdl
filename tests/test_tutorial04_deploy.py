"""Lesson 4 deploy outputs come from the checked course graph JSONL."""
from __future__ import annotations

import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

T04 = LABS / "tutorial04"
GRAPH_PIPELINE = T04 / "graph_pipeline"
sys.path.insert(0, str(T04))

import generate_bog  # noqa: E402
import generate_nf_hook  # noqa: E402
import reference  # noqa: E402
import build_bog  # noqa: E402
from deploy_paths import GRAPH_REL  # noqa: E402
from bog_tools import ToolPaths  # noqa: E402


def ensure_graph() -> Path:
    graph = T04 / "results" / "HeatingThermostat.graph.jsonl"
    if not graph.is_file():
        completed = subprocess.run(
            [sys.executable, str(GRAPH_PIPELINE / "run_all.py")],
            cwd=GRAPH_PIPELINE,
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(completed.stdout + completed.stderr)
    return graph


class ReferenceDeadbandBenchTests(unittest.TestCase):
    def test_heating_deadband_bench_matches_lesson2(self):
        rows = reference.deadband_bench_cases(t_set_C=21.0)
        self.assertEqual(len(rows), 9)
        for row in rows:
            self.assertEqual(row["heating"], row["expected"], msg=row)
            self.assertFalse(row["cooling"], msg=row)

    def test_cooling_deadband_bench_matches_lesson2(self):
        rows = reference.cool_deadband_bench_cases(t_set_cool_C=24.0)
        self.assertEqual(len(rows), 9)
        for row in rows:
            self.assertEqual(row["cooling"], row["expected"], msg=row)
            self.assertFalse(row["heating"], msg=row)

    def test_documented_setpoints_are_house_json_only(self):
        heat, cool = reference.documented_setpoints()
        self.assertEqual(heat, 21.0)
        self.assertEqual(cool, 24.0)

    def test_generated_hook_embeds_resolved_live_defaults_and_accepts_runtime_setpoints(self):
        graph_path = ensure_graph()
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "live.js"
            with patch.object(generate_nf_hook, "live_setpoints", return_value=(21.125, 25.5)):
                generate_nf_hook.write_hook(graph_path, output, documented_defaults=False)
            content = output.read_text(encoding="utf-8")
            self.assertIn("DEFAULT_TSET_HEAT_C = 21.125", content)
            self.assertIn("DEFAULT_TSET_COOL_C = 25.5", content)
            runner = Path(tmp) / "check.js"
            runner.write_text(
                f"const h = require({json.dumps(str(output))});\n"
                "h.resetHvac();\n"
                "const r = h.stepHvac(18, 26, 16);\n"
                "if (!r.heating || r.cooling) process.exit(1);\n",
                encoding="utf-8",
            )
            result = subprocess.run(["node", str(runner)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class BogGeneratorTests(unittest.TestCase):
    def test_missing_optional_tools_selects_fallback(self):
        with patch.object(build_bog, "discover_tools", return_value=None):
            self.assertEqual(build_bog.try_pybog(), (False, "modelica-json app or Buildings library not found"))

    def test_configured_cxf_failure_stops_instead_of_falling_back(self):
        tools = ToolPaths(Path("app.js"), Path("library"), sys.executable, "test config")
        # Windows can default to cp1252 when console output goes to a file.
        with io.TextIOWrapper(io.BytesIO(), encoding="cp1252") as log, patch.object(sys, "stdout", log), \
             patch.object(build_bog, "PYBOG_BOG"), patch.object(build_bog, "discover_tools", return_value=tools), \
             patch.object(build_bog, "pybog_available", return_value=True), \
             patch.object(build_bog.subprocess, "run", return_value=subprocess.CompletedProcess([], 2)):
            with self.assertRaisesRegex(SystemExit, "configured verify_cxf.py exited 2"):
                build_bog.try_pybog()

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
    def test_template_rejects_reversed_heating_error(self):
        graph = ensure_graph()
        nodes, edges = generate_nf_hook.load_graph(graph)
        for edge in edges:
            if edge["to"].startswith("errHea."):
                edge["to"] = "errHea.u2" if edge["to"] == "errHea.u1" else "errHea.u1"
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(generate_nf_hook, "load_graph", return_value=(nodes, edges)):
                with self.assertRaisesRegex(ValueError, "wiring"):
                    generate_nf_hook.write_hook(graph, Path(tmp) / "invalid.js")

    def test_generator_rejects_hysteresis_semantics_not_supported_by_hook(self):
        graph_path = ensure_graph()
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "hook.js"
            original = generate_bog.load_graph
            nodes, edges = original(graph_path)
            for node in nodes:
                if node.get("cdl") == "CDL.Reals.Hysteresis":
                    node["uLow"] = -0.25
            with patch.object(generate_nf_hook, "load_graph", return_value=(nodes, edges)):
                with self.assertRaisesRegex(ValueError, "symmetric hysteresis"):
                    generate_nf_hook.write_hook(
                        graph_path, output, documented_defaults=True
                    )

    def test_tracked_hook_matches_python_reference_without_rewriting(self):
        # Do not regenerate tracked normal_hook.js from live G36 setpoints.
        hook = T04 / "normal_hook.js"
        completed = subprocess.run(
            ["node", str(hook)],
            cwd=T04,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, msg=completed.stdout + completed.stderr)
        heat_rows = reference.deadband_bench_cases(t_set_C=21.0)
        cool_rows = reference.cool_deadband_bench_cases(t_set_cool_C=24.0)
        heats, cools = [], []
        for line in completed.stdout.splitlines():
            if "heating=" not in line:
                continue
            heat_m = re.search(r"heating=(true|false)", line)
            cool_m = re.search(r"cooling=(true|false)", line)
            if "heat TRoom=" in line and heat_m:
                heats.append(heat_m.group(1) == "true")
            if "cool TRoom=" in line and cool_m:
                cools.append(cool_m.group(1) == "true")
        self.assertEqual(heats, [r["heating"] for r in heat_rows])
        self.assertEqual(cools, [r["cooling"] for r in cool_rows])


_ABS_PATH = re.compile(
    r"(?:[A-Za-z]:[\\/]|/(?:agent|Users|home|tmp|var|opt)/|\\\\)"
)


class AbsolutePathAndStabilityTests(unittest.TestCase):
    def test_hook_and_bog_use_repo_relative_paths_and_are_byte_stable(self):
        graph_path = ensure_graph()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            hook_a = out / "a.js"
            hook_b = out / "b.js"
            generate_nf_hook.write_hook(graph_path, hook_a, documented_defaults=True)
            generate_nf_hook.write_hook(graph_path, hook_b, documented_defaults=True)
            self.assertEqual(hook_a.read_bytes(), hook_b.read_bytes())
            hook_text = hook_a.read_text(encoding="utf-8")
            self.assertIn(GRAPH_REL, hook_text)
            self.assertIn("DEFAULT_TSET_HEAT_C = 21.0", hook_text)
            self.assertIn("DEFAULT_TSET_COOL_C = 24.0", hook_text)
            self.assertIsNone(_ABS_PATH.search(hook_text), msg=hook_text[:200])

            a = generate_bog.write_outputs(graph_path, out / "bog_a")
            b = generate_bog.write_outputs(graph_path, out / "bog_b")
            self.assertEqual(a["xml"].read_bytes(), b["xml"].read_bytes())
            self.assertEqual(a["json"].read_bytes(), b["json"].read_bytes())
            self.assertEqual(a["bog"].read_bytes(), b["bog"].read_bytes())
            for label, path in (("xml", a["xml"]), ("json", a["json"])):
                body = path.read_text(encoding="utf-8")
                self.assertIsNone(_ABS_PATH.search(body), msg=f"{label}: {body[:300]}")
                self.assertIn(GRAPH_REL, body)

            # Regenerating the tracked hook with documented defaults must match
            # the committed file (Lesson 0 G36 must not change it).
            tracked = T04 / "normal_hook.js"
            regenerated = out / "tracked.js"
            generate_nf_hook.write_hook(graph_path, regenerated, documented_defaults=True)
            self.assertEqual(tracked.read_bytes(), regenerated.read_bytes())
            tracked_text = tracked.read_text(encoding="utf-8")
            self.assertIn(GRAPH_REL, tracked_text)
            self.assertIsNone(_ABS_PATH.search(tracked_text))


if __name__ == "__main__":
    unittest.main()
