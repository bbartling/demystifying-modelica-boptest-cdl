"""The shared CDL thermostat gives the same answers in every copy: thermostat_core.js, the packaged Normal Framework
hook, the Python controller service, and the FMU backend fails clearly when it can not run."""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repo_paths import APP as EPLUS_APP, COURSE, LABS

CONTROLLER = EPLUS_APP / "controller"
VECTORS = json.loads((CONTROLLER / "vectors.json").read_text(encoding="utf-8"))
HEAT, COOL = VECTORS["setpoints_c"]["heat"], VECTORS["setpoints_c"]["cool"]

spec = importlib.util.spec_from_file_location("controller_service", CONTROLLER / "controller_service.py")
service = importlib.util.module_from_spec(spec)
spec.loader.exec_module(service)


def python_answers() -> dict:
    out = {"thermostat": [], "commands": [], "prove": []}
    for v in VECTORS["thermostat"]:
        answer = service.step({"memory": v["memory"], "heat_sp_c": HEAT, "cool_sp_c": COOL, "zone_temp_c": v["zone_temp_c"]})
        out["thermostat"].append(answer["memory"])
    for v in VECTORS["commands"]:
        out["commands"].append(service.commands(v["call"], HEAT, COOL, v["fan"]))
    for v in VECTORS["prove"]:
        out["prove"].append(service.prove_response(v["applied"], v["held_minutes"], v["points"]))
    return out


def expected() -> dict:
    return {kind: [v["expect"] for v in VECTORS[kind]] for kind in ("thermostat", "commands", "prove")}


class ControllerParity(unittest.TestCase):
    def test_vectors_cover_every_case(self):
        names = " | ".join(v["name"] for kind in ("thermostat", "commands", "prove") for v in VECTORS[kind])
        for wanted in ("heating call", "heating deadband hold", "heating off", "cooling call", "cooling deadband hold", "cooling off",
                       "fan auto", "fan on", "waiting", "heat pass", "heat fail", "cool pass", "cool fail", "idle pass", "idle fail"):
            self.assertIn(wanted, names)

    def test_python_cdl_backend_matches_vectors(self):
        self.assertEqual(python_answers(), expected())

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_javascript_copies_match_vectors(self):
        done = subprocess.run(["node", str(ROOT / "tests" / "js" / "controller_parity.test.js")], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_http_step_matches_vectors(self):
        proc = subprocess.Popen([sys.executable, str(CONTROLLER / "controller_service.py"), "--serve", "--host", "127.0.0.1", "--port", "0"],
                                stdout=subprocess.PIPE, text=True)
        try:
            port = int(proc.stdout.readline().rsplit(":", 1)[1])
            self.assertEqual(json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=10)), {"ok": True, "backend": "cdl"})
            got = []
            for v in VECTORS["thermostat"]:
                body = json.dumps({"memory": v["memory"], "heat_sp_c": HEAT, "cool_sp_c": COOL, "zone_temp_c": v["zone_temp_c"]}).encode()
                req = urllib.request.Request(f"http://127.0.0.1:{port}/step", body, {"Content-Type": "application/json"})
                got.append(json.load(urllib.request.urlopen(req, timeout=10))["memory"])
            self.assertEqual(got, expected()["thermostat"])
            bad = urllib.request.Request(f"http://127.0.0.1:{port}/step", b"{}", {"Content-Type": "application/json"})
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(bad, timeout=10)
            self.assertEqual(caught.exception.code, 400)
        finally:
            proc.terminate()
            proc.wait(10)
            proc.stdout.close()

    def test_fmu_backend_missing_file_is_a_clear_error(self):
        with self.assertRaisesRegex(service.ControllerError, "FMU not found"):
            service.make_backend("fmu", str(CONTROLLER / "no-such-controller.fmu"))
        with self.assertRaisesRegex(service.ControllerError, "needs --fmu"):
            service.make_backend("fmu", None)
        done = subprocess.run([sys.executable, str(CONTROLLER / "controller_service.py"), "--backend", "fmu"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn("needs --fmu", done.stderr)

    def test_fmu_backend_without_fmpy_is_a_clear_error(self):
        stub = CONTROLLER / "vectors.json"  # any existing file stands in for an FMU; FMPy is looked up before it is read
        saved = sys.modules.get("fmpy", "missing")
        sys.modules["fmpy"] = None  # import fmpy raises ImportError
        try:
            with self.assertRaisesRegex(service.ControllerError, "needs FMPy"):
                service.make_backend("fmu", str(stub))
        finally:
            if saved == "missing":
                sys.modules.pop("fmpy", None)
            else:
                sys.modules["fmpy"] = saved

    def test_example_cli_uses_the_service(self):
        sys.path.insert(0, str(EPLUS_APP / "examples"))
        import cdl_controller

        self.assertEqual(Path(cdl_controller.controller_service.__file__).resolve(), (CONTROLLER / "controller_service.py").resolve())
        self.assertEqual(cdl_controller.commands(20, 22, True, False), {"heating_setpoint_c": 22.0, "cooling_setpoint_c": 24.0, "unit_enable": 1})


if __name__ == "__main__":
    unittest.main()
