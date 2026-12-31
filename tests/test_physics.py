"""Physics settings, sensor models and identifiability. Runs without EnergyPlus; test_energyplus_service.py has the simulated part."""
from __future__ import annotations

import dataclasses
import math
import random
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))

from adapter_contract import FirstOrderLagAdapter  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from twin_server import experiments, identifiability, idf, model, physics, study, uncertainty  # noqa: E402
from twin_server.api import create_app  # noqa: E402

HOUSE = model.calibrated_idf()
TWO_ZONE = (APP / "examples" / "two_zone" / "two_zone.idf").read_text(encoding="utf-8")


def codes(text: str) -> dict[str, str]:
    return {f["code"]: f["severity"] for f in physics.describe(text)["findings"]}


def fact(text: str, key: str):
    return next(f["answer"] for f in physics.describe(text)["facts"] if f["id"] == key)


class CatalogTests(unittest.TestCase):
    def test_every_setting_says_what_an_engineer_needs(self):
        doc = physics.catalog()
        ids = [s["id"] for s in doc["settings"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(doc["sections"]), 10)
        for s in doc["settings"]:
            with self.subTest(s["id"]):
                for key in ("name", "object", "field", "explanation", "applies", "limitations", "cost", "numerics", "source"):
                    self.assertTrue(s[key], key)
                self.assertIn(s["section"], {x["id"] for x in doc["sections"]})
                self.assertEqual(s["type"] == "choice", bool(s["choices"]))
                if s["type"] == "choice" and s["default"] is not None:
                    self.assertIn(s["default"], s["choices"])

    def test_profiles_use_only_known_editable_settings(self):
        self.assertEqual(len(physics.catalog()["profiles"]), 13)
        for p in physics.catalog()["profiles"]:
            for key, value in p["settings"].items():
                with self.subTest(p["id"], setting=key):
                    s = physics.setting(key)
                    self.assertTrue(s["editable"])
                    physics._checked(s, value)


class DescriptionTests(unittest.TestCase):
    def test_declared_default_and_effective_values_are_apart(self):
        doc = physics.describe(HOUSE)
        rows = {s["id"]: s for sec in doc["sections"] for s in sec["settings"]}
        self.assertEqual((rows["timestep"]["declared"], rows["timestep"]["effective"]), (4, 60))
        self.assertIn("live runs", rows["timestep"]["why"])
        self.assertEqual((rows["inside_convection"]["declared"], rows["inside_convection"]["value"], rows["inside_convection"]["from"]), (None, "TARP", "default"))
        self.assertIsNone(doc["matches_calibrated"])  # the text alone does not decide it
        self.assertEqual(doc["findings"], [])

    def test_facts_follow_the_text(self):
        self.assertEqual(fact(HOUSE, "heat_balance"), "ConductionTransferFunction")
        changed = HOUSE + "\nHeatBalanceAlgorithm,ConductionFiniteDifference;\n"
        self.assertEqual(fact(changed, "heat_balance"), "ConductionFiniteDifference")
        self.assertEqual(fact(changed, "timestep"), {"declared_per_hour": 4, "yearly_study_per_hour": 20, "live_per_hour": 60})
        self.assertIsNone(physics.describe(changed)["matches_calibrated"])

    def test_flows_are_kept_apart(self):
        doc = physics.describe(TWO_ZONE)["airflow"]
        self.assertFalse(doc["network_active"])
        self.assertEqual([len(z["infiltration"]) for z in doc["zones"]], [1, 1])

    def test_incompatible_physics_is_found(self):
        for extra, code, severity in (
            ("HeatBalanceAlgorithm,CombinedHeatAndMoistureFiniteElement;", "hamt-data-missing", "error"),
            ("HeatBalanceAlgorithm,MoisturePenetrationDepthConductionTransferFunction;", "moisture-data-missing", "error"),
            ("HeatBalanceAlgorithm,ConductionFiniteDifference;", "condfd-without-need", "info"),
            ("SurfaceConvectionAlgorithm:Outside,SimpleCombined;", "combined-coefficient", "warning"),
            ("SurfaceConvectionAlgorithm:Inside,ASTMC1340;", "attic-only", "warning"),
            ("ZoneCapacitanceMultiplier:ResearchSpecial,Mass,,8;", "capacitance-multiplier", "warning"),
            ("RoomAirModelType,R,ZONE ONE,ThreeNodeDisplacementVentilation,Direct;", "room-air-settings-missing", "error"),
            ("ZoneInfiltration:DesignFlowRate,Second,ZONE ONE,,AirChanges/Hour,,,,0.2;", "infiltration-twice", "warning"),
            ("AirflowNetwork:SimulationControl,Net,MultizoneWithoutDistribution;", "simple-flows-ignored", "warning"),
        ):
            with self.subTest(code):
                self.assertEqual(codes(HOUSE + "\n" + extra + "\n").get(code), severity)

    def test_moisture_rules_look_only_at_the_surfaces_with_that_method(self):
        first = physics.Reading(idf.Model(HOUSE))
        floor = next(i for i in first.m.all("BuildingSurface:Detailed") if i.get(1).casefold() == "floor")
        inner = first.layers[floor.get(2).casefold()][-1]
        data = f"\nMaterialProperty:MoisturePenetrationDepth:Settings,{inner},8,0.01,1,0.01,1;\n"
        only_floor = HOUSE + data + f"SurfaceProperty:HeatTransferAlgorithm,{floor.get(0)},{physics.EMPD};\n"
        self.assertNotIn("moisture-data-missing", codes(only_floor))
        self.assertEqual(codes(HOUSE + data + f"HeatBalanceAlgorithm,{physics.EMPD};\n")["moisture-data-missing"], "error")  # this crashes EnergyPlus 26.1
        profile = next(p for p in physics.describe(HOUSE + data)["profiles"] if p["id"] == "moisture")
        self.assertFalse(profile["usable"])
        hamt = f"SurfaceProperty:HeatTransferAlgorithm,{floor.get(0)},{physics.HAMT};\n"
        self.assertEqual(codes(HOUSE + hamt)["hamt-data-missing"], "error")
        self.assertEqual(fact(HOUSE + hamt, "timestep")["yearly_study_per_hour"], 4)  # EnergyPlus raises it for finite differences only

    def test_a_group_choice_reaches_only_its_surfaces(self):
        m = physics.Reading(idf.Model(HOUSE + "\nSurfaceProperty:HeatTransferAlgorithm:MultipleSurface,x,AllExteriorWalls,ConductionFiniteDifference;\n"))
        kinds = {i.get(0): (i.get(1).casefold(), i.get(5).casefold()) for i in m.m.all("BuildingSurface:Detailed")}
        chosen = {name for name, _, methods in m.surfaces() if methods == {physics.CONDFD}}
        self.assertEqual(chosen, {n for n, k in kinds.items() if k == ("wall", "outdoors")})
        self.assertTrue(chosen)

    def test_ground_and_foundation_count_as_exterior(self):
        floor = next(i for i in idf.Model(HOUSE).all("BuildingSurface:Detailed") if i.get(1).casefold() == "floor")
        for outside, ground in (("Ground", True), ("Foundation", False), ("OtherSideCoefficients", False), ("Outdoors", False)):
            fields = list(floor.fields)
            fields[5] = outside
            names = physics._groups("BuildingSurface:Detailed", dataclasses.replace(floor, fields=fields))
            self.assertEqual(names, {"allexteriorsurfaces", "allexteriorfloors"} | ({"allgroundcontactsurfaces"} if ground else set()), outside)

    def test_the_later_kind_of_choice_wins(self):
        wall = next(i for i in idf.Model(HOUSE).all("BuildingSurface:Detailed") if i.get(1).casefold() == "wall" and i.get(5).casefold() == "outdoors")
        name, built = wall.get(0), wall.get(2)
        lines = ((f"SurfaceProperty:HeatTransferAlgorithm,{name},{physics.CONDFD};", physics.CONDFD),
                 (f"SurfaceProperty:HeatTransferAlgorithm:MultipleSurface,g,AllExteriorWalls,{physics.EMPD};", physics.EMPD),
                 (f"SurfaceProperty:HeatTransferAlgorithm:SurfaceList,l,{physics.CTF},{name};", physics.CTF),
                 (f"SurfaceProperty:HeatTransferAlgorithm:Construction,c,{physics.CONDFD},{built};", physics.CONDFD))
        text = HOUSE
        for line, wins in lines:
            text += "\n" + line
            self.assertEqual({n: m for n, _, m in physics.Reading(idf.Model(text)).surfaces()}[name], {wins}, line)

    def test_a_network_that_works_with_the_fan_only_keeps_simple_flows(self):
        text = HOUSE + "\nAirflowNetwork:SimulationControl,net,%s;\n"
        self.assertIn("simple-flows-ignored", codes(text % "MultizoneWithoutDistribution"))
        self.assertEqual(codes(text % "MultizoneWithDistributionOnlyDuringFanOperation"), {"simple-flows-fan-off": "info"})

    def test_a_change_without_effect_is_said(self):
        flow = HOUSE.replace("AirChanges/Hour", "Flow/Zone")
        self.assertNotEqual(flow, HOUSE)
        name = next(i for i in idf.Model(HOUSE).all("ZoneInfiltration:DesignFlowRate")).get(0)
        change = [{"id": "infil_ach", "name": name, "value": 3.0}]
        self.assertIn("change-without-effect", {f["code"] for f in physics.preview(flow, change)["findings"]})
        self.assertNotIn("change-without-effect", {f["code"] for f in physics.preview(HOUSE, change)["findings"]})
        days = [{"id": "shadow_update", "value": "Timestep"}, {"id": "shadow_days", "value": 7}]
        self.assertIn("change-without-effect", {f["code"] for f in physics.preview(HOUSE, days)["findings"]})

    def test_choices_of_one_zone_are_checked(self):
        zone = next(iter(idf.Model(HOUSE).all("Zone"))).get(0)
        doc = physics.preview(HOUSE, [{"id": "zone_outside_convection", "name": zone, "value": "SimpleCombined"}])
        self.assertIn("combined-coefficient", {f["code"] for f in doc["findings"]})

    def test_phase_change_needs_finite_differences(self):
        layer = next(i for i in physics.Reading(physics.idf.Model(HOUSE)).used)
        text = HOUSE + f"\nMaterialProperty:PhaseChange,{layer},0,-20,0.1,22,18000,28,45000;\n"
        self.assertIn("phase-change-ignored", codes(text))
        self.assertNotIn("phase-change-ignored", codes(text + "HeatBalanceAlgorithm,ConductionFiniteDifference;\n"))
        self.assertNotIn("condfd-without-need", codes(text + "HeatBalanceAlgorithm,ConductionFiniteDifference;\n"))


class ChangeTests(unittest.TestCase):
    def test_a_change_touches_nothing_else(self):
        p = physics.preview(HOUSE, [{"id": "max_warmup", "value": 40}])
        self.assertEqual(sum(a != b for a, b in zip(HOUSE.splitlines(), p["idf"].splitlines())), 1)
        self.assertTrue(p["changed"] and not p["blocked"])
        self.assertEqual(p["changes"][0]["from"], 25)

    def test_the_default_written_out_is_no_change(self):
        p = physics.preview(HOUSE, [{"id": "inside_convection", "value": "tarp"}])
        self.assertFalse(p["changed"])
        self.assertEqual(p["idf"], HOUSE)

    def test_one_object_of_several(self):
        name = physics.describe(TWO_ZONE)["airflow"]["zones"][1]["infiltration"][0]
        p = physics.preview(TWO_ZONE, [{"id": "infil_c", "name": name.upper(), "value": 0.1}])
        self.assertEqual(len([d for d in p["diff"] if d.startswith("+") and not d.startswith("+++")]), 1)

    def test_bad_values_are_named(self):
        for change, words in (({"id": "timestep", "value": 7}, "one of 1, 2"), ({"id": "min_hc", "value": -1}, "above 0"), ({"id": "min_hc", "value": float("nan")}, "a number"), ({"id": "nothing", "value": 1}, "no physics setting"),
                              ({"id": "infil_ach", "value": 1}, "needs the name"), ({"id": "infil_ach", "value": 1, "name": "x"}, "no ZoneInfiltration"), ({"id": "timestep", "value": 4, "name": "x"}, "takes no name"),
                              ({"id": "max_warmup", "value": 2.5}, "whole number"), ({"id": "room_air", "value": "Mixing", "name": "x"}, "only be read")):
            with self.subTest(change), self.assertRaisesRegex(ValueError, words):
                physics.change(HOUSE, [change])
        with self.assertRaisesRegex(ValueError, "twice"):
            physics.change(HOUSE, [{"id": "timestep", "value": 6}, {"id": "timestep", "value": 10}])

    def test_a_profile_without_its_objects_is_refused(self):
        with self.assertRaisesRegex(ValueError, "AirflowNetwork"):
            physics.preview(HOUSE, [], "natural")
        p = physics.preview(HOUSE, [{"id": "timestep", "value": 30}], "transient")
        self.assertEqual({c["id"]: c["to"] for c in p["changes"]}["timestep"], 30)


class UncertaintyTests(unittest.TestCase):
    def test_a_first_order_sensor_answers_like_the_formula(self):
        # A ramp of 1 K per step, tau of five steps: the exact answer is t - tau (1 - exp(-t / tau)).
        out = uncertainty.observe([float(i) for i in range(50)], 60, {"time_constant_s": 300})
        for i in (1, 7, 49):
            self.assertAlmostEqual(out[i], i - 5 * (1 - math.exp(-i / 5)), places=9)

    def test_delay_offset_and_rounding(self):
        self.assertEqual(uncertainty.observe([0, 1, 2, 3], 60, {"delay_s": 90}), [0, 0, 0.5, 1.5])
        self.assertEqual(uncertainty.observe([20.04, 20.06], 60, {"offset": 1, "resolution": 0.5}), [21, 21])

    def test_a_budget_adds_squares(self):
        doc = uncertainty.combine({"accuracy": 0.3, "resolution": {"value": 0.1, "given_as": "step"}, "solver": 0.4})
        self.assertAlmostEqual(doc["standard"], math.sqrt(0.3 ** 2 / 3 + 0.01 / 12 + 0.16))
        self.assertIn("weather", doc["missing"])
        for bad in ({"luck": 1}, {"accuracy": -1}, {"accuracy": True}, {"accuracy": {"value": 1, "given_as": "guess"}}):
            with self.subTest(bad), self.assertRaises(ValueError):
                uncertainty.combine(bad)

    def test_a_slow_sensor_is_not_a_fault(self):
        rng = random.Random(4)
        room = [20 + 3 * math.sin(i / 20) for i in range(300)]
        seen = [round(v + rng.gauss(0, 0.03), 1) for v in uncertainty.observe(room, 60, {"time_constant_s": 300})]
        budget = {"accuracy": 0.3, "resolution": 0.1}
        naive = uncertainty.residuals(seen, room, 60, budget)
        self.assertEqual(naive["verdict"], "sustained exceedance")
        self.assertGreater(naive["shift"]["seconds"], 0)
        self.assertIn("sensor response or transport delay", [c["cause"] for c in naive["possible_causes"]])
        self.assertEqual(uncertainty.residuals(seen, room, 60, budget, {"time_constant_s": 300})["verdict"], "within uncertainty")

    def test_no_fault_is_ever_named(self):
        doc = uncertainty.residuals([25.0] * 60, [20.0] * 60, 60, {"accuracy": 0.5})
        self.assertEqual((doc["verdict"], doc["attribution"]), ("sustained exceedance", None))
        self.assertGreater(len(doc["possible_causes"]), 1)
        self.assertTrue(all(c["test"] for c in doc["possible_causes"]))

    def test_a_misspelled_sensor_property_is_refused(self):
        with self.assertRaisesRegex(ValueError, "time_constant;"):
            uncertainty.observe([1.0, 2.0], 60, {"time_constant": 300})

    def test_a_short_difference_does_not_count(self):
        room = [20.0] * 100
        seen = [22.0 if 40 <= i < 50 else 20.0 for i in range(100)]
        self.assertEqual(uncertainty.residuals(seen, room, 60, {"accuracy": 0.5}, hold_s=900)["verdict"], "brief exceedance")
        self.assertEqual(uncertainty.residuals(seen, room, 60, {"accuracy": 0.5}, hold_s=600)["spans"][0]["duration_s"], 600)


class IdentifiabilityTests(unittest.TestCase):
    def test_eigenvalues_and_condition(self):
        self.assertAlmostEqual(identifiability.eigenvalues([[2, 1], [1, 2]])[0], 3)
        self.assertAlmostEqual(identifiability.condition([[1, 0], [0, 5]]), 1)
        self.assertEqual(identifiability.condition([[1, 1], [2, 2]]), math.inf)
        self.assertAlmostEqual(identifiability.condition([[1, 0], [math.sqrt(0.5), math.sqrt(0.5)]]), math.sqrt((1 + math.sqrt(0.5)) / (1 - math.sqrt(0.5))))

    def test_twins_and_weak_parameters_stay_fixed(self):
        load = [10.0] * 12
        leak = [9.0, 8, 6, 3, 1, 0, 0, 0, 1, 3, 6, 8]
        twin = [v * 1.01 for v in leak]
        weak = [0.01 * i for i in range(12)]
        doc = identifiability.analyse(["load", "leak", "u_value", "weak"], [load, leak, twin, weak], 0)
        rows = {p["id"]: p for p in doc["parameters"]}
        self.assertTrue(rows["load"]["eligible"])
        self.assertNotEqual(rows["leak"]["eligible"], rows["u_value"]["eligible"])
        self.assertIn("looks like", rows["leak"]["reason"] + rows["u_value"]["reason"])
        self.assertIn("too weak", rows["weak"]["reason"])
        self.assertGreater(rows["weak"]["remaining_uncertainty"], 0.9)

    def test_bills_never_support_many_parameters(self):
        rng = random.Random(1)
        columns = [[rng.gauss(0, 50) for _ in range(12)] for _ in range(10)]
        doc = identifiability.analyse([f"p{i}" for i in range(10)], columns, 0)
        self.assertEqual(len(doc["fit"]), 2)
        self.assertFalse(doc["gate"]["ok"])
        self.assertEqual(identifiability.gate(1, 365, 3)["allowed"], 4)

    def test_monthly_gas_counts_beside_hourly_electricity(self):
        result = {"monthly_kwh": {"electricity": [100.0] * 12, "gas": [50.0] * 12}, "hourly": {"electricity": [1.0] * 8760}, "series": {}}
        y, sigma, independent = identifiability.observations(result, 1, 0.05, 0.5)
        self.assertEqual((len(y), independent), (8772, 377))
        self.assertAlmostEqual(sigma[-1], 2.5)

    def test_a_straight_line_near_a_bound_is_not_bent(self):
        from unittest import mock
        text = HOUSE
        light = next(iter(idf.Model(text).all("Lights")))
        now = float(idf.Model(text).one("Lights").get(5))

        def simulate(cases, *_a, **_k):
            out = {}
            for name, case in cases:
                x = float(idf.Model(case).one("Lights").get(5))
                out[name] = {"monthly_kwh": {"electricity": [100 + 10 * x] * 12}, "case_sha256": "0"}
            return out
        row = {"id": "lights", "value": now, "points": [now - 0.1, now + 1.0], "prior_sd": 1.0}
        cases = [("base", text)] + [(f"lights|{side}", idf.Model(text).set(light, 5, repr(v)).text) for side, v in zip(("low", "high"), row["points"])]
        adapter = mock.Mock(root="x")
        with mock.patch.object(identifiability, "plan", return_value=([row], cases)), mock.patch.object(identifiability.study, "run_cases", simulate), mock.patch.object(identifiability.idf, "schema"):
            doc = identifiability.run(text, b"", adapter, [], 0, 0.05, 0.5, 1)
        self.assertAlmostEqual(doc["steps"][0]["nonlinearity"], 0, 6)

    def test_starting_points_are_repeatable_and_inside(self):
        rows = [{"id": "a", "low": 1, "high": 2}, {"id": "b", "low": -1, "high": 0}]
        points = identifiability.multistart(rows, 8)
        self.assertEqual(points, identifiability.multistart(rows, 8))
        self.assertTrue(all(1 < p["a"] < 2 and -1 < p["b"] < 0 for p in points))
        self.assertEqual(len({p["a"] for p in points}), 8)


class LabTests(unittest.TestCase):
    def test_impossible_plans_are_refused_before_anything_runs(self):
        body = {"start": (7, 1), "days": 2}
        for cases, words in (([{"name": "a"}], "2 to"), ([{"name": "a"}, {"name": "a"}], "own name"), ([{"name": "a", "changes": [{"id": "conduction", "value": "CombinedHeatAndMoistureFiniteElement"}]}, {"name": "b"}], "reference case")):
            with self.subTest(words), self.assertRaisesRegex(ValueError, words):
                experiments.plan(HOUSE, {**body, "cases": cases})
        self.assertEqual([c["name"] for c in experiments.plan(HOUSE, {**body, "cases": []})], ["reference", "60 per hour", "30 per hour", "20 per hour", "12 per hour", "6 per hour", "4 per hour"])

    def test_queue_limit_cancel_and_failure(self):
        lab, gate = experiments.Lab(None), threading.Event()
        self.addCleanup(lab.close)
        self.addCleanup(gate.set)
        first = lab.submit({}, lambda *_: gate.wait(20) and {})
        while lab.get(first["id"])["state"] == "queued":
            time.sleep(0.01)
        waiting = [lab.submit({}, lambda *_: 1 / 0) for _ in range(experiments.MAX_WAITING)]
        with self.assertRaises(experiments.Full):
            lab.submit({}, lambda *_: {})
        lab.cancel(waiting[0]["id"])
        gate.set()
        deadline = time.monotonic() + 10
        while lab.get(waiting[-1]["id"])["state"] in ("queued", "running") and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual([lab.get(d["id"])["state"] for d in (first, *waiting)], ["done", "cancelled", "failed", "failed", "failed"])
        self.assertIn("division", lab.get(waiting[1]["id"])["error"])

    def test_differences_have_no_percentage_of_nothing(self):
        def result(kwh, temps):
            return {"monthly_kwh": {"electricity": [kwh]}, "peak_w": {"electricity": {"w": 100.0}}, "series": ["zone_temperature_k|A"], "hourly": {"zone_temperature_k|A": temps}}
        d = study.differences(result(100, [20, 21]), result(110, [20, 24]))
        self.assertEqual(d["energy"]["electricity"]["difference_pct"], 10)
        self.assertEqual(d["zone_temperature_k"]["A"], {"max": 3, "mae": 1.5, "rmse": 2.1213, "bias": 1.5})
        self.assertIsNone(study.differences(result(0.2, []), result(5, []))["energy"]["electricity"]["difference_pct"])


class RouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = TestClient(create_app(FirstOrderLagAdapter()))
        cls.c.__enter__()
        cls.addClassCleanup(cls.c.__exit__, None, None, None)

    def test_reading_and_preview_store_nothing(self):
        before = self.c.get("/api/model/history").json()
        doc = self.c.get("/api/model/physics").json()
        self.assertEqual(len(doc["sections"]), 10)
        p = self.c.post("/api/model/physics/preview", json={"changes": [{"id": "timestep", "value": 6}]})
        self.assertEqual(p.status_code, 200, p.text)
        self.assertNotIn("idf", p.json())
        self.assertEqual(self.c.get("/api/model/history").json(), before)
        self.assertEqual(self.c.get("/api/model/physics?version=nothing").status_code, 404)

    def test_staging_leaves_the_active_model(self):
        token = self.c.get("/api/model/history").json()["active_token"]
        r = self.c.post("/api/model/physics/stage", json={"changes": [{"id": "inside_convection", "value": "AdaptiveConvectionAlgorithm"}]})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(self.c.get("/api/model/history").json()["active_token"], token)
        seen = self.c.get(f"/api/model/physics?version=candidate:{r.json()['id']}").json()
        self.assertEqual(next(f["answer"] for f in seen["facts"] if f["id"] == "heat_balance"), "ConductionTransferFunction")
        self.assertFalse(seen["matches_calibrated"])
        self.c.delete(f"/api/model/candidates/{r.json()['id']}")

    def test_what_can_not_work_is_refused(self):
        for change in ({"id": "conduction", "value": "CombinedHeatAndMoistureFiniteElement"}, {"id": "timestep", "value": 4}, {"id": "timestep", "value": 9}):
            with self.subTest(change):
                self.assertEqual(self.c.post("/api/model/physics/stage", json={"changes": [change]}).status_code, 422)
        self.assertEqual(self.c.post("/api/experiments", json={}).status_code, 501)  # the test engine reads no EnergyPlus models
        self.assertEqual(self.c.get("/api/experiments/00000000-0000-0000-0000-000000000000").status_code, 404)

    def test_measurement_routes(self):
        self.assertEqual(len(self.c.get("/api/calibration/tiers").json()["tiers"]), 6)
        self.assertIn("accuracy", [s["id"] for s in self.c.get("/api/uncertainty").json()["sources"]])
        r = self.c.post("/api/uncertainty/residuals", json={"measured": [1] * 15, "simulated": [1] * 15, "budget": {"accuracy": 0.1}, "contiguous": True})
        self.assertEqual(r.json()["verdict"], "within uncertainty")
        self.assertEqual(self.c.post("/api/uncertainty/residuals", json={"measured": [1, 1, 1], "simulated": [1, 1], "budget": {}, "contiguous": True}).status_code, 422)

    def test_the_agent_document_names_real_routes(self):
        doc = self.c.get("/agent.json")
        doc = doc if doc.status_code == 200 else self.c.get("/api/agent")
        paths = self.c.get("/openapi.json").json()["paths"]
        self.assertEqual([w["step"] for w in doc.json()["workflow"]], ["import", "stage import", "inspect", "settings", "preview", "stage change", "check", "publish", "run", "advance", "stop", "repeat", "compare runs", "revert"])
        for value in doc.json()["api"].values():
            route = value.split(" ")[-1].split("?")[0]
            if route.startswith("/api/"):
                with self.subTest(route):
                    self.assertIn(route, paths)


if __name__ == "__main__":
    unittest.main()
