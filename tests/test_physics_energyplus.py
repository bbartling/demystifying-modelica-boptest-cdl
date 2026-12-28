"""The physics catalog and experiments against a real EnergyPlus 26.1. Skipped where it is not installed."""
from __future__ import annotations

import csv
import io
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))

from fastapi.testclient import TestClient  # noqa: E402
from twin_server import checks, idf, model, physics, study  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402

HOUSE = model.calibrated_idf()
TWO_ZONE = (APP / "examples" / "two_zone" / "two_zone.idf").read_text(encoding="utf-8")
ADAPTER = EnergyPlusAdapter()
READY = ADAPTER.health().ok
LIST_ACTUATORS = """
import sys
from pathlib import Path
root, text, weather, out = sys.argv[1:5]
sys.path.insert(0, root)
from pyenergyplus.api import EnergyPlusAPI
api = EnergyPlusAPI()
state = api.state_manager.new_state()
api.runtime.set_console_output_status(state, False)
def ready(s):
    if api.exchange.api_data_fully_ready(s) and not (Path(out) / "api.csv").exists():
        (Path(out) / "api.csv").write_bytes(api.exchange.list_available_api_data_csv(s))
        api.runtime.stop_simulation(s)
api.runtime.callback_begin_zone_timestep_before_set_current_weather(state, ready)
api.runtime.run_energyplus(state, ["-w", weather, "-d", out, text])
"""


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed here")
class CatalogTests(unittest.TestCase):
    def test_names_choices_defaults_and_limits_are_those_of_this_energyplus(self):
        sch = idf.schema(ADAPTER.root)
        for s in physics.catalog()["settings"]:
            with self.subTest(s["id"]):
                kind = sch.name(s["object"])
                self.assertEqual(kind, s["object"])
                self.assertEqual(sch.index_of(kind, s["field"]), s["index"])
                spec = sch.props(kind)[s["field"]]
                if s["type"] == "choice" and s["id"] != "timestep":
                    known = [c for c in spec.get("enum") or [c for v in spec.get("anyOf", ()) for c in v.get("enum", ())] if c != ""]
                    self.assertEqual(s["choices"], known)
                self.assertEqual(s["default"], spec.get("default"))
                self.assertEqual(s["units"], spec.get("units"))
                self.assertEqual(s["low"], spec.get("minimum", spec.get("exclusiveMinimum")))
                self.assertEqual(s["high"], spec.get("maximum", spec.get("exclusiveMaximum")))
                self.assertEqual((s["low_exclusive"], s["high_exclusive"]), ("exclusiveMinimum" in spec, "exclusiveMaximum" in spec))

    def test_shipped_examples_have_no_false_errors(self):
        """These models of the EnergyPlus team run, so an error here would be a mistake of a rule."""
        names = ("HAMT_DailyProfileReport", "HAMT_HourlyProfileReport", "1ZoneUncontrolledFourAlgorithms", "1ZoneUncontrolledCondFDWithVariableKat24C", "AirflowNetwork_Simple_House", "AirflowNetwork_Simple_SmallOffice",
                 "RoomAirflowNetwork", "UserDefinedRoomAirPatterns", "MoistureMaterials")
        seen = 0
        for name in names:
            path = ADAPTER.root / "ExampleFiles" / f"{name}.idf"
            if path.is_file():
                seen += 1
                with self.subTest(name):
                    found = physics.compatibility(physics.Reading(idf.Model(path.read_text(encoding="latin-1"))))
                    self.assertEqual([f for f in found if f["severity"] == "error"], [])
                    if name.startswith("AirflowNetwork_Simple"):
                        self.assertNotIn("simple-flows-ignored", {f["code"] for f in found})
        self.assertGreater(seen, 5)

    def test_weather_actuators_exist_in_a_running_model(self):
        with tempfile.TemporaryDirectory() as folder:
            text, weather = Path(folder, "in.idf"), Path(folder, "in.epw")
            text.write_text(study.period_text(HOUSE, (1, 1), 1), encoding="utf-8")
            weather.write_bytes(ADAPTER.weather())
            subprocess.run([sys.executable, "-c", LIST_ACTUATORS, str(ADAPTER.root), str(text), str(weather), folder], check=True, timeout=120, capture_output=True)
            rows = list(csv.reader(io.StringIO(Path(folder, "api.csv").read_text(encoding="utf-8", errors="replace"))))
        real = {r[2].strip().casefold() for r in rows if len(r) > 3 and r[0] == "Actuator" and r[1] == "Weather Data"}
        self.assertTrue(real)
        inputs = physics.catalog()["weather_inputs"]
        self.assertEqual({w["actuator"][1].casefold() for w in inputs if w["actuator"] and w["actuator"][0] == "Weather Data"}, real)
        self.assertTrue(all(bool(w["actuator"]) == w["runtime"] for w in inputs))


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed here")
class ProfileTests(unittest.TestCase):
    def test_every_usable_profile_really_simulates(self):
        for label, text in (("house", HOUSE), ("two zones", TWO_ZONE)):
            usable = [p["id"] for p in physics.describe(text)["profiles"] if p["usable"]]
            self.assertGreaterEqual(len(usable), 7)
            cases = [(p, study.period_text(physics.preview(text, [], p)["idf"], (7, 1), 2)) for p in usable]
            for name, result in study.run_cases(cases, ADAPTER.weather(), ADAPTER).items():
                with self.subTest(label, profile=name):
                    self.assertNotIn("error", result)
                    self.assertEqual(result["log"]["severe"], 0, result["log"]["messages"])

    def test_energyplus_uses_the_conduction_method_that_the_rules_expect(self):
        """Groups, and which choice wins, compared surface by surface with the report of EnergyPlus."""
        house = idf.Model(study.period_text(HOUSE, (7, 1), 1))
        surfaces = list(house.all("BuildingSurface:Detailed"))
        floor = next(i for i in surfaces if i.get(1).casefold() == "floor")
        walls = ",".join(i.get(0) for i in surfaces if i.get(1).casefold() == "wall")
        kind = "SurfaceProperty:HeatTransferAlgorithm"
        group = lambda name: f"{kind}:MultipleSurface,g,{name},{physics.CONDFD};\n"
        ground = house.set(floor, 5, "Ground").text
        cases = {name: ground + group(name) for name in ("AllExteriorFloors", "AllGroundContactSurfaces", "AllExteriorWalls", "AllInteriorFloors")}
        cases["AllExteriorSurfaces"] = house.text + group("AllExteriorSurfaces")
        cases["list after group"] = house.text + group("AllExteriorWalls") + f"{kind}:SurfaceList,l,{physics.CTF},{walls};\n"
        cases["group after one"] = house.text + group("AllExteriorWalls") + "".join(f"{kind},{w},{physics.CTF};\n" for w in walls.split(","))

        def used(text: str) -> dict[str, str]:
            with tempfile.TemporaryDirectory() as folder:
                Path(folder, "in.idf").write_text(text + "\nOutput:Surfaces:List,Details;\n", encoding="utf-8")
                Path(folder, "in.epw").write_bytes(ADAPTER.weather())
                program = Path(ADAPTER.root) / ("energyplus.exe" if sys.platform == "win32" else "energyplus")
                subprocess.run([str(program), "-w", str(Path(folder, "in.epw")), "-d", folder, str(Path(folder, "in.idf"))], check=True, timeout=120, capture_output=True)
                rows = [[c.strip() for c in line.split(",")] for line in Path(folder, "eplusout.eio").read_text(encoding="utf-8", errors="replace").splitlines()]
            return {r[1].casefold(): next(c for c in r if c.startswith(("CTF", "CondFD"))) for r in rows if r[0] == "HeatTransfer Surface"}
        with ThreadPoolExecutor(4) as pool:
            reports = dict(zip(cases, pool.map(used, cases.values())))
        for name, text in cases.items():
            with self.subTest(name):
                expected = {n.casefold(): "CondFD" if methods == {physics.CONDFD} else "CTF" for n, _, methods in physics.Reading(idf.Model(text)).surfaces()}
                self.assertEqual({n: m.split(" ")[0] for n, m in reports[name].items() if n in expected}, expected)
        self.assertIn("CondFD", " ".join(reports["AllExteriorFloors"].values()))

    def test_a_crash_of_energyplus_is_a_report(self):
        """EnergyPlus 26.1 for Windows ends with an access violation when a group gives every surface finite differences and one lies on the ground."""
        house = idf.Model(HOUSE)
        floor = next(i for i in house.all("BuildingSurface:Detailed") if i.get(1).casefold() == "floor")
        text = house.set(floor, 5, "Ground").text + f"\nSurfaceProperty:HeatTransferAlgorithm:MultipleSurface,g,AllExteriorSurfaces,{physics.CONDFD};\n"
        report = checks.verify(text, ADAPTER)
        if report["ok"]:
            self.skipTest("this build of EnergyPlus does not crash here")
        self.assertIn("simulation-failed", {f["code"] for f in report["findings"]})

    def test_every_choice_of_the_main_settings_simulates(self):
        cases = []
        for key in ("inside_convection", "outside_convection", "zone_air", "terrain", "solar", "shadow_update"):
            for value in physics.setting(key)["choices"]:
                if value not in ("ASTMC1340",):  # attics only
                    cases.append((f"{key}={value}", study.period_text(physics.preview(HOUSE, [{"id": key, "value": value}])["idf"], (7, 1), 1)))
        for name, result in study.run_cases(cases, ADAPTER.weather(), ADAPTER).items():
            with self.subTest(name):
                self.assertNotIn("error", result)

    def test_too_few_steps_for_finite_differences_are_raised_by_energyplus(self):
        text = physics.preview(HOUSE, [{"id": "conduction", "value": "ConductionFiniteDifference"}])["idf"]
        said = next(f["answer"] for f in physics.describe(text)["facts"] if f["id"] == "timestep")
        result = study.run_cases([("a", study.period_text(text, (7, 1), 1))], ADAPTER.weather(), ADAPTER)["a"]
        self.assertEqual(result["steps_per_hour"], said["yearly_study_per_hour"])


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed here")
class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = TestClient(create_app(ADAPTER))
        cls.c.__enter__()
        cls.addClassCleanup(cls.c.__exit__, None, None, None)

    def wait(self, response) -> dict:
        self.assertEqual(response.status_code, 202, response.text)
        end = time.monotonic() + 240
        while time.monotonic() < end:
            doc = self.c.get(f"/api/experiments/{response.json()['id']}").json()
            if doc["state"] not in ("queued", "running"):
                return doc
            time.sleep(0.05)
        self.fail("the experiment did not end")

    def test_an_experiment_beside_a_live_run(self):
        before = self.c.get("/api/model/history").json()
        run = self.c.post("/api/runs", json={"clock_mode": "external", "config": {"start_at": "07-21T12:00"}}).json()["run_id"]
        body = {"start": [7, 1], "days": 3, "cases": [{"name": "60"}, {"name": "same"}, {"name": "coarse", "changes": [{"id": "timestep", "value": 1}]},
                                                      {"name": "hamt", "changes": [{"id": "conduction", "value": "CombinedHeatAndMoistureFiniteElement"}]}]}
        doc = self.wait(self.c.post("/api/experiments", json=body))
        self.assertEqual(doc["state"], "done", doc["error"])
        rows = {c["name"]: c for c in doc["result"]["cases"]}
        self.assertEqual(rows["same"]["difference"]["zone_temperature_k"]["ZONE ONE"]["max"], 0)
        self.assertGreater(rows["coarse"]["difference"]["zone_temperature_k"]["ZONE ONE"]["rmse"], 0)
        self.assertEqual((rows["coarse"]["steps_per_hour"], rows["hamt"]["state"]), (1, "blocked"))
        for key in ("memory_mb", "ms_per_simulated_minute", "runtime_s", "hvac_starts"):
            self.assertIsNotNone(rows["60"][key], key)
        self.assertEqual(self.c.get("/api/model/history").json(), before)
        self.assertEqual(self.c.post(f"/api/runs/{run}/advance", json={"steps": 2, "wait": True}).status_code, 200)
        self.c.post(f"/api/runs/{run}/stop")

    def test_bills_can_not_tell_three_loads_apart(self):
        names = {i.kind.casefold(): i.get(0) for i in idf.Model(HOUSE).all("Lights", "ElectricEquipment", "ZoneInfiltration:DesignFlowRate")}
        parameters = [{"id": "lights", "object": "Lights", "name": names["lights"], "field": "watts_per_floor_area", "low": 2, "high": 16},
                      {"id": "plugs", "object": "ElectricEquipment", "name": names["electricequipment"], "field": "watts_per_floor_area", "low": 1, "high": 15},
                      {"id": "leakage", "object": "ZoneInfiltration:DesignFlowRate", "name": names["zoneinfiltration:designflowrate"], "field": "air_changes_per_hour", "low": 0.1, "high": 1.5}]
        doc = self.wait(self.c.post("/api/calibration/identifiability", json={"tier": 0, "parameters": parameters}))
        self.assertEqual(doc["state"], "done", doc["error"])
        result = doc["result"]
        self.assertEqual(result["simulations"], 7)
        self.assertLessEqual(len(result["fit"]), 2)
        self.assertFalse(result["gate"]["ok"])
        self.assertNotEqual("lights" in result["fit"], "plugs" in result["fit"])
        self.assertGreater(abs(result["similarity"][0][1]), 0.95)
        bad = [{**parameters[0], "field": "no_such_field"}]
        self.assertEqual(self.c.post("/api/calibration/identifiability", json={"parameters": bad}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
