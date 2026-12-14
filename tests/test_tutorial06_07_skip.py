"""Lessons 6/7 exit with SKIP only when server URLs are unset."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_client(lesson: str):
    """Load labs/<lesson>/client.py under a unique module name."""
    client_path = ROOT / "labs" / lesson / "client.py"
    sys.path.insert(0, str(ROOT / "labs" / "tutorial04"))
    name = f"lesson_{lesson}_client"
    spec = importlib.util.spec_from_file_location(name, client_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class SkipWithoutServerTests(unittest.TestCase):
    def _run(self, lesson: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k not in ("BOPTEST_URL", "ALFALFA_URL")}
        return subprocess.run(
            [sys.executable, str(ROOT / "labs" / lesson / "run_all.py")],
            cwd=ROOT / "labs" / lesson,
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def test_lesson06_skip_only(self):
        completed = self._run("tutorial06")
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("SKIP:", completed.stdout)
        self.assertNotIn("PASS:", completed.stdout)
        self.assertNotIn("placeholder", completed.stdout.lower())

    def test_live_stub_messages_do_not_claim_pass(self):
        for lesson in ("tutorial06", "tutorial07"):
            source = (ROOT / "labs" / lesson / "client.py").read_text(encoding="utf-8")
            runner = (ROOT / "labs" / lesson / "run_all.py").read_text(encoding="utf-8")
            readme = (ROOT / "labs" / lesson / "README.md").read_text(encoding="utf-8")
            self.assertIn('print("STUB:', source)
            self.assertIn('print("STUB:', runner)
            self.assertIn("unvalidated client stub", readme)
            self.assertNotIn('print("PASS:', source)
            self.assertNotIn('print("PASS:', runner)

    def test_lesson07_skip_only(self):
        completed = self._run("tutorial07")
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("SKIP:", completed.stdout)
        self.assertNotIn("PASS:", completed.stdout)
        self.assertNotIn("placeholder", completed.stdout.lower())


class HeatCoolMappingTests(unittest.TestCase):
    def test_boptest_control_step_emits_heat_and_cool_overrides(self):
        boptest = _load_client("tutorial06")
        from reference import HeatingThermostat  # noqa: E402

        ctl = HeatingThermostat(t_set_heat_C=21.0, t_set_cool_C=24.0)
        out = boptest.control_step(ctl, {"TRooAir_y": 293.15})
        self.assertAlmostEqual(out[boptest.KEYS["heating_setpoint"]], 294.15)
        with self.assertRaises(KeyError):
            boptest.control_step(ctl, {"zone_flow": 20})
        with self.assertRaises(ValueError):
            boptest.control_step(ctl, {"TRooAir_y": 20.0})
        self.assertEqual(out[boptest.KEYS["heating_call"]], 1)
        self.assertEqual(out[boptest.KEYS["cooling_call"]], 0)
        self.assertIn(boptest.KEYS["cooling_activate"], out)

    def test_alfalfa_control_step_emits_heat_and_cool_overrides(self):
        alfalfa = _load_client("tutorial07")
        from reference import HeatingThermostat  # noqa: E402

        ctl = HeatingThermostat(t_set_heat_C=21.0, t_set_cool_C=24.0)
        out = alfalfa.control_step(ctl, {"zone_air_temperature": 25.0})
        self.assertEqual(out[alfalfa.KEYS["cooling_call"]], 1)
        self.assertEqual(out[alfalfa.KEYS["heating_call"]], 0)


if __name__ == "__main__":
    unittest.main()
