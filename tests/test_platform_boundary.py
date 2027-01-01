"""Where code of one building platform may be. The list is what a later move to a repository of its own would take along; it may only shrink."""
from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TWIN = ROOT / "energyplus-twin"
NF_APP = ROOT / "demystifying-modelica-boptest-cdl" / "labs" / "tutorial10" / "nf_app"
PLATFORM_CALL = re.compile(r"/api/v[12]/(point|bacnet|command|apps)\b")
PLATFORM_NAME = re.compile(r"normal ?framework|\bbacnet\b", re.I)
ADAPTERS = {"viewer/src/edge.ts", "viewer/src/nf.ts"}  # the only files of the core folder that call the platform
PORTABLE = ("controller/heating_thermostat.cdl.js", "controller/thermostat_core.js", "edge/sequence_core.js", "edge/service.js", "edge/records.js", "edge/ownership.js", "edge/operator_orders.js", "edge/gates.js", "edge/fake_outputs.js", "edge/health.js", "edge/units.js")


def sources(suffixes: tuple[str, ...]) -> list[Path]:
    """Of the working folder, without what is installed or built. It needs no git, so it also works in an export."""
    found, open_ = [], [TWIN]
    while open_:
        for path in open_.pop().iterdir():
            if path.is_dir():
                if path.name not in ("node_modules", "dist", "dist-edge", "results", "__pycache__") and not path.name.startswith("."):
                    open_.append(path)
            elif path.name.endswith(suffixes):
                found.append(path)
    return found


def code_of(path: Path) -> str:
    """Without comments: a comment may name the platform."""
    text = path.read_text(encoding="utf-8")
    return re.sub(r"/\*.*?\*/|(?<![:'\"`])//[^\n]*", "", text, flags=re.S)


class BoundaryTests(unittest.TestCase):
    def test_the_simulation_server_does_not_know_the_platform(self):
        for path in (TWIN / "twin_server").rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(PLATFORM_NAME.search(text), path.name)
            self.assertIsNone(PLATFORM_CALL.search(text), path.name)
            for node in ast.walk(ast.parse(text)):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
                for name in names:
                    self.assertFalse(name.startswith(("deploy_nf", "edge_release", "rehearse", "labs")), f"{path.name} imports {name}")

    def test_only_the_adapters_call_the_platform(self):
        found = {p.relative_to(TWIN).as_posix() for p in sources((".js", ".ts", ".tsx", ".mjs"))
                 if not re.search(r"\.test\.|/scripts/|/examples/|/dist/|/public/", p.as_posix()) and PLATFORM_CALL.search(code_of(p))}
        self.assertEqual({rel for rel in found if not (NF_APP.is_dir() and re.fullmatch(r"edge/nf_\w+\.js", rel))}, ADAPTERS)  # edge/nf_*.js comes with the app

    def test_portable_control_needs_only_portable_control(self):
        for rel in PORTABLE:
            text = code_of(TWIN / rel)
            self.assertIsNone(PLATFORM_CALL.search(text), rel)
            for name in re.findall(r"require\('([^']+)'\)", text):
                self.assertIn(name.split("/")[-1], [*(Path(p).name for p in PORTABLE), "node:fs", "node:os"], f"{rel} needs {name}")

    def test_nothing_in_the_core_reaches_into_the_app(self):
        for path in sources((".js", ".ts", ".tsx", ".py")):
            if "/examples/" in path.as_posix() or "/scripts/" in path.as_posix():
                continue
            for name in re.findall(r"(?:require\(|from |import\()\s*['\"]([^'\"]+)['\"]", path.read_text(encoding="utf-8")):
                self.assertNotRegex(name, r"tutorial10|nf_app|boptest", f"{path.name} takes {name}")


if __name__ == "__main__":
    unittest.main()
