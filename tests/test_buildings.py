"""Made-up buildings: the fixtures, whether their zones close, and the way of an older model through the converters. EnergyPlus judges with us."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path[:0] = [str(APP), str(APP / "examples" / "buildings")]
import make  # noqa: E402
import mock_edge  # noqa: E402
from twin_server import convert, enclosure, geometry, idf  # noqa: E402
from twin_server.model_store import ModelStore  # noqa: E402

ROOT = Path(os.environ.get("ENERGYPLUS_DIR") or r"C:\EnergyPlusV26-1-0")
HAS_EP = (ROOT / ("energyplus.exe" if os.name == "nt" else "energyplus")).is_file() and (ROOT / "Energy+.schema.epJSON").is_file()
HAS_TOOLS = HAS_EP and convert.plan("9.5", "26.1", ROOT)["possible"]


def simulate(text: str, folder: Path) -> tuple[str, str]:
    """A design-day run of the installed EnergyPlus: its error file and its zone table."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "in.idf").write_text(text, encoding="utf-8", newline="\n")
    epw = next((ROOT / "WeatherData").glob("*OHare*.epw"))
    subprocess.run([str(ROOT / "energyplus"), "-D", "-w", str(epw), "in.idf"], cwd=folder, capture_output=True, timeout=300)
    return tuple((folder / f"eplusout.{e}").read_text(encoding="utf-8", errors="replace") for e in ("err", "eio"))


def cube(size=2.0, at=(0.0, 0.0, 0.0)):
    x, y, z = at
    return list(make.box(x, y, z, x + size, y + size, z + size).items())


class ReadingTests(unittest.TestCase):
    def test_kinds_come_in_the_order_of_the_text_whatever_is_asked_first(self):
        m = idf.Model("Zone,B;\nMaterial,M1;\nzone,A;\nConstruction,C1;\nMaterial,M2;\n")
        self.assertEqual([i.get(0) for i in m.all("Material", "ZONE")], ["B", "M1", "A", "M2"])
        self.assertEqual([i.get(0) for i in m.all("zone", "Zone")], ["B", "A"])
        self.assertEqual(list(m.all("Space")), [])
        self.assertIsNone(m.one("Zone", "C"))

    def test_a_change_leaves_the_older_model_as_it_was(self):
        old = idf.Model("Zone,B;\nZone,A;\n")
        new = old.set(old.one("Zone", "A"), 0, "New")
        self.assertEqual(([i.get(0) for i in old.all("Zone")], [i.get(0) for i in new.all("Zone")]), (["B", "A"], ["B", "New"]))
        old.items.clear()
        self.assertEqual(len(idf.Model(old.text).items), 2)  # a list that somebody empties is not the one of the next reader


class MockEdgeTests(unittest.TestCase):
    def test_it_takes_zones_and_read_back_from_the_graph_alone(self):
        point = lambda name, **more: {"name": name, "object": "zone:a", "writable": False, **more}
        rows = mock_edge.plan({"points": [point("a.heating_setpoint_c", writable=True, senses="a.h"), point("a.cooling_setpoint_c", writable=True, senses="a.c"), point("a.temp_c"),
                                          point("b.heating_setpoint_c", object="zone:b", writable=True)]})
        self.assertEqual([(r["zone"], r["heat"]["senses"], r["cool"]["senses"], r["air"]) for r in rows], [("zone:a", "a.h", "a.c", "a.temp_c")])
        with self.assertRaises(SystemExit):
            mock_edge.plan({"points": [point("a.temp_c")]})


class EdgeTests(unittest.TestCase):
    """Closure without any EnergyPlus."""

    def test_a_cube_and_its_faults(self):
        whole = enclosure.look(cube())
        self.assertEqual((whole["status"], round(whole["volume_m3"], 9)), ("closed", 8.0))
        gone = enclosure.look(cube()[1:])
        self.assertEqual((gone["status"], gone["volume_m3"], gone["open_edge_count"]), ("open", None, 4))
        self.assertEqual({p["surface"] for p in gone["problems"]}, {"east", "west", "floor", "top"})
        turned = enclosure.look([(n, p[::-1] if n == "top" else p) for n, p in cube()])
        self.assertEqual((turned["status"], [p["surface"] for p in turned["problems"]], round(turned["volume_m3"], 9)), ("turned", ["top"], 8.0))
        self.assertEqual(enclosure.look([(n, p[::-1]) for n, p in cube()])["why"], "all surfaces look inwards")

    def test_a_double_surface_is_not_closed(self):
        self.assertEqual(enclosure.look([*cube(), ("twice", cube()[0][1])])["status"], "open")

    def test_the_tolerance_is_in_metres(self):
        moved = lambda d: [(n, [(x, y, z + (d if n == "south" and z and not x else 0)) for x, y, z in p]) for n, p in cube()]
        self.assertEqual(enclosure.look(moved(0.010))["status"], "closed")
        wide = enclosure.look(moved(0.020))
        self.assertEqual(wide["status"], "open")
        self.assertAlmostEqual(wide["problems"][0]["nearest_corner_m"], 0.02, places=4)

    def test_edges_that_neighbours_split(self):
        faces = dict(cube())
        (x0, y0, z1), (_, _, z0), (x1, _, _), _ = faces["south"]
        parts = [(f"part {i}", make.box(x0 + i / 2, y0, z0, x0 + (i + 1) / 2, y0 + 1, z1)["south"]) for i in range(4)]
        self.assertEqual(enclosure.look([*parts, *((n, p) for n, p in faces.items() if n != "south")])["status"], "closed")

    def test_two_bodies_and_a_wall_between_two_spaces(self):
        both = [*cube(), *((n + "2", p) for n, p in cube(at=(5.0, 0, 0)))]
        self.assertAlmostEqual(enclosure.look(both)["volume_m3"], 16.0)
        between = [(2.0 * 0.5, 0.0, 2.0), (1.0, 0.0, 0.0), (1.0, 2.0, 0.0), (1.0, 2.0, 2.0)]
        self.assertEqual(enclosure.look([*cube(), ("a", between), ("b", between[::-1])])["status"], "closed")

    def test_too_many_corners_is_not_known(self):
        with mock.patch.object(enclosure, "MAX_CORNERS", 7):
            seen = enclosure.look(cube())
        self.assertEqual((seen["status"], seen["volume_m3"]), ("unknown", None))

    def test_convex(self):
        self.assertTrue(enclosure.convex([p for _, p in cube()]))
        corner = [(0, 0), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4)]  # a room with a corner that points inwards
        sides = [[(*a, 3), (*a, 0), (*b, 0), (*b, 3)] for a, b in zip(corner, corner[1:] + corner[:1])]
        room = [*sides, [(x, y, 3) for x, y in corner], [(x, y, 0) for x, y in corner[::-1]]]
        self.assertAlmostEqual(enclosure.look([(str(i), f) for i, f in enumerate(room)])["volume_m3"], 36.0)
        self.assertFalse(enclosure.convex(room))


class FixtureTests(unittest.TestCase):
    def test_the_same_seed_gives_the_same_bytes_and_another_other_names(self):
        self.assertEqual(make.workshop(3), make.workshop(3))
        self.assertEqual(make.stress(3, 5), make.stress(3, 5))
        names = lambda t: {i.get(0) for i in idf.parse(t) if i.kind == "Zone"}
        self.assertFalse(names(make.workshop(3)) & names(make.workshop(4)))

    def test_versions_differ_in_their_layout(self):
        rows = {v: next(i for i in idf.parse(make.workshop(1, v)) if i.kind == "BuildingSurface:Detailed") for v in ("9.5", "9.6")}
        self.assertEqual(len(rows["9.6"].fields) - len(rows["9.5"].fields), 1)

    def test_nothing_reads_like_a_place_or_a_person(self):
        self.assertNotRegex(make.workshop(1), r"(?i)https?:|@|\\\\|\bC:[/\\]")


@unittest.skipUnless(HAS_EP, "EnergyPlus is not installed")
class AgainstEnergyPlusTests(unittest.TestCase):
    """The closure check and EnergyPlus look at the same texts."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)

    def build(self, text):
        return geometry.build(idf.Model(text, idf.schema(ROOT)))

    def compare(self, text, name):
        err, eio = simulate(text, self.folder / name)
        self.assertIn("EnergyPlus Completed Successfully", err)
        self.assertIn("; 0 Severe Errors", err.rstrip().splitlines()[-1])
        head = next(s for s in eio.splitlines() if s.startswith("! <Zone Information>")).split(",")
        column = lambda start: next(i for i, h in enumerate(head) if h.strip().startswith(start))
        shown = {z["name"].upper(): z for z in self.build(text)["zones"]}
        rows = [r.split(",") for r in eio.splitlines() if r.strip().startswith("Zone Information,")]
        self.assertEqual({r[1].strip() for r in rows}, set(shown))
        for r in rows:
            z = shown[r[1].strip()]
            self.assertEqual(z["enclosure"]["status"], "closed", z)
            self.assertAlmostEqual(z["enclosure"]["volume"]["calculated"], float(r[column("Volume {m3}")]), delta=0.02)
            self.assertAlmostEqual(z["enclosure"]["floor"]["calculated"], float(r[column("Floor Area {m2}")]), delta=0.02)

    def test_the_workshop(self):
        self.compare(make.workshop(1), "w")

    def test_the_office(self):
        text = make.office(ROOT, 2)
        kinds = Counter(i.kind for i in idf.parse(text))
        self.assertEqual([kinds[k] for k in ("Zone", "AirLoopHVAC", "Chiller:Electric:EIR", "Chiller:Electric")], [64, 2, kinds["Chiller:Electric:EIR"], 1 - kinds["Chiller:Electric:EIR"]])
        self.assertGreater(kinds["AirTerminal:SingleDuct:VAV:NoReheat"], 5)
        self.assertGreater(kinds["AirTerminal:SingleDuct:VAV:Reheat"], 5)
        self.compare(text, "o")
        self.assertEqual(Counter(s.get("pairing") for s in self.build(text)["surfaces"] if s["boundary"] == "Surface"), {"paired": sum(s["boundary"] == "Surface" for s in self.build(text)["surfaces"])})

    def test_every_fault_is_found_where_it_is(self):
        base = make.workshop(1)
        expected = {"missing_wall": ("open", "not fully enclosed"), "moved_corner": ("open", "not fully enclosed"), "turned_roof": ("turned", "Roof/Ceiling is upside down"),
                    "inside_out": ("turned", "upside down"), "split_wall": ("closed", None), "wrong_volume": ("closed", "Entered Zone Volumes differ"),
                    "floor_on_itself": ("closed", None), "lost_neighbour": ("closed", "cannot be found")}
        for how, (status, said) in expected.items():
            with self.subTest(how):
                text, where = make.broken(base, how)
                g = self.build(text)
                rooms = {z["name"]: z["enclosure"] for z in g["zones"]}
                zone = where if where in rooms else next(s["zone"] for s in g["surfaces"] if s["name"] == where)
                self.assertEqual(rooms[zone]["status"], status)
                self.assertEqual({e["status"] for n, e in rooms.items() if n != zone}, {"closed"})
                err, _ = simulate(text, self.folder / how)
                if said:
                    self.assertIn(said, err)
                else:
                    self.assertNotRegex(err, "not fully enclosed|upside down|Severe  \\*\\*|volumes? differ")
                if how == "moved_corner":
                    self.assertAlmostEqual(next(p for p in rooms[zone]["problems"] if p["surface"] == where)["nearest_corner_m"], 0.05, places=3)
                if how == "turned_roof":
                    self.assertEqual([p["surface"] for p in rooms[zone]["problems"]], [where])
                if how == "wrong_volume":
                    self.assertEqual((rooms[zone]["volume"]["entered"], rooms[zone]["volume"]["calculated"]), (500.0, 90.0))
                    self.assertAlmostEqual(rooms[zone]["volume"]["percent"], 455.56, places=1)
                pairing = {s["name"]: s.get("pairing") for s in g["surfaces"]}
                self.assertEqual(pairing.get(where), {"floor_on_itself": "itself", "lost_neighbour": "missing"}.get(how))

    def test_the_wrong_version_is_never_drawn(self):
        with self.assertRaisesRegex(ValueError, "wrong fields"):
            self.build(make.broken(make.workshop(1), "wrong_version")[0])


class PlanTests(unittest.TestCase):
    def test_what_can_not_be_done_says_why(self):
        empty = Path(tempfile.gettempdir()) / "no such folder"
        for found, wanted, root, words in (("26.1", "26.1", ROOT, "already"), (None, "26.1", ROOT, "does not state one version"), ("8.9", "26.1", ROOT, "start at 9.0"),
                                           ("99.1", "26.1", ROOT, "newer than this service"), ("25.2", "26.1", empty, "no IDFVersionUpdater")):
            with self.subTest(found):
                way = convert.plan(found, wanted, root)
                self.assertFalse(way["possible"])
                self.assertIn(words, way["why"])

    def test_one_missing_program_is_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            place = Path(tmp) / "PreProcess" / "IDFVersionUpdater"
            place.mkdir(parents=True)
            way = convert.plan("24.2", "26.1", Path(tmp))
            for name in way["missing"]:
                (place / name).write_bytes(b"")
            self.assertTrue(convert.plan("24.2", "26.1", Path(tmp))["possible"])
            gone = way["steps"][1]["tool"]
            (place / gone).unlink()
            again = convert.plan("24.2", "26.1", Path(tmp))
            self.assertEqual((again["possible"], again["missing"], [s["ready"] for s in again["steps"]]), (False, [gone], [True, False, True]))

    def test_the_version_is_read_and_not_guessed(self):
        self.assertEqual(convert.version_of("Version,9.5;"), "9.5")
        self.assertEqual(convert.version_of("! Version,8.0;\n version , 22.1.0 ;"), "22.1")
        for text in ("Zone,a;", "Version,;", "Version,9.5; Version,9.6;", "Version,new;"):
            self.assertIsNone(convert.version_of(text), text)


@unittest.skipUnless(HAS_TOOLS, "the converters of EnergyPlus are not installed")
class ConvertTests(unittest.TestCase):
    def test_a_text_that_states_the_wrong_version_is_refused_before_any_program_starts(self):
        new, old = make.workshop(1), make.workshop(1, "9.5")
        cases = ((new.replace("26.1;", "9.5;", 1), "9.5"), (old.replace("9.5;", "22.1;", 1), "22.1"))
        with mock.patch.object(convert.subprocess, "Popen", side_effect=AssertionError("a program was started")):
            for text, version in cases:
                with self.subTest(version), self.assertRaisesRegex(convert.Failed, f"says EnergyPlus {version} and is not written for it.*line \\d+.*wrong fields"):
                    convert.chain(text, "26.1", ROOT)

    def test_code_in_a_model_is_refused_first(self):
        text = make.workshop(1, "25.2") + "PythonPlugin:SearchPaths,Mine,Yes,Yes,No,here;\n"
        with mock.patch.object(convert.subprocess, "Popen", side_effect=AssertionError("a program was started")), self.assertRaises(ValueError):
            convert.chain(text, "26.1", ROOT)

    def test_failures_name_the_step_and_leave_no_folder(self):
        text = make.workshop(1, "25.2")
        before = set(Path(tempfile.gettempdir()).glob("twin-work-convert-*"))
        stop = threading.Event()
        stop.set()
        with mock.patch.object(convert, "STEP_SECONDS", 0.0), self.assertRaisesRegex(convert.Failed, "step 25.2 to 26.1.*did not end"):
            convert.chain(text, "26.1", ROOT)
        with self.assertRaisesRegex(convert.Stopped, "step 25.2 to 26.1"):
            convert.chain(text, "26.1", ROOT, stop)
        with mock.patch.object(convert, "FREE_DISK", 10**18), self.assertRaisesRegex(convert.Failed, "free for temporary files"):
            convert.chain(text, "26.1", ROOT)
        with mock.patch.object(convert, "MAX_TEXT", 1000), self.assertRaisesRegex(convert.Failed, "more than 0 MB"):
            convert.chain(text, "26.1", ROOT)
        self.assertEqual(set(Path(tempfile.gettempdir()).glob("twin-work-convert-*")), before)

    def test_a_step_that_moves_a_vertex_is_refused(self):
        real = convert._step

        def crooked(*args):
            text, row = real(*args)
            item = next(i for i in idf.parse(text) if i.kind.casefold() == "buildingsurface:detailed")
            return text.replace(text[item.start:item.end], idf.render(item.kind, [*item.fields[:11], "77.7", *item.fields[12:]])), row
        with mock.patch.object(convert, "_step", crooked), self.assertRaisesRegex(convert.Failed, "vertices of .* are not the same as before"):
            convert.chain(make.workshop(1, "25.2"), "26.1", ROOT)

    def test_the_whole_way_of_an_old_model(self):
        """From 9.5 through the API: import, preview, convert, candidate, geometry, publish, new process, revert."""
        from fastapi.testclient import TestClient
        from twin_server import api, model_workspace
        old = make.workshop(1, "9.5")
        epw = next((ROOT / "WeatherData").glob("*OHare*.epw")).read_text(encoding="utf-8", errors="replace")
        with TestClient(api.create_app()) as c:
            active = c.get("/api/model/identity").json()
            sent = c.post("/api/model/imports", json={"kind": "calibrated", "title": "made", "model": {"name": "old.idf", "text": old}, "weather": {"name": "w.epw", "text": epw}, "calibration": {"nmbe_pct": 1.0}})
            self.assertEqual(sent.status_code, 201, sent.text)
            key = sent.json()["id"]
            self.assertEqual([f["code"] for f in sent.json()["findings"] if f["severity"] == "error"], ["version"])
            url = f"/api/model/imports/{key}"
            self.assertEqual(c.post(url + "/candidate").status_code, 422)
            way = c.get(url + "/conversion").json()
            self.assertEqual((way["plan"]["from"], way["plan"]["to"], len(way["plan"]["steps"]), way["job"], way["result"]), ("9.5", "26.1", 10, None, None))

            started = c.post(url + "/conversion")
            self.assertEqual(started.status_code, 202, started.text)
            self.assertEqual(c.post(url + "/conversion").status_code, 409)
            c.delete(url + "/conversion")
            self.assertEqual(self.wait(c, url)["job"]["state"], "stopped")
            self.assertNotIn("file", c.get(url).json()["conversion"])
            self.assertEqual(c.get("/api/model/identity").json(), active)

            c.post(url + "/conversion")
            done = self.wait(c, url)
            self.assertEqual(done["job"]["state"], "done", done["job"])
            r = done["result"]
            self.assertEqual(([s["from"] for s in r["steps"]][:2], len(r["steps"]), r["errors"]), (["9.5", "9.6"], 10, 0))
            for a, b in zip(r["steps"], r["steps"][1:]):
                self.assertTrue(re.fullmatch("[0-9a-f]{64}", a["tool_sha256"]) and b["input_sha256"])
            self.assertEqual((r["diff"]["counts"]["removed"], r["diff"]["counts"]["added"]), (0, 0))
            self.assertEqual(c.get(url + "/files/old.idf").content, old.encode())
            self.assertEqual(c.get(url).json()["calibration"]["status"], "declared")
            self.assertEqual(c.get("/api/model/identity").json(), active)

            candidate = c.post(url + "/candidate").json()
            shape = c.get("/api/model/geometry", params={"version": f"candidate:{candidate['id']}"}).json()
            want = geometry.build(idf.Model(make.workshop(1), idf.schema(ROOT)))
            self.assertEqual(shape["geometry_id"], want["geometry_id"])
            report = c.post(f"/api/model/candidates/{candidate['id']}/check").json()
            self.assertTrue(report["ok"], report["findings"][:5])
            self.assertEqual(c.get("/api/model/identity").json(), active)
            published = c.post(f"/api/model/candidates/{candidate['id']}/publish")
            self.assertEqual(published.status_code, 200, published.text)
        with TestClient(api.create_app()) as c:
            self.assertEqual(c.get("/api/model/geometry").json()["geometry_id"], want["geometry_id"])
            self.assertEqual(c.post("/api/model/revert", json={"version_id": "baseline"}).status_code, 200)
            back = c.get("/api/model/identity").json()
            self.assertEqual({k: v for k, v in back.items() if "sha256" in k or k == "drawing"}, {k: v for k, v in active.items() if "sha256" in k or k == "drawing"})

    def wait(self, c, url):
        for _ in range(3000):
            doc = c.get(url + "/conversion").json()
            if doc["job"]["state"] != "running":
                return doc
            time.sleep(0.1)
        self.fail("the conversion did not end")


if __name__ == "__main__":
    unittest.main()
