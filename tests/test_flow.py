"""Air and water networks: every link has its proof in the text, nothing is joined by guesswork, and the order of the objects does not matter."""
from __future__ import annotations

import json
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from energyplus_root import HAS_EP, ROOT  # noqa: E402
from repo_paths import APP  # noqa: E402

sys.path[:0] = [str(APP), str(APP / "examples" / "buildings")]
import make  # noqa: E402
from twin_server import flow, graph, idf  # noqa: E402



@unittest.skipUnless(HAS_EP, "EnergyPlus is not installed")
class FlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = make.office(ROOT, floors=2)
        cls.m = idf.Model(cls.text, idf.schema(ROOT))
        cls.doc = flow.build(cls.m)

    def net(self, medium, doc=None, n=0):
        return [x for x in (doc or self.doc)["networks"] if x["medium"] == medium][n]

    def around(self, net, start):
        """Every part that air or water can reach from one."""
        seen, todo = set(), [start]
        while todo:
            at = todo.pop()
            if at not in seen:
                seen.add(at)
                todo += [l["to"] for l in net["links"] if l["from"] == at]
        return seen

    def test_each_system_is_a_closed_circle_without_loose_parts(self):
        self.assertEqual([n["medium"] for n in self.doc["networks"]], ["air", "air", "chilled water", "condenser water", "hot water"])
        for n in self.doc["networks"]:
            with self.subTest(n["name"]):
                self.assertEqual((n["missing"], [p["id"] for p in n["parts"] if not p["connected"]]), ([], []))
                self.assertEqual(self.around(n, n["parts"][0]["id"]), {p["id"] for p in n["parts"]})

    def test_every_link_is_in_the_text(self):
        nodes = {f.casefold() for i in self.m.items for f in i.fields if f}
        for n in self.doc["networks"]:
            for l in n["links"]:
                self.assertIn(l["by"], ("node", "connector", "loop"))
                self.assertIn(l["node"].casefold(), nodes)
        zones = {z.get(0) for z in self.m.all("Zone")}
        self.assertEqual({p["name"] for n in self.doc["networks"] if n["medium"] == "air" for p in n["parts"] if p["category"] == "zone"}, zones)

    def test_shared_parts_and_bypasses(self):
        cold, tower = self.net("chilled water"), self.net("condenser water")
        chiller = next(p for p in cold["parts"] if p["category"] == "chiller")
        self.assertEqual(chiller["also_in"], [tower["id"]])
        coils = [p for p in cold["parts"] if p["category"] == "cooling coil"]
        self.assertEqual({p["also_in"][0] for p in coils}, {n["id"] for n in self.doc["networks"] if n["medium"] == "air"})
        self.assertEqual([p["bypass"] for p in cold["parts"] if "bypass" in p["name"].casefold()], [True, True])
        self.assertEqual(sum(p["bypass"] for p in cold["parts"]), 2)

    def test_outdoor_air_and_relief_are_no_missing_link(self):
        for n in (self.net("air"), self.net("air", n=1)):
            self.assertEqual(sorted((g["side"], g["why"]) for g in n["outdoors"]), [("in", "outdoors"), ("out", "outdoors")])

    def test_groups_hold_every_terminal_once(self):
        for n in (self.net("air"), self.net("air", n=1)):
            members = [i for g in n["groups"] for chain in g["members"] for i in chain]
            self.assertEqual(len(members), len(set(members)))
            single = {p["id"] for p in n["parts"] if p["category"] == "air terminal"} - set(members)
            self.assertLessEqual(len(single), 1)

    def test_the_order_of_the_objects_does_not_matter(self):
        items = idf.parse(self.text)
        random.Random(9).shuffle(items)
        other = flow.build(idf.Model("\n".join(idf.render(i.kind, i.fields) for i in items), idf.schema(ROOT)))
        bare = lambda doc: json.loads(json.dumps(doc), object_hook=lambda d: {k: v for k, v in d.items() if k != "line"})
        self.assertEqual(bare(other), bare(self.doc))

    def broken(self, kind, change):
        item = next(i for i in self.m.all(kind) if change(i))
        index, new = change(item)
        return item, flow.build(self.m.set(item, index, new))

    def test_a_wrong_node_is_an_open_end_on_both_sides(self):
        terminal, doc = self.broken("AirTerminal:SingleDuct:VAV:NoReheat", lambda i: (self.m.sch.index_of(i.kind, "air_inlet_node_name"), "Nowhere"))
        missing = [g for n in doc["networks"] for g in n["missing"]]
        self.assertTrue(any(g["part"].startswith("splitter:") and g["side"] == "out" for g in missing), missing)
        self.assertIn(self.m.value(terminal, "air_inlet_node_name"), {g["node"] for g in missing})
        self.assertIn(("its nodes meet no air or water system", terminal.get(0)), {(a["why"], a["name"]) for a in doc["alone"]})
        self.assertFalse(any(l["node"] == "Nowhere" for n in doc["networks"] for l in n["links"]))

    def test_a_branch_that_no_connector_names(self):
        _, doc = self.broken("Connector:Mixer", lambda i: (2, i.get(3)) if "ChW Demand" in i.get(0) else None)
        cold = self.net("chilled water", doc)
        self.assertTrue(cold["missing"])

    def test_a_branch_whose_parts_do_not_meet(self):
        branch = next(i for i in self.m.all("Branch") if i.get(2).casefold().startswith("pump"))
        doc = flow.build(self.m.set(branch, 5, "Another node"))
        self.assertIn("Another node", {g["node"] for n in doc["networks"] for g in n["missing"]})

    def test_loop_temperatures_have_points(self):
        cold = self.net("chilled water")
        self.assertTrue([l for l in cold["links"] if l["by"] == "loop" and l["points"].get("temp_c")])
        limits = {p["object"].split(":")[0]: p.get("limits_c") for p in graph.build(self.m, [])["points"] if p["unit"] == "degC"}
        self.assertEqual({k: v for k, v in limits.items() if v}.keys(), {"plant_loop"})  # only water is judged by the limits of its loop

    def test_a_zone_without_an_air_system_is_not_lost(self):
        doc = flow.build(idf.Model(make.workshop(1), idf.schema(ROOT)))
        self.assertEqual((doc["networks"], {a["why"] for a in doc["alone"]}), ([], {"it works in its room without an air system"}))

    def test_equipment_without_a_place_in_the_drawing_is_named(self):
        self.assertEqual(self.doc["not_drawn"], [])
        more = "WaterHeater:Mixed,\n Tank,\n 0.2;\nAirConditioner:VariableRefrigerantFlow,\n Outdoor Unit;\nCurve:Linear,\n Not equipment,\n 1,\n 0,\n 0,\n 1;\n"
        self.assertEqual([(p["name"], p["object"]) for p in flow.build(idf.Model(self.text + "\n" + more, idf.schema(ROOT)))["not_drawn"]], [("Tank", "WaterHeater:Mixed"), ("Outdoor Unit", "AirConditioner:VariableRefrigerantFlow")])

    def test_evaporative_coolers_desiccant_wheels_and_newer_coils_are_drawn(self):
        for name, kinds in (("1ZoneEvapCooler", {"EvaporativeCooler:Direct:CelDekPad"}), ("5Zone_Unitary_VSDesuperheater", {"Coil:Cooling:DX"}), ("DesiccantCVRh", {"Dehumidifier:Desiccant:NoFans"})):
            file = ROOT / "ExampleFiles" / f"{name}.idf"
            with self.subTest(name):
                if not file.exists():
                    self.skipTest("this EnergyPlus has no example files")
                doc = flow.build(idf.Model(file.read_text(encoding="utf-8", errors="replace"), idf.schema(ROOT)))
                self.assertLessEqual(kinds, {p["object"] for n in doc["networks"] for p in n["parts"]})
                self.assertFalse(kinds & {p["object"] for p in doc["not_drawn"]})

@unittest.skipUnless(HAS_EP, "EnergyPlus is not installed")
class RouteTests(unittest.TestCase):
    """The same through HTTP, with the house and with a run."""
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        from twin_server.api import create_app
        from twin_server.eplus_adapter import EnergyPlusAdapter
        cls.c = TestClient(create_app(EnergyPlusAdapter(ROOT), max_runs=2))
        cls.c.__enter__()
        cls.addClassCleanup(cls.c.__exit__, None, None, None)
        i = cls.c.post("/api/model/imports", json={"kind": "fresh", "model": {"name": "b.idf", "text": make.office(ROOT, floors=2)}}).json()["id"]
        cls.version = "candidate:" + cls.c.post(f"/api/model/imports/{i}/candidate").json()["id"]

    def test_places_belong_to_one_model_and_move_no_link(self):
        ask = lambda version=self.version: self.c.get("/api/model/flow", params={"version": version}).json()  # noqa: E731
        before = ask()
        net = before["networks"][0]
        put = lambda places, network=net["id"]: self.c.put("/api/model/flow/layout", params={"version": self.version}, json={"network": network, "places": places})  # noqa: E731
        self.assertEqual(put({net["parts"][0]["id"]: [2, 3.5]}).status_code, 200)
        after = ask()
        self.assertEqual(after["places"], {net["id"]: {net["parts"][0]["id"]: [2, 3.5]}})
        self.assertEqual(after["networks"], before["networks"])
        self.assertEqual(ask("baseline")["places"], {})
        self.assertEqual(put({"no such part": [1, 1]}).status_code, 422)
        self.assertEqual(put({}, "no such network").status_code, 404)
        self.assertEqual(put({}).json()["places"], {})

    def test_the_house_answers_too(self):
        self.assertEqual(self.c.get("/api/model/flow").status_code, 200)
        doc = self.c.get("/api/model/plausibility").json()
        self.assertEqual(sum(doc["counts"].values()), len(doc["findings"]))

    def test_a_run_is_added_and_does_not_replace_the_text(self):
        run = self.c.post("/api/runs", json={"clock_mode": "external", "config": {"start_at": "01-21T06:00"}}).json()["run_id"]
        self.assertEqual(self.c.post(f"/api/runs/{run}/advance", json={"steps": 65, "wait": True}).status_code, 200)
        text, both = (self.c.get("/api/model/plausibility", params=q).json() for q in ({}, {"run_id": run}))
        self.assertEqual((both["run_id"], both["run_steps"], both["sha256"]), (run, 65, text["sha256"]))
        self.assertEqual([(f["id"], f["state"], f["claim"]) for f in both["findings"]], [(f["id"], f["state"], f["claim"]) for f in text["findings"]])
        self.assertEqual(self.c.get("/api/model/plausibility", params={"run_id": "00000000-0000-4000-8000-000000000000"}).status_code, 404)



if __name__ == "__main__":
    unittest.main()
