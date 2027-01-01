"""Answers about the physics of a model: right for a complete building, honest for an incomplete one, and usable by a client that knows only /api/agent."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))

import physics_fixtures as fixtures  # noqa: E402
from adapter_contract import FirstOrderLagAdapter  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from twin_server import advice, auth, checks, engine_log, experiments, idf, model_workspace, physics, study  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402

ADAPTER = EnergyPlusAdapter()
READY = ADAPTER.health().ok
CTF, CONDFD, EMPD, HAMT = fixtures.CTF, fixtures.CONDFD, fixtures.EMPD, fixtures.HAMT
NOBODY = "0b9e6d1c-5f0a-4c57-8f8e-6a1d2c3b4a59"


def question(text: str, key: str, **more) -> dict:
    return next(q for q in advice.answers(text, **more)["questions"] if q["id"] == key)


def zone(text: str, name: str, **more) -> dict:
    return advice.answers(text, zone=name, **more)["zones"][0]


class QuestionTests(unittest.TestCase):
    def test_complete_buildings_get_an_answer_with_place_and_proof(self):
        expected = {"high_mass": {("Zone A", "Zone A Floor", "Concrete"), ("Zone B", "Zone B Floor", "Concrete")}, "phase_change": {("Zone A", "Zone A South", "Melting Board")},
                    "radiant_slab": {("Zone A", "Zone A Floor", "Concrete")}, "overhead_vav": {("Zone A", "Zone A Glass", None)},
                    "moisture": {("Zone A", "Zone A South", "Gypsum"), ("Zone B", "Zone B North", "Gypsum")}, "room_air": {("Zone A", None, None), ("Zone B", None, None)}}
        for key, text in fixtures.COMPLETE.items():
            with self.subTest(key):
                q = question(text, key)
                self.assertEqual((q["applies"], q["valid"], q["missing"]), (True, True, []))
                self.assertEqual({(a["zone"], a["surface"], a["layer"]) for a in q["affected"]}, expected[key])
                lines = text.splitlines()
                proofs = [p for a in q["affected"] for p in a["proof"] if p["line"]]
                self.assertTrue(proofs)
                for p in proofs:
                    self.assertTrue(lines[p["line"] - 1].strip().casefold().startswith(p["object"].casefold()), p)
                for part in ("limits", "alternatives", "measurements", "experiments", "uncertainty", "cost", "source"):
                    self.assertTrue(q[part], part)
                known = {e["id"] for e in advice.answers(text)["experiments"]}
                self.assertLessEqual(set(q["experiments"]), known | {"node_distance"})

    def test_incomplete_buildings_say_what_is_missing(self):
        words = {"phase_change": "ConductionFiniteDifference for Zone A South", "radiant_slab": "ConstructionProperty:InternalHeatSource for Heated Floor",
                 "moisture": "HeatAndMoistureTransfer:SorptionIsotherm for Insulated Panel", "room_air": "RoomAirSettings:ThreeNodeDisplacementVentilation"}
        for key, text in fixtures.INCOMPLETE.items():
            with self.subTest(key):
                q = question(text, key)
                self.assertEqual((q["applies"], q["valid"]), (True, False))
                self.assertIn(words[key], " ".join(q["missing"]))

    def test_a_building_without_the_thing_gets_a_refusal_not_a_guess(self):
        for key in ("phase_change", "radiant_slab", "moisture", "room_air"):
            with self.subTest(key):
                q = question(fixtures.TWO_ZONE, key)
                self.assertEqual((q["applies"], q["valid"]), (False, None))
                self.assertTrue(q["refusal"])

    def test_a_curve_that_falls_is_no_curve(self):
        text = fixtures.melting + fixtures.CURVE.replace("24, 180000", "24, 60000") + fixtures.METHOD.format(surface="Zone A South", method=CONDFD)
        self.assertIn("rising temperature and enthalpy", " ".join(question(text, "phase_change")["missing"]))

    def test_storage_of_unknown_layers_is_unknown(self):
        text = fixtures.TWO_ZONE.replace("Construction,\n  Floor,\n  Concrete;", "Construction,\n  Floor,\n  Missing Layer;")
        q = question(text, "high_mass")
        self.assertIsNone(q["applies"])
        self.assertIn("Zone A Floor", q["answer"])


class ZoneTests(unittest.TestCase):
    def test_layers_of_one_zone_are_not_claimed_for_another_or_without_settings(self):
        """The case of the review: a model type for zone A without its settings."""
        broken, whole = fixtures.INCOMPLETE["room_air"], fixtures.COMPLETE["room_air"]
        a, b = zone(broken, "Zone A"), zone(broken, "Zone B")
        self.assertEqual((a["room_air"]["declared"], a["room_air"]["valid"], a["room_air"]["effective"], a["room_air"]["layers"]), ("ThreeNodeDisplacementVentilation", False, None, []))
        self.assertTrue(all(s["variable"] is None and s["comparable"] == "unknown" for s in a["sensors"] if s["location"] in ("wall", "pole")))
        self.assertEqual((b["room_air"]["effective"], b["sensors"][0]["variable"]), ("Mixing", "Zone Mean Air Temperature"))
        self.assertEqual((zone(whole, "Zone A")["room_air"]["effective"], zone(whole, "Zone B")["room_air"]["effective"]), ("ThreeNodeDisplacementVentilation", "Mixing"))
        told = {f["id"]: f["answer"] for f in physics.describe(broken)["facts"]}
        self.assertTrue(told["sensor"]["Zone A"].startswith("unknown"))
        self.assertEqual(told["sensor"]["Zone B"], "Zone Mean Air Temperature")
        self.assertIsNone(told["solver"]["room_air"]["Zone A"])

    def test_the_choice_that_wins_is_named_with_the_ones_it_beats(self):
        one = fixtures.METHOD.format(surface="Zone A South", method=CONDFD)
        group = f"SurfaceProperty:HeatTransferAlgorithm:MultipleSurface, g, AllExteriorWalls, {CTF};\n"
        for text, wins in ((one, ("surface", CONDFD)), (one + group, ("surface group", CTF))):
            s = next(s for s in zone(fixtures.TWO_ZONE + text, "Zone A")["surfaces"] if s["name"] == "Zone A South")["conduction"]
            self.assertEqual((s["from"], s["effective"], s["chain"][-1]["from"]), (*wins, "default"))
        self.assertIsNone(next(s for s in zone(fixtures.TWO_ZONE, "Zone A")["surfaces"] if s["name"] == "Zone A South")["conduction"]["declared"])

    def test_inherited_and_own_convection(self):
        text = fixtures.TWO_ZONE.replace("Zone,\n  Zone B;", "Zone, Zone B, 0, 0, 0, 0, 1, 1, , , , Simple, MoWiTT;")
        text += "SurfaceProperty:ConvectionCoefficients, Zone B North, Inside, Value, 4.0;\n"
        got = {s["name"]: s for z in advice.answers(text)["zones"] for s in z["surfaces"]}
        self.assertEqual([(got[n]["inside_convection"]["effective"], got[n]["inside_convection"]["from"]) for n in ("Zone A South", "Zone B South", "Zone B North")],
                         [("TARP", "default"), ("Simple", "zone"), ("given coefficient", "surface")])
        self.assertEqual((got["Zone B South"]["outside_convection"]["effective"], got["Zone B Floor"]["outside_convection"]["effective"]), ("MoWiTT", None))

    def test_the_place_of_a_diffuser_stays_unknown(self):
        q = question(fixtures.COMPLETE["overhead_vav"], "overhead_vav")
        self.assertIn("unknown", q["uncertainty"])
        self.assertIn("the text does not say it", q["measurements"][0])

    def test_unknown_zone(self):
        with self.assertRaisesRegex(KeyError, "Zone A, Zone B"):
            advice.answers(fixtures.TWO_ZONE, zone="Lobby")


class SensorTests(unittest.TestCase):
    FULL = {"point": "zone-a-temp", "height_m": 1.1, "time_constant_s": 60, "delay_s": 0, "radiation": "shielded"}

    def ask(self, text: str, where: str = "wall", name: str = "Zone A", **told) -> dict:
        return advice.sensor(text, name, where, told)

    def test_height_means_nothing_in_a_mixed_zone(self):
        low, high = (self.ask(fixtures.TWO_ZONE, **{**self.FULL, "height_m": h}) for h in (0.1, 2.0))
        self.assertEqual((low["variable"], high["variable"], low["comparable"]), ("Zone Mean Air Temperature",) * 2 + ("with corrections",))
        self.assertIn("can not be seen", high["why"])

    def test_height_decides_in_a_zone_with_layers(self):
        text = fixtures.COMPLETE["room_air"]
        self.assertEqual(self.ask(text, **self.FULL)["variable"], "Room Air Zone Thermostat Temperature")
        self.assertEqual(self.ask(text, **{**self.FULL, "height_m": 0.1})["variable"], "Room Air Zone Floor Subzone Temperature")
        self.assertIn("Transition Height", self.ask(text, **{**self.FULL, "height_m": 1.7})["why"])
        without = self.ask(text, **{**self.FULL, "height_m": None})
        self.assertEqual((without["variable"], without["comparable"], without["missing"]), (None, "unknown", ["height_m"]))

    def test_every_missing_fact_keeps_the_answer_unknown(self):
        for key in self.FULL:
            with self.subTest(key):
                got = self.ask(fixtures.TWO_ZONE, **{k: v for k, v in self.FULL.items() if k != key})
                self.assertEqual((got["comparable"], got["missing"]), ("unknown", [key]))

    def test_a_duct_sensor_needs_a_node_of_this_zone(self):
        told = {"point": "sat", "mixing": "averaging", "time_constant_s": 20, "delay_s": 0}
        self.assertEqual(self.ask(fixtures.TWO_ZONE, "supply duct", node="Zone A Supply Inlet", **told)["comparable"], "with corrections, while air flows")
        wrong = self.ask(fixtures.TWO_ZONE, "supply duct", node="Zone B Supply Inlet", **told)
        self.assertEqual((wrong["key"], wrong["variable"], wrong["comparable"]), (None, None, "unknown"))

    def test_a_surface_that_does_not_exist(self):
        got = self.ask(fixtures.TWO_ZONE, "surface", surface="Zone B South", point="x", time_constant_s=1, delay_s=0, radiation="shielded")
        self.assertEqual((got["variable"], got["comparable"]), (None, "unknown"))


MIXED, BORDER = "Room Air Zone Is Mixed Status", "Room Air Zone Transition Height"
LOW, HIGH = "Room Air Zone Occupied Subzone Temperature", "Room Air Zone Mixed Subzone Temperature"
LAYERS = fixtures.COMPLETE["room_air"]


class LayerChoiceTests(unittest.TestCase):
    def ask(self, height, text: str = LAYERS, name: str = "Zone A") -> dict:
        return advice.sensor(text, name, "wall", {**SensorTests.FULL, "height_m": height})

    def step(self, border: float | None = 2.0, mixed: float | None = 0.0, **more) -> dict:
        row = {BORDER: border, MIXED: mixed, LOW: 21.0, HIGH: 24.0, **more}
        return {k: v for k, v in row.items() if v is not None}

    def test_a_moving_border_changes_the_layer_from_step_to_step(self):
        got = self.ask(1.7)
        self.assertEqual((got["variable"], got["key"], got["comparable"], got["selection"]["kind"]), (None, None, "with corrections", "by_transition_height"))
        picked = [advice.choose(got["selection"], self.step(h)) for h in (2.4, 1.8, 1.6, 0.5, 1.71)]
        self.assertEqual([(p["variable"], p["value"]) for p in picked], [(LOW, 21.0), (LOW, 21.0), (HIGH, 24.0), (HIGH, 24.0), (LOW, 21.0)])

    def test_at_the_border_and_without_a_signal_the_value_is_unknown(self):
        selection = self.ask(1.7)["selection"]
        for why, row in {"border": self.step(1.7), "no height of the border": self.step(None), "no mixed status": self.step(mixed=None), "status of part of a step": self.step(mixed=0.25),
                         "not a height": self.step(-9.999), "not a number": self.step(float("nan"))}.items():
            with self.subTest(why):
                p = advice.choose(selection, row)
                self.assertEqual((p["value"], p["variable"]), (None, None))
                self.assertTrue(p["reason"])

    def test_a_missing_layer_value_is_not_replaced_by_another_layer(self):
        selection = self.ask(1.7)["selection"]
        for border, gone in ((2.0, LOW), (1.0, HIGH)):
            row = self.step(border)
            del row[gone]
            p = advice.choose(selection, row)
            self.assertIsNone(p["value"])
            self.assertIn(gone, p["reason"])

    def test_a_well_mixed_step_has_one_temperature(self):
        p = advice.choose(self.ask(1.7)["selection"], self.step(-9.999, 1.0))
        self.assertEqual((p["variable"], p["value"]), (HIGH, 24.0))

    def test_fixed_places(self):
        for height, variable in ((1.1, "Room Air Zone Thermostat Temperature"), (0.1, "Room Air Zone Floor Subzone Temperature")):
            got = self.ask(height)
            self.assertEqual((got["variable"], got["key"], got["selection"]["kind"], got["selection"]["depends_on"]), (variable, "Zone A", "fixed", []))
            self.assertEqual(advice.choose(got["selection"], {variable: 19.5, LOW: 1.0, HIGH: 2.0})["value"], 19.5)
            self.assertIsNone(advice.choose(got["selection"], {LOW: 1.0, HIGH: 2.0})["value"])
        mixed = self.ask(1.7, name="Zone B")
        self.assertEqual((mixed["variable"], mixed["key"], mixed["selection"]["kind"]), ("Zone Mean Air Temperature", "Zone B", "fixed"))

    def test_numbers_as_text_and_the_edge_of_the_tolerance(self):
        fixed = advice._selection("fixed", 1.0, [advice._output("T", "Z")])
        self.assertEqual([advice.choose(fixed, {"T": v})["value"] for v in ("21", 21, "warm", None, float("nan"))], [21.0, 21.0, None, None, None])
        room = {"valid": True, "basis": "rule", "effective": advice.LAYERED[0], "missing": [], "thermostat_height_m": 1.1}
        b = advice.Building(fixtures.TWO_ZONE)
        kind = lambda h: b.sensor("Zone A", "wall", {"height_m": h}, room)["selection"]["kind"]
        self.assertEqual([kind(h) for h in (1.05, 1.15, 1.04, 1.16)], ["fixed", "fixed", "by_transition_height", "by_transition_height"])
        for h in (float("nan"), float("inf"), -1, "high"):
            a = b.sensor("Zone A", "wall", {"height_m": h}, room)
            self.assertEqual((a["selection"]["kind"], a["comparable"], "height_m" in a["missing"]), ("unknown", "unknown", True), h)

    def test_an_unknown_height_picks_nothing(self):
        got = self.ask(None)
        self.assertEqual((got["variable"], got["comparable"], got["selection"]["kind"]), (None, "unknown", "unknown"))
        self.assertIsNone(advice.choose(got["selection"], self.step())["value"])

    def test_the_regions_of_cross_ventilation_are_two_outputs_and_no_choice(self):
        text = LAYERS.replace(fixtures.ROOM, "RoomAirModelType, Across, Zone A, CrossVentilation, Direct;\n").replace(fixtures.ROOM_SETTINGS, "RoomAirSettings:CrossVentilation, Zone A, Always On, Sitting;\n")
        got = advice.sensor(text, "Zone A", "wall", {**SensorTests.FULL, "height_m": 1.0}, engine={"room_air": {"ZONE A": "CrossVentilation"}})
        self.assertEqual((got["variable"], got["key"], got["comparable"], got["selection"]["kind"]), (None, None, "unknown", "unknown"))
        self.assertEqual([c["variable"] for c in got["selection"]["candidates"]], ["Room Air Zone Jet Region Temperature", "Room Air Zone Recirculation Region Temperature"])

    def test_every_name_is_one_output(self):
        for key, text in {**fixtures.COMPLETE, **fixtures.INCOMPLETE}.items():
            for z in advice.answers(text)["zones"]:
                for s in [*z["sensors"], *(self.ask(h, text, z["zone"]) for h in (0.1, 1.1, 1.7, None))]:
                    rows = s.get("selection", {})
                    names = [s["variable"], *(row["variable"] for row in [*rows.get("candidates", []), *rows.get("depends_on", [])])]
                    for name in filter(None, names):
                        with self.subTest(key, name=name):
                            self.assertNotRegex(name, r",| or |below|above")

    def test_the_answer_alone_is_enough(self):
        body = json.loads(json.dumps(self.ask(1.7)))["selection"]  # what a client gets over HTTP
        needed = {d["variable"] for d in body["depends_on"]} | {c["variable"] for c in body["candidates"]}
        row = {BORDER: 1.0, MIXED: 0.0, LOW: 21.0, HIGH: 24.0}
        self.assertEqual(needed, set(row))
        self.assertTrue(all(d["key"] == "Zone A" for d in [*body["depends_on"], *body["candidates"]]))
        compare = {"<": lambda a, b: a < b, ">": lambda a, b: a > b, "==": lambda a, b: a == b}
        holds = lambda w: compare[w["operator"]](row[w["signal"]], w["value"])
        rule = body["when_mixed"]
        chosen = [rule] if holds(rule) else [c for c in body["candidates"] if holds(c["use_when"])]
        self.assertEqual([c["variable"] for c in chosen], [HIGH])


class ExperimentTests(unittest.TestCase):
    def test_the_short_way_finds_the_errors_of_the_preview(self):
        text = (APP / "model" / "house.idf").read_text(encoding="utf-8")
        for changes in ([], [{"id": "conduction", "value": "MoisturePenetrationDepthConductionTransferFunction"}], [{"id": "conduction", "value": "CombinedHeatAndMoistureFiniteElement"}]):
            full = [f["message"] for f in physics.preview(text, changes)["findings"] if f["severity"] == "error"]
            self.assertEqual(physics.errors(text, changes), full)
            self.assertEqual(bool(full), bool(changes))

    def test_every_offered_comparison_is_accepted_by_the_experiments(self):
        for key, text in {**fixtures.COMPLETE, **{f"incomplete {k}": v for k, v in fixtures.INCOMPLETE.items()}}.items():
            for e in advice.answers(text)["experiments"]:
                with self.subTest(key, experiment=e["id"]):
                    if e["runnable"]:
                        self.assertGreaterEqual(len(experiments.plan(text, e["body"])), 2)
                        self.assertTrue(e["purpose"].endswith("not a calibration"))
                    else:
                        self.assertIsNone(e["body"])
                        self.assertTrue(e["refused"])

    def test_no_step_that_energyplus_does_not_have(self):
        for steps in (1, 4, 6, 7, 20, 60):
            for method in (CTF, CONDFD):
                m = idf.Model(fixtures.TWO_ZONE)
                text = m.set(m.one("Timestep"), 0, steps).text + f"HeatBalanceAlgorithm, {method};\n"
                doc = advice.answers(text)
                e = next(e for e in doc["experiments"] if e["id"] == "timestep")
                used = [c["value"] for case in e["body"]["cases"] for c in case["changes"]]
                with self.subTest(steps=steps, method=method):
                    self.assertTrue(all(s in advice.STEPS for s in used), used)
                    if method == CONDFD:
                        self.assertGreaterEqual(min(used or [60]), 20)
                    if steps == 60:
                        self.assertIn("no finer case", e["note"])
                        self.assertEqual(doc["solver"]["zone_steps_per_hour"]["finer_than_study"], [])
        self.assertNotIn("120", json.dumps([f for f in physics.describe(fixtures.TWO_ZONE)["facts"] if f["id"] == "next"]))

    def test_the_steps_are_those_of_the_schema(self):
        self.assertEqual(advice.STEPS, tuple(n for n in range(1, 61) if 60 % n == 0))
        if READY:
            field = idf.schema(Path(ADAPTER.root)).props("Timestep")["number_of_timesteps_per_hour"]
            self.assertEqual((field["minimum"], field["maximum"]), (1, 60))
            self.assertIn("1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, and 60", field["note"])


class Client:
    """Knows only the address of the server and what /api/agent says."""

    def __init__(self, http: TestClient, brought: dict):
        self.http, self.known, self.doc = http, dict(brought), http.get("/api/agent").json()

    def fill(self, value):
        if isinstance(value, dict):
            return {k: self.fill(v) for k, v in value.items()}
        if isinstance(value, str):
            for name, known in self.known.items():
                if value == "{" + name + "}":
                    return known
                value = value.replace("{" + name + "}", str(known))
        return value

    def do(self, name: str):
        step = next(s for s in self.doc["workflow"] if s["step"] == name)
        method, path = self.fill(step["call"]).split(" ")
        r = self.http.request(method, path, params=self.fill(step.get("query")), json=self.fill(step.get("body")))
        if r.status_code >= 400:
            raise AssertionError(f"{name}: {r.status_code} {r.text[:600]}")
        got = r.json()
        for key, where in step.get("take", {}).items():
            value = got
            for part in where.split("."):
                value = next(row for row in value if row["id"] == part) if isinstance(value, list) else value[part]
            self.known[key] = value
        return got


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(model_workspace.revert, "baseline")
        self.tokens, rows = {}, []
        for role in auth.ROLES:
            self.tokens[role], entry = auth.new_token(role, role)
            rows.append(entry)
        file = Path(folder.name) / "tokens.json"
        file.write_text(json.dumps({"tokens": rows}), encoding="utf-8")
        self.file = file

    def client(self, tokens: bool = False, adapter=None) -> TestClient:
        with mock.patch.dict(os.environ, {"TWIN_TOKENS_FILE": str(self.file)} if tokens else {}):
            c = TestClient(create_app(adapter or FirstOrderLagAdapter()))
        c.__enter__()
        self.addCleanup(c.__exit__, None, None, None)
        return c

    def test_every_published_call_exists(self):
        c = self.client()
        doc, paths = c.get("/api/agent").json(), c.get("/openapi.json").json()["paths"]
        real = {f"{m.upper()} {p}" for p, methods in paths.items() for m in methods if p.startswith("/api")}
        self.assertEqual({p["call"] for p in doc["permissions"]}, real)
        for step in doc["workflow"]:
            self.assertIn(step["call"], real)
            self.assertTrue(step["roles"])
        for name, where in doc["api"].items():
            if where.startswith(("/api", "GET", "POST")):
                method, _, path = where.rpartition(" ")
                self.assertIn(f"{method or 'GET'} {path.partition('?')[0]}", real, name)

    def test_the_published_permission_is_the_one_that_counts(self):
        c = self.client(tokens=True)
        for p in c.get("/api/agent").json()["permissions"]:
            method, path = p["call"].split(" ")
            for name in ("run_id", "other_id", "candidate_id", "import_id", "experiment_id", "version_id"):
                path = path.replace("{" + name + "}", NOBODY)
            if "{" in path or method == "GET":
                continue
            for role in (None, *auth.ROLES):
                with self.subTest(p["call"], role=role):
                    code = c.request(method, path, headers={"Authorization": f"Bearer {self.tokens[role]}"} if role else {}).status_code
                    self.assertEqual(code in (401, 403), role not in p["roles"], code)

    def test_a_client_can_ask_without_reading_the_code(self):
        me = Client(self.client(), {})
        self.assertIn("physics_answers", me.doc["api"])
        got = me.http.get(me.doc["api"]["physics_answers"]).json()
        self.assertEqual((got["schema"], got["engine_evidence"], got["zones"][0]["surfaces"][0]["conduction"]["basis"]), ("twin-advice/v1", False, "rule"))
        name = got["zones"][0]["zone"]
        path = me.doc["api"]["physics_sensor"].split("?")[0]
        seen = me.http.get(path, params={"zone": name, "location": "wall", "height_m": 1.5}).json()
        self.assertEqual(set(seen["missing"]), {"point", "time_constant_s", "delay_s", "radiation"})
        self.assertEqual(me.http.get(path, params={"zone": "nowhere", "location": "wall"}).status_code, 404)
        self.assertEqual(me.http.get(path, params={"zone": name, "location": "roof"}).status_code, 422)
        self.assertEqual(me.http.get(me.doc["api"]["physics_answers"], params={"zone": "nowhere"}).status_code, 404)

    @unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed here")
    def test_the_whole_workflow_from_the_published_document_alone(self):
        text = fixtures.COMPLETE["phase_change"]
        me = Client(self.client(adapter=EnergyPlusAdapter()), {"idf_text": text, "changes": [{"id": "inside_convection", "value": "AdaptiveConvectionAlgorithm"}]})
        before = me.http.get("/api/model/identity").json()
        me.do("import")
        first = me.do("stage import")
        seen = me.do("inspect")
        self.assertEqual([q["id"] for q in seen["questions"] if q["applies"] and q["valid"]], ["high_mass", "phase_change"])
        self.assertFalse(seen["engine_evidence"])
        me.do("settings")
        self.assertTrue(me.do("preview")["changed"])
        me.do("stage change")
        self.assertNotEqual(me.known["candidate_id"], first["id"])
        self.assertEqual(me.do("check")["readiness"], "simulated")
        seen = me.do("inspect")
        methods = {s["name"]: s["conduction"] for z in seen["zones"] for s in z["surfaces"]}
        self.assertTrue(seen["engine_evidence"] and all(m["agrees"] and m["basis"] == "engine" for m in methods.values()))
        self.assertEqual(methods["Zone A South"]["effective"], CONDFD)
        self.assertEqual({s["inside_convection"]["effective"] for z in seen["zones"] for s in z["surfaces"]}, {"AdaptiveConvectionAlgorithm"})
        self.assertEqual(me.http.get("/api/model/identity").json()["sha256"], before["sha256"], "nothing is active before publish")
        me.do("publish")
        me.do("run")
        me.do("advance")
        me.do("stop")
        me.do("repeat")
        for _ in range(100):  # the repeated run goes on by itself until its end
            if me.http.get(f"/api/runs/{me.known['other_id']}").json()["status"] in ("finished", "stopped", "failed"):
                break
            time.sleep(0.2)
        same = me.do("compare runs")
        self.assertTrue(same["identical"], same)
        me.do("revert")
        self.assertEqual(me.http.get("/api/model/identity").json()["sha256"], before["sha256"])


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed here")
class EngineTests(unittest.TestCase):
    def test_energyplus_uses_what_the_rules_predict(self):
        """Every surface and zone of the six complete buildings, against the report of EnergyPlus."""
        with ThreadPoolExecutor(3) as pool:
            reports = dict(zip(fixtures.COMPLETE, pool.map(lambda t: checks.verify(t, ADAPTER), fixtures.COMPLETE.values())))
        for key, report in reports.items():
            with self.subTest(key):
                self.assertEqual(report["readiness"], "simulated", report["findings"])
                rule, seen = advice.answers(fixtures.COMPLETE[key]), advice.answers(fixtures.COMPLETE[key], engine=report["physics"])
                for a, b in zip(rule["zones"], seen["zones"]):
                    self.assertEqual((a["room_air"]["effective"], a["zone_air"]["effective"], b["room_air"]["basis"]), (b["room_air"]["effective"], b["zone_air"]["effective"], "engine"))
                    for s, t in zip(a["surfaces"], b["surfaces"]):
                        self.assertEqual(t["conduction"]["basis"], "engine")
                        for part in ("conduction", "inside_convection", "outside_convection"):
                            self.assertEqual(s[part]["effective"], t[part]["effective"], (s["name"], part))

    def test_the_rules_hold_for_models_of_the_energyplus_team(self):
        """Radiant floor with finite differences, VAV, layers, moisture, cross ventilation and hysteresis. Nothing of these files is kept here."""
        names = ("RadLoTempElecTermReheatCondFD", "5ZoneAutoDXVAV", "DisplacementVent_VAV", "EMPD5ZoneWaterCooled_HighRHControl", "CrossVent_1Zone_AirflowNetwork", "1ZoneUncontrolledWithHysteresisPCM")

        def report(name: str) -> tuple[str, dict]:
            text = (Path(ADAPTER.root) / "ExampleFiles" / f"{name}.idf").read_text(encoding="latin-1")
            if name.startswith(("Rad", "5Zone", "EMPD", "Disp")):
                text = study.period_text(text, (7, 1), 1)
            with tempfile.TemporaryDirectory() as folder:
                Path(folder, "in.idf").write_text(text + "\nOutput:Surfaces:List,Details;\n", encoding="utf-8")
                Path(folder, "in.epw").write_bytes(ADAPTER.weather())
                program = Path(ADAPTER.root) / ("energyplus.exe" if sys.platform == "win32" else "energyplus")
                subprocess.run([str(program), "-w", str(Path(folder, "in.epw")), "-d", folder, str(Path(folder, "in.idf"))], check=True, timeout=120, capture_output=True)
                return text, engine_log.used_physics(Path(folder, "eplusout.eio").read_text(encoding="utf-8", errors="replace"))
        with ThreadPoolExecutor(3) as pool:
            reports = dict(zip(names, pool.map(report, names)))
        for name, (text, used) in reports.items():
            seen, checked = advice.answers(text, engine=used), 0
            for z in seen["zones"]:
                for s in z["surfaces"]:
                    for part in ("conduction", "inside_convection", "outside_convection"):
                        if "agrees" in s[part]:
                            checked += 1
                            with self.subTest(name, surface=s["name"], part=part):
                                self.assertTrue(s[part]["agrees"], (s[part]["effective"], s[part]["chain"][0]))
            self.assertGreater(checked, 5, name)
        applies = {name: {q["id"] for q in advice.answers(text)["questions"] if q["applies"]} for name, (text, _) in reports.items()}
        for name, key in zip(names, ("radiant_slab", "overhead_vav", "room_air", "moisture", "room_air", "phase_change")):
            self.assertIn(key, applies[name], name)

    def test_what_is_called_incomplete_does_not_simulate_as_meant(self):
        for key in ("radiant_slab", "room_air"):
            with self.subTest(key):
                self.assertNotEqual(checks.verify(fixtures.INCOMPLETE[key], ADAPTER)["readiness"], "simulated")


class ReportTests(unittest.TestCase):
    def test_a_report_without_surfaces_is_no_evidence(self):
        self.assertIsNone(engine_log.used_physics("Timesteps per Hour, 60, 1\n"))
        self.assertFalse(advice.answers(fixtures.TWO_ZONE, engine=None)["engine_evidence"])


if __name__ == "__main__":
    unittest.main()
