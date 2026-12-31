"""Checks for the Lesson 14 generic Postgres twin API blueprint.

Standard library only: schema.sql and the README SQL are parsed structurally,
openapi.yaml is checked as text, and adapter_contract.py is imported and run.
"""
from __future__ import annotations

import importlib.util
import json
import math
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

LAB = EPLUS_APP
README = LAB / "README.md"
SCHEMA = LAB / "schema.sql"
OPENAPI = LAB / "openapi.yaml"
ADAPTER = LAB / "adapter_contract.py"

TABLES = {
    "assets", "models", "model_points", "runs", "run_points", "run_jobs",
    "idempotency_keys", "overrides", "override_history", "point_values",
    "run_events", "workers",
}
# Engine names may appear in prose and adapter tables, never in the core DDL.
ENGINE_WORDS = re.compile(r"energyplus|boptest|modelica|fmu|fmpy|pybog|idf|epw", re.I)
ENDPOINTS = [
    ("get", "/api/demo"),
    ("get", "/api/controllers"),
    ("post", "/api/models"),
    ("post", "/api/runs"),
    ("post", "/api/runs/reset"),
    ("get", "/api/runs/{run_id}"),
    ("post", "/api/runs/{run_id}/advance"),
    ("post", "/api/runs/{run_id}/stop"),
    ("get", "/api/runs/{run_id}/points"),
    ("get", "/api/runs/{run_id}/values"),
    ("post", "/api/runs/{run_id}/inputs"),
    ("post", "/api/workers/jobs/claim"),
    ("post", "/api/workers/jobs/{job_id}/heartbeat"),
    ("post", "/api/workers/jobs/{job_id}/complete"),
]
ADAPTER_CALLS = ["start", "advance", "read_points", "write_points", "stop", "health"]


def strip_sql_comments(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


def openapi_paths(text: str) -> dict[str, set[str]]:
    paths: dict[str, set[str]] = {}
    current = None
    in_paths = False
    for line in text.splitlines():
        if line.startswith("paths:"):
            in_paths = True
            continue
        if in_paths and line and not line.startswith(" "):
            break
        if not in_paths:
            continue
        m = re.match(r"^  (/\S*):\s*$", line)
        if m:
            current = m.group(1)
            paths[current] = set()
            continue
        m = re.match(r"^    (get|post|put|patch|delete):\s*$", line)
        if m and current:
            paths[current].add(m.group(1))
    return paths


def load_adapter_module():
    spec = importlib.util.spec_from_file_location("lesson14_adapter_contract", ADAPTER)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class Tutorial14ContractTests(unittest.TestCase):
    def test_files_exist_and_are_linked(self):
        readme = README.read_text(encoding="utf-8")
        for path in (SCHEMA, OPENAPI, ADAPTER):
            self.assertTrue(path.is_file(), path.name)
            self.assertIn(f"]({path.name})", readme)

    def test_schema_is_balanced_generic_postgres(self):
        sql = strip_sql_comments(SCHEMA.read_text(encoding="utf-8"))
        self.assertEqual(sql.count("("), sql.count(")"))
        self.assertTrue(sql.strip().startswith("BEGIN;"))
        self.assertTrue(sql.strip().endswith("COMMIT;"))
        tables = set(re.findall(r"CREATE TABLE (\w+)", sql))
        self.assertEqual(tables, TABLES)
        self.assertIn("CREATE VIEW residuals AS", sql)
        self.assertIsNone(ENGINE_WORDS.search(sql), "core schema names an engine")
        self.assertNotRegex(sql, r"engine\s+IN\s*\(", "engine must be an opaque label")
        self.assertIn("FOR UPDATE SKIP LOCKED", README.read_text(encoding="utf-8"))
        for column in ("lease_token", "lease_expires_at", "attempts", "max_attempts"):
            self.assertIn(column, sql)
        for statement in (s.strip() for s in sql.split(";")):
            if statement:
                self.assertRegex(statement, r"^(BEGIN|COMMIT|CREATE)\b")

    def test_openapi_lists_every_endpoint(self):
        text = OPENAPI.read_text(encoding="utf-8")
        paths = openapi_paths(text)
        for method, path in ENDPOINTS:
            self.assertIn(path, paths)
            self.assertIn(method, paths[path], f"{method.upper()} {path}")
        self.assertIn("openapi: 3.1.0", text)
        self.assertIn("Idempotency-Key", text)
        self.assertIn("If-Match-Version", text)
        self.assertIn("lease_token", text)

    def test_openapi_has_no_unquoted_colon_in_a_text(self):
        """A plain YAML value must not contain a colon and a space: strict readers refuse the whole file."""
        lines = (ROOT / "energyplus-twin" / "openapi.yaml").read_text(encoding="utf-8").splitlines()
        self.assertEqual([x.strip() for x in lines if re.match(r"\s*(- )?[A-Za-z]\w*: [^\"'\[{|>#&*].*: ", x)], [])

    def test_readme_documents_endpoints_and_adapters(self):
        readme = README.read_text(encoding="utf-8")
        for method, path in ENDPOINTS:
            self.assertIn(f"`{method.upper()} {path}`", readme)
        for call in ADAPTER_CALLS:
            self.assertIn(f"`{call}", readme)
        for adapter in ("EnergyPlus", "BOPTEST", "FMU", "pybog", "Parquet"):
            self.assertIn(adapter, readme)
        self.assertIn("~~~mermaid", readme)
        for block in re.findall(r"~~~json\n(.*?)~~~", readme, flags=re.S):
            body = block.split("\n\n", 1)[-1] if block.startswith(("POST", "GET", "HTTP")) else block
            json.loads(body)

    def test_adapter_contract_runs(self):
        module = load_adapter_module()
        adapter = module.FirstOrderLagAdapter()
        self.assertIsInstance(adapter, module.EngineAdapter)
        for call in ADAPTER_CALLS + ["points"]:
            self.assertTrue(callable(getattr(adapter, call)), call)
        self.assertTrue(adapter.health().ok)
        config = module.RunConfig("r", "memory://lag", adapter.engine, adapter.engine_version, 60,
                                  config={"tau_s": 600.0})
        state = adapter.start(config)
        for _ in range(3):
            result = adapter.advance(state, 60.0, {"u": 1.0})
        self.assertEqual(result.step_index, 3)
        self.assertAlmostEqual(result.points["y"], 1.0 - math.exp(-180.0 / 600.0), places=9)
        adapter.write_points(state, {"u": 0.0})
        held = adapter.advance(state, 60.0, {"u": 1.0}).points["y"]
        self.assertLess(held, result.points["y"])
        adapter.write_points(state, {"u": None})
        self.assertGreater(adapter.advance(state, 60.0, {}).points["y"], held)
        with self.assertRaises(KeyError):
            adapter.write_points(state, {"y": 1.0})
        adapter.stop(state)
        adapter.stop(state)
        with self.assertRaises(RuntimeError):
            adapter.advance(state, 60.0, {})
        self.assertEqual({p.name for p in adapter.points()}, {"u", "y", "time_s"})

    def test_adapter_uses_only_standard_library(self):
        imports = re.findall(r"^(?:from|import) ([\w.]+)", ADAPTER.read_text(encoding="utf-8"), flags=re.M)
        allowed = set(sys.stdlib_module_names) | {"__future__"}
        self.assertTrue(set(imports) <= allowed, set(imports) - allowed)


if __name__ == "__main__":
    unittest.main()
