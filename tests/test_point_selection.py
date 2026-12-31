"""Which surfaces have points: the choice, its cost, and values of the real EnergyPlus around the old limit of 60 surfaces and far above it."""
from __future__ import annotations

import os
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path[:0] = [str(APP), str(APP / "examples" / "buildings")]
from fastapi.testclient import TestClient  # noqa: E402

import make  # noqa: E402
from twin_server import graph, idf, model_workspace, profiles, reconcile, selection  # noqa: E402

ROOT = Path(os.environ.get("ENERGYPLUS_DIR") or r"C:\EnergyPlusV26-1-0")
HAS_EP = (ROOT / ("energyplus.exe" if os.name == "nt" else "energyplus")).is_file() and (ROOT / "Energy+.schema.epJSON").is_file()


def model(text: str) -> idf.Model:
    return idf.Model(text, idf.schema(ROOT))


@unittest.skipUnless(HAS_EP, "EnergyPlus is not installed")
class ChoiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = make.workshop(2)
        cls.model = model(cls.text)
        cls.rows = selection.catalogue(cls.model)

    def ask(self, **choice):
        return selection.resolve(self.model, selection.read({"mode": "chosen", **choice}))

    def test_filters_are_joined_and_names_are_added(self):
        south = self.ask(orientations=["south"], types=["wall"])
        self.assertEqual({r["orientation"] for r in self.rows if r["name"] in {f["name"] for f in south["faces"]}}, {"south"})
        window = next(r["name"] for r in self.rows if r["type"] == "window")
        self.assertEqual(self.ask(orientations=["south"], types=["wall"], surfaces=[window.upper()])["surfaces"], south["surfaces"] + 1)

    def test_a_turned_zone_is_named_by_the_way_it_looks_in_the_world(self):
        zone = next(i for i in self.model.all("Zone") if float(i.get(1)) == 30)
        turned = {r["orientation"] for r in self.rows if r["zone"] == zone.get(0) and r["type"] == "wall"}
        self.assertEqual(turned, {"northeast", "southeast", "southwest", "northwest"})

    def test_what_is_not_there_is_named(self):
        got = self.ask(zones=["Nowhere"], surfaces=[self.rows[0]["name"], "Gone"])
        self.assertEqual((got["surfaces"], got["missing"]), (1, {"zones": ["Nowhere"], "surfaces": ["Gone"]}))
        self.assertEqual(self.ask(zones=["Nowhere"])["why"], "no surface fits this choice")

    def test_an_empty_or_unknown_choice_is_refused(self):
        for raw in ({"mode": "chosen"}, {"mode": "chosen", "zone": ["x"]}, {"mode": "all", "sides": []}, {"mode": "chosen", "types": ["wal"]}):
            with self.subTest(raw), self.assertRaisesRegex(ValueError, "^surface_points"):
                selection.read(raw)

    def test_the_same_choice_has_the_same_id_and_the_order_of_the_words_does_not_matter(self):
        zones = [z.get(0) for z in self.model.all("Zone")]
        self.assertEqual(self.ask(zones=zones, sides=["outside", "inside"])["id"], self.ask(zones=zones[::-1], sides=["inside", "outside"])["id"])

    def test_too_many_are_refused_and_not_cut(self):
        before, selection.MAX_FACES = selection.MAX_FACES, 10
        try:
            got = selection.resolve(self.model, selection.read({"mode": "all"}))
            self.assertEqual((got["fits"], got["points"], len(got["faces"])), (False, 2 * len(self.rows), len(self.rows)))
            with self.assertRaisesRegex(ValueError, "nothing is left out by itself"):
                profiles.for_model(self.text + "\n! other text", ROOT, {"mode": "all"})
        finally:
            selection.MAX_FACES = before

    def test_the_limit_is_2000_points_and_both_faces_count(self):
        rows = [{"name": f"s{n}", "zone": "z", "type": "wall", "orientation": "north", "construction": "c", "outside": True, "area_m2": 1.0, "opening": False} for n in range(1001)]
        with mock.patch.dict(os.environ), mock.patch.object(selection, "catalogue", return_value=rows):
            os.environ.pop("TWIN_LAB_SURFACE_POINTS", None)
            ask = lambda n, **more: selection.resolve(self.model, selection.read({"mode": "chosen", "surfaces": [r["name"] for r in rows[:n]], **more}))
            self.assertEqual([(g["points"], g["fits"], g["limit"], g["limit_is"]) for g in (ask(1000), ask(1001))], [(2000, True, 2000, "default"), (2002, False, 2000, "default")])
            self.assertEqual((ask(1001, sides=["inside"])["points"], ask(1001, sides=["inside"])["fits"]), (1001, True))
            self.assertRegex(ask(1001)["why"], "^1001 surfaces with inside and outside have 2002 points, more than the 2000 ")
            os.environ["TWIN_LAB_SURFACE_POINTS"] = "4000"
            self.assertEqual((ask(1001)["fits"], ask(1001)["limit"], ask(1001)["limit_is"]), (True, 4000, "raised for a test on this server"))
            for wrong in ("4001", "2000", "many", "-3", "1e3"):
                os.environ["TWIN_LAB_SURFACE_POINTS"] = wrong
                with self.subTest(wrong), self.assertRaisesRegex(ValueError, "TWIN_LAB_SURFACE_POINTS"):
                    selection.limit()

    def test_the_count_is_the_number_of_points_that_a_run_gets(self):
        for sides in (["inside"], ["outside"], ["inside", "outside"]):
            asked = selection.resolve(self.model, selection.read({"mode": "all", "sides": sides}))
            made = [p for p in graph.build(self.model, asked["faces"])["points"] if p["object"].startswith("surface:")]
            self.assertEqual((asked["points"], len({p["name"] for p in made})), (len(made), len(made)), sides)

    def test_names_that_differ_only_in_signs_keep_their_own_points(self):
        a, b = (r["name"] for r in self.rows[:2])
        text = self.text.replace(a, "East wall 1").replace(b, "East-wall-1")
        points = [p for p in graph.build(model(text))["points"] if p["object"].startswith("surface:east_wall_1")]
        self.assertEqual((len(points), {p["key"] for p in points}), (4, {"East wall 1", "East-wall-1"}))


@unittest.skipUnless(HAS_EP, "EnergyPlus is not installed")
class EngineTests(unittest.TestCase):
    """Every point that was promised has a number from EnergyPlus after the first step."""

    @classmethod
    def setUpClass(cls):
        from twin_server.eplus_adapter import EnergyPlusAdapter
        cls.adapter = EnergyPlusAdapter(ROOT)

    def values(self, text, choice):
        from adapter_contract import RunConfig
        config = {"start_at": "07-21T12:00", "surface_points": choice}
        ready = self.adapter.prepare(text, None, config)
        state = self.adapter.start(RunConfig("test", "", "energyplus", "26.1", 60, config=config, artifacts=ready["artifacts"]))
        try:
            return ready["table"].doc, self.adapter.advance(state, 60, {}).points
        finally:
            self.adapter.stop(state)

    def faces(self, values):
        return {n: v for n, v in values.items() if n.endswith(("inside_temp_c", "outside_temp_c"))}

    def test_around_the_old_limit(self):
        for count, points in ((59, 118), (60, 120), (61, 0)):
            with self.subTest(count):
                doc, values = self.values(make.panels(make.workshop(1), count), None)
                got = self.faces(values)
                self.assertEqual(len(got), points)
                self.assertFalse([n for n, v in got.items() if v is None or not -30 < v < 90])
                self.assertEqual(any("until somebody chooses" in n for n in doc["notes"]), count > 60)

    def test_a_choice_among_many(self):
        text = make.panels(make.workshop(1), 212)
        doc, values = self.values(text, {"mode": "chosen", "types": ["window", "wall"], "orientations": ["east"], "sides": ["inside"]})
        got = self.faces(values)
        self.assertEqual(len(got), doc["surface_points"]["points"])
        self.assertGreater(len(got), 20)
        self.assertFalse([n for n, v in got.items() if v is None or not 0 < v < 60])

    def test_every_face_of_more_than_a_thousand(self):
        text = make.panels(make.workshop(1), 1012)
        with self.assertRaisesRegex(ValueError, "2032 points, more than the 2000"):
            self.values(text, {"mode": "all"})
        with mock.patch.dict(os.environ, TWIN_LAB_SURFACE_POINTS="4000"):
            doc, values = self.values(text, {"mode": "all"})
        got = self.faces(values)
        self.assertEqual((len(got), sum(v is None for v in got.values())), (2 * (1012 + 4), 0))


@unittest.skipUnless(HAS_EP, "EnergyPlus is not installed")
class RouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from twin_server.api import create_app
        from twin_server.eplus_adapter import EnergyPlusAdapter
        cls.c = TestClient(create_app(EnergyPlusAdapter(ROOT), max_runs=8))
        cls.c.__enter__()
        cls.addClassCleanup(cls.c.__exit__, None, None, None)

    def tearDown(self):
        self.c.post("/api/runs/reset")
        with sqlite3.connect(model_workspace.store_path()) as db:
            db.execute("DELETE FROM meta WHERE key = 'surface_points'")
        db.close()
        self.c.post("/api/model/revert", json={"version_id": "baseline"})

    def bring(self, text):
        i = self.c.post("/api/model/imports", json={"kind": "fresh", "model": {"name": "b.idf", "text": text}}).json()
        candidate = self.c.post(f"/api/model/imports/{i['id']}/candidate").json()["id"]
        self.assertTrue(self.c.post(f"/api/model/candidates/{candidate}/check").json()["ok"])
        self.assertEqual(self.c.post(f"/api/model/candidates/{candidate}/publish").status_code, 200)

    def start(self, **config):
        r = self.c.post("/api/runs", json={"clock_mode": "external", "config": {"start_at": "07-21T12:00", **config}})
        self.assertEqual(r.status_code, 202, r.text)
        return r.json()["run_id"]

    def names(self, run):
        return {p["name"] for p in self.c.get(f"/api/runs/{run}/points").json() if p.get("object", "").startswith("surface:")}

    def test_the_house_has_nothing_to_choose(self):
        self.assertFalse(self.c.get("/api/model/points").json()["applies"])
        self.assertEqual(self.c.put("/api/model/points", json={"mode": "all"}).status_code, 422)

    def test_a_choice_reaches_the_next_run_and_not_the_active_one(self):
        self.bring(make.panels(make.workshop(1), 61))
        first = self.start()
        self.assertEqual(self.names(first), set())
        choice = {"mode": "chosen", "types": ["roof"], "sides": ["outside"]}
        preview = self.c.post("/api/model/points/preview", json=choice).json()
        self.assertEqual((preview["surfaces"], preview["points"]), (2, 2))
        self.assertIsNone(self.c.get("/api/model/points").json()["decided_at"])
        got = self.c.put("/api/model/points", json=choice).json()
        self.assertEqual((got["id"], got["restart_needed"]), (preview["id"], [first]))
        self.assertEqual(self.names(first), set())
        second = self.start()
        self.assertEqual(len(self.names(second)), 2)
        self.assertEqual(self.c.get("/api/model/points").json()["restart_needed"], [first])
        self.assertEqual(len(self.names(self.start(surface_points={"mode": "chosen", "types": ["floor"]}))), 4)
        r = self.c.post("/api/runs", json={"clock_mode": "external", "config": {"surface_points": {"mode": "chosen"}}})
        self.assertEqual((r.status_code, "surface_points" in r.text), (422, True))

    def test_a_repeated_run_keeps_the_choice_of_the_first(self):
        self.bring(make.panels(make.workshop(1), 61))
        run = self.start(surface_points={"mode": "chosen", "types": ["roof"]})
        self.assertEqual(self.c.post(f"/api/runs/{run}/advance", json={"steps": 1, "wait": True}).status_code, 200)
        self.c.post(f"/api/runs/{run}/stop")
        self.c.put("/api/model/points", json={"mode": "none"})
        again = self.c.post(f"/api/runs/{run}/reproduce").json()["run_id"]
        self.assertEqual(self.names(again), self.names(run))

    def test_a_renamed_object_is_asked_about(self):
        text = make.workshop(1)
        self.bring(text)
        zone = next(iter(model(text).all("Zone"))).get(0)
        version = self.c.get("/api/model/identity").json()["version_id"]
        self.bring(text.replace(zone, "Hall"))
        got = self.c.get("/api/model/graph/changes", params={"before": version}).json()
        row = next(r for r in got["gone"] if r["name"] == zone)
        self.assertEqual((row["state"], row["options"][0]["name"]), ("one possibility", "Hall"))
        self.assertIn(f"{graph.slug(zone)}.temp_c", got["points_gone"])


class ReconcileTests(unittest.TestCase):
    def doc(self, *names, node="n"):
        return {"zones": [], "points": [], "equipment": [{"id": f"fan:{n}", "name": n, "type": "Fan:OnOff", "inlets": [node], "outlets": []} for n in names]}

    def test_two_candidates_are_ambiguous_and_none_is_gone(self):
        got = reconcile.compare(self.doc("a"), self.doc("b", "c"))["gone"][0]
        self.assertEqual((got["state"], len(got["options"])), ("ambiguous", 2))
        self.assertEqual(reconcile.compare(self.doc("a"), self.doc("b", node="other"))["gone"][0]["state"], "gone")

    def test_the_same_name_in_another_place_is_pointed_out(self):
        self.assertEqual(reconcile.compare(self.doc("a"), self.doc("a", node="other"))["moved"][0]["id"], "fan:a")


if __name__ == "__main__":
    unittest.main()
