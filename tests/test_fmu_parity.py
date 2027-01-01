"""One long made day through the three thermostats that are in use: JavaScript (edge and page), Python (service and simulated year), and an exported FMU.

The FMU is the one that the simulated year uses, controller/heating_thermostat.fmu. build_fmu.py makes it from the same .mo file as the JavaScript.
Name another one in TWIN_TEST_FMU. Without FMPy the FMU is skipped by name and stays unverified.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import random
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP, LABS  # noqa: E402

CONTROLLER = APP / "controller"
FMU = Path(os.environ.get("TWIN_TEST_FMU") or CONTROLLER / "heating_thermostat.fmu")
spec = importlib.util.spec_from_file_location("controller_service_fmu", CONTROLLER / "controller_service.py")
service = importlib.util.module_from_spec(spec)
spec.loader.exec_module(service)
NODE = """
const core = require(process.argv[1]); let memory = { heating: false, cooling: false }; const out = [];
for (const [h, c, z] of JSON.parse(require('fs').readFileSync(0))) { memory = core.thermostat(memory, h, c, z); out.push([memory.heating, memory.cooling]); }
console.log(JSON.stringify(out));
"""


def made_day(steps: int = 10000) -> list[tuple[float, float, float]]:
    """Heating setpoint, cooling setpoint and zone temperature. The zone wanders and jumps, and the setpoints move. No value is on a
    threshold: there a difference of 1e-14 from kelvin and back decides, so a copy in degrees Celsius may differ by right."""
    dice, zone, heat, cool, out = random.Random(20261229), 20.0, 20.0, 24.0, []
    for n in range(steps):
        if n % 180 == 0:
            heat = dice.choice((16.0, 18.5, 20.0, 21.0))
            cool = heat + dice.choice((1.0, 2.0, 4.0))
        zone = dice.uniform(12, 32) if dice.random() < 0.02 else max(10.0, min(34.0, zone + dice.gauss(0, 0.3)))
        value = round(zone, 2)
        if any(abs(abs(value - s) - service.BAND_K) < 0.005 for s in (heat, cool)):
            value += 0.005
        out.append((heat, cool, value))
    return out


def python(day) -> list[list[bool]]:
    memory, out = dict(service.IDLE), []
    for heat, cool, zone in day:
        memory = service.thermostat(memory, heat, cool, zone)
        out.append([memory["heating"], memory["cooling"]])
    return out


class ParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.day = made_day()
        cls.python = python(cls.day)

    def test_the_day_visits_every_change_of_state(self):
        seen = {(tuple(a), tuple(b)) for a, b in zip(self.python, self.python[1:])}
        idle, heat, cool = (False, False), (True, False), (False, True)
        for change in ((idle, heat), (heat, idle), (idle, cool), (cool, idle), (heat, cool), (cool, heat), (idle, idle), (heat, heat), (cool, cool)):
            self.assertIn(change, seen)
        held = [d for d, a in zip(self.day, self.python) if a[0] and d[2] > d[0]]
        self.assertGreater(len(held), 20)  # the call stays on above the setpoint, inside the band

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_javascript(self):
        done = subprocess.run(["node", "-e", NODE, str(CONTROLLER / "thermostat_core.js")], input=json.dumps(self.day), capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), self.python)

    def test_an_exported_fmu(self):
        if not FMU.is_file():
            self.skipTest(f"FMU parity is NOT verified here: {FMU.name} is missing. Export it with labs/tutorial02/export_fmu.py or set TWIN_TEST_FMU")
        try:
            backend = service.make_backend("fmu", str(FMU))
        except service.ControllerError as exc:
            if "FMPy" in str(exc):
                self.skipTest("FMU parity is NOT verified here: FMPy is not installed")
            raise
        try:
            answers = [backend.decide({}, *row) for row in self.day]
        finally:
            backend.close()
        print(f"\nFMU parity: {len(answers)} steps, FMU sha256 {hashlib.sha256(FMU.read_bytes()).hexdigest()[:16]}", file=sys.stderr)
        self.assertEqual([[a["heating"], a["cooling"]] for a in answers], self.python)


if __name__ == "__main__":
    unittest.main()
