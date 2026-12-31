"""One form for every step, and a report that can also say: leave it alone."""
from __future__ import annotations

import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path[:0] = [str(APP), str(APP / "examples" / "buildings")]
import make  # noqa: E402
from twin_server import engineering, idf, physics  # noqa: E402

ROOT = Path(os.environ.get("ENERGYPLUS_DIR") or r"C:\EnergyPlusV26-1-0")
HAS_EP = (ROOT / ("energyplus.exe" if os.name == "nt" else "energyplus")).is_file() and (ROOT / "Energy+.schema.epJSON").is_file()
TOPICS = {"conduction_ctf", "conduction_condfd", "moisture_empd", "moisture_hamt", "convection_inside", "convection_outside", "solar_distribution", "zone_air_integration", "zone_timestep", "sizing_timestep"}
MELTS = "\n  MaterialProperty:PhaseChange, Board, 0, -20, 1000, 21, 40000, 23, 240000, 60, 290000;\n"


@unittest.skipUnless(HAS_EP, "EnergyPlus is not installed")
class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sch, cls.shop, cls.office = idf.schema(ROOT), make.workshop(1), make.office(ROOT, floors=2)

    def steps(self, text, **more):
        return {s["id"]: s for s in engineering.report(text, self.sch, **more)["steps"]}

    def test_every_step_has_every_part(self):
        for text in (self.shop, self.office):
            doc = engineering.report(text, self.sch)
            self.assertLessEqual(TOPICS, {s["id"] for s in doc["steps"]})
            lines = text.splitlines()
            for s in doc["steps"]:
                with self.subTest(s["id"]):
                    self.assertEqual({"id", "kind", "decision", "reason", "objects", "more_objects", "evidence", "confidence", "engine", "assumptions", "units", "references", "proposed_change", "prerequisites", "rollback", "proof_of_effect", "leave_alone_when"}, set(s))
                    self.assertIn(s["kind"], engineering.KINDS)
                    self.assertIn(s["decision"], engineering.DECISIONS)
                    self.assertTrue(s["reason"] and s["confidence"]["why"] and s["leave_alone_when"] and s["rollback"])
                    self.assertEqual(s["engine"]["version"], "26.1")
                    for o in s["objects"]:
                        if o["line"]:
                            self.assertIn(o["object"].casefold(), "\n".join(lines[o["line"] - 1:o["line"] + 1]).casefold())

    def test_an_ordinary_model_is_left_alone(self):
        got = self.steps(self.shop)
        self.assertEqual({got[t]["decision"] for t in TOPICS}, {"leave"})
        self.assertTrue(all(got[t]["proposed_change"] is None for t in TOPICS))

    def test_a_layer_that_should_melt_is_not_left_alone(self):
        got = self.steps(self.shop + MELTS)["conduction_ctf"]
        self.assertEqual(got["decision"], "try_in_a_copy")
        self.assertEqual([c["value"] for c in got["proposed_change"]["changes"]], ["ConductionFiniteDifference", 20])
        changed = physics.preview(self.shop + MELTS, got["proposed_change"]["changes"])["idf"]  # the proposal can be applied as it stands
        after = self.steps(changed)
        self.assertEqual((after["conduction_condfd"]["decision"], after["conduction_ctf"]["decision"]), ("leave", "leave"))

    def test_an_expensive_method_without_a_reason(self):
        slow = physics.preview(self.shop, [{"id": "conduction", "value": "ConductionFiniteDifference"}, {"id": "timestep", "value": 20}])["idf"]
        got = self.steps(slow)["conduction_condfd"]
        self.assertEqual(got["decision"], "try_in_a_copy")
        self.assertEqual(got["proposed_change"]["changes"], [{"id": "conduction", "value": "ConductionTransferFunction"}])

    def test_moisture_without_its_data_asks(self):
        wet = re.sub(r"(HeatBalanceAlgorithm)", r"\1", self.shop) + "\n  HeatBalanceAlgorithm, MoisturePenetrationDepthConductionTransferFunction;\n"
        got = self.steps(wet)["moisture_empd"]
        self.assertEqual(got["decision"], "ask")
        self.assertTrue(got["prerequisites"])
        self.assertIsNone(got["proposed_change"])

    def test_a_long_step(self):
        two = physics.preview(self.shop, [{"id": "timestep", "value": 2}])["idf"]
        got = self.steps(two)["zone_timestep"]
        self.assertEqual((got["decision"], got["proposed_change"]["changes"]), ("try_in_a_copy", [{"id": "timestep", "value": 6}]))

    def test_autosized_equipment_belongs_to_its_step(self):
        self.assertEqual(self.steps(self.shop)["sizing_timestep"]["objects"], [])
        got = self.steps(self.office)["sizing_timestep"]
        self.assertGreater(len(got["objects"]), 20)
        self.assertEqual((got["decision"], got["units"]), ("leave", "minutes"))

    def test_methods_are_not_calibration(self):
        for s in engineering.report(self.office, self.sch)["steps"]:
            if s["kind"] in ("method", "numerics"):
                self.assertNotRegex(s["reason"] + str(s["proof_of_effect"]), r"(?i)\bbill|calibrat")
            if s["kind"] in ("hvac", "calibration"):
                self.assertIsNone(s["proposed_change"])

    def test_through_http(self):
        from fastapi.testclient import TestClient
        from twin_server.api import create_app
        from twin_server.eplus_adapter import EnergyPlusAdapter
        with TestClient(create_app(EnergyPlusAdapter(ROOT), max_runs=1)) as c:
            got = c.get("/api/model/engineering-report")
            self.assertEqual(got.status_code, 200, got.text)
            self.assertEqual(got.json()["format"], engineering.FORMAT)
            self.assertEqual(c.get("/api/model/engineering-report", params={"experiment_id": "00000000-0000-4000-8000-000000000000"}).status_code, 404)


if __name__ == "__main__":
    unittest.main()
