"""The geometry of a model is the geometry EnergyPlus builds from it, and what can not be drawn is said."""
from __future__ import annotations

import math
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))

from fastapi.testclient import TestClient  # noqa: E402
from twin_server import geometry, idf, model  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402

ROOT = Path(os.environ.get("ENERGYPLUS_DIR") or "no-energyplus")
SCHEMA = idf.schema(ROOT)
EXE = ROOT / ("energyplus.exe" if os.name == "nt" else "energyplus")
EXAMPLES = ROOT / "ExampleFiles"
READY = SCHEMA is not None and EXE.is_file()

HEAD = """Version,26.1;
Building,Test,{north},City,0.04,0.4,FullExterior,25,6;
GlobalGeometryRules,{start},{entry},{coordinates},,{coordinates};
"""
ZONE = "Zone,{name},{turn},{x},{y},0,1,{multiplier};\n"
BOX = (  # name, type, boundary, vertices from the upper left corner, counterclockwise from outside
    ("Floor", "Floor", "Ground", ((0, 0, 0), (0, 4, 0), (6, 4, 0), (6, 0, 0))),
    ("Roof", "Roof", "Outdoors", ((0, 4, 3), (0, 0, 3), (6, 0, 3), (6, 4, 3))),
    ("South", "Wall", "Outdoors", ((0, 0, 3), (0, 0, 0), (6, 0, 0), (6, 0, 3))),
    ("East", "Wall", "Outdoors", ((6, 0, 3), (6, 0, 0), (6, 4, 0), (6, 4, 3))),
    ("North", "Wall", "Outdoors", ((6, 4, 3), (6, 4, 0), (0, 4, 0), (0, 4, 3))),
    ("West", "Wall", "Outdoors", ((0, 4, 3), (0, 4, 0), (0, 0, 0), (0, 0, 3))))


def box(north=0, turn=0, x=0, y=0, start="UpperLeftCorner", entry="Counterclockwise", coordinates="Relative", multiplier=1, extra="", leave_out=()) -> str:
    out = [HEAD.format(north=north, start=start, entry=entry, coordinates=coordinates), ZONE.format(name="Room", turn=turn, x=x, y=y, multiplier=multiplier)]
    for name, type_, boundary, points in BOX:
        if name in leave_out:
            continue
        if entry == "Clockwise":
            points = (points[0], *points[:0:-1])
        out.append(f"BuildingSurface:Detailed,{name},{type_},C,Room,,{boundary},,,,,{len(points)},{','.join(str(v) for p in points for v in p)};\n")
    return "".join(out) + extra


def read(text: str) -> dict:
    return geometry.build(idf.Model(text, SCHEMA))


def corners(row: dict) -> list[tuple[float, ...]]:
    return [tuple(row["vertices"][i:i + 3]) for i in range(0, len(row["vertices"]), 3)]


def named(rows: list[dict], name: str) -> dict:
    return next(r for r in rows if r["name"].casefold() == name.casefold())


@unittest.skipUnless(SCHEMA, "needs Energy+.schema.epJSON (ENERGYPLUS_DIR)")
class Rules(unittest.TestCase):
    def test_box(self):
        out = read(box(extra="FenestrationSurface:Detailed,Pane,Window,G,South,,,,2,4,1,0,2, 1,0,1, 3,0,1, 3,0,2;\n"))
        zone = out["zones"][0]
        self.assertEqual((zone["floor_area_m2"], zone["volume_m3"], zone["floor"]), (24.0, 72.0, 0))
        self.assertEqual([(named(out["surfaces"], n)["azimuth"], named(out["surfaces"], n)["tilt"]) for n in ("South", "East", "North", "West")],
                         [(180.0, 90.0), (90.0, 90.0), (0.0, 90.0), (270.0, 90.0)])
        self.assertEqual((named(out["surfaces"], "Roof")["tilt"], named(out["surfaces"], "Floor")["tilt"], named(out["surfaces"], "Roof").get("azimuth")), (0.0, 180.0, None))
        pane = out["fenestration"][0]
        self.assertEqual((pane["parent"], pane["area_m2"], pane["multiplier"], pane["azimuth"]), ("South", 2.0, 2.0, 180.0))
        south = named(out["surfaces"], "South")
        self.assertEqual((south["area_m2"], south["net_area_m2"]), (18.0, 14.0))

    def test_north_axis_zone_origin_and_relative_north(self):
        out = read(box(north=30, turn=60, x=10))
        self.assertEqual(named(out["surfaces"], "South")["azimuth"], 270.0)
        x, y = 10 * math.cos(math.radians(30)), -10 * math.sin(math.radians(30))  # the origin turns with the building
        self.assertIn((round(x, 4), round(y, 4), 0.0), corners(named(out["surfaces"], "Floor")))

    def test_world_coordinates_ignore_north_and_zone(self):
        out = read(box(north=30, turn=60, x=10, coordinates="World"))
        self.assertEqual(named(out["surfaces"], "South")["azimuth"], 180.0)
        self.assertIn((0.0, 0.0, 0.0), corners(named(out["surfaces"], "Floor")))

    def test_clockwise_entry_still_faces_out(self):
        out = read(box(entry="Clockwise"))
        self.assertEqual((named(out["surfaces"], "South")["azimuth"], named(out["surfaces"], "Roof")["tilt"]), (180.0, 0.0))

    def test_simple_objects_match_detailed_ones(self):
        text = (HEAD.format(north=0, start="UpperLeftCorner", entry="Counterclockwise", coordinates="Relative") + ZONE.format(name="Room", turn=0, x=0, y=0, multiplier=1)
                + "Wall:Exterior,South,C,Room,,180,90,0,0,0,6,3;\nRoof,Top,C,Room,,180,0,0,0,3,6,4;\nWindow,Pane,G,South,,1,1,1,2,1;\n")
        out = read(text)
        self.assertEqual(set(corners(named(out["surfaces"], "South"))), set(BOX[2][3]))
        self.assertEqual(set(corners(named(out["surfaces"], "Top"))), set(BOX[1][3]))
        self.assertEqual(set(corners(out["fenestration"][0])), {(1, 0, 1), (3, 0, 1), (3, 0, 2), (1, 0, 2)})

    def test_an_open_zone_has_no_volume(self):
        self.assertIsNone(read(box(leave_out=("Roof",)))["zones"][0]["volume_m3"])

    def test_surfaces_facing_each_other_are_paired(self):
        second = (ZONE.format(name="Next", turn=0, x=0, y=0, multiplier=4)
                  + "BuildingSurface:Detailed,Back,Wall,C,Next,,Surface,East,,,,4,6,4,3,6,4,0,6,0,0,6,0,3;\n")
        out = read(box(extra=second).replace("East,Wall,C,Room,,Outdoors,,", "East,Wall,C,Room,,Surface,Back,"))
        self.assertEqual((named(out["surfaces"], "East")["pair"], named(out["surfaces"], "Back")["pair"]), ("Back", "East"))
        self.assertEqual(out["zones"][1]["multiplier"], 4)
        self.assertEqual(len(out["surfaces"]), 7, "a multiplier is reported, never copied")

    def test_unsupported_things_are_named(self):
        out = read(box(extra="FenestrationSurface:Detailed,Lost,Window,G,Nowhere,,,,1,4,1,0,2,1,0,1,3,0,1,3,0,2;\n"
                             "BuildingSurface:Detailed,Thin,Wall,C,Room,,Outdoors,,,,,2,0,0,0,1,0,0;\nInternalMass,Desks,C,Room,,10;\n"))
        self.assertEqual({u["name"] for u in out["unsupported"]}, {"Lost", "Thin", "Desks"})
        self.assertTrue(all(u["why"] for u in out["unsupported"]))

    def test_a_second_surface_of_the_same_name_is_named(self):
        text = box()
        wall = next(p for p in text.split(";") if p.strip().startswith("BuildingSurface:Detailed,"))
        self.assertIn("same name", read(text + wall.strip() + ";")["unsupported"][0]["why"])

    def test_a_given_ceiling_height_makes_the_volume(self):
        plain = read(box())["zones"][0]
        self.assertEqual(plain["volume_source"], "surfaces")
        text = re.sub(r"(?m)^(\s*Zone,Room(?:,[^,;]*){6});", r"\1,2;", box())
        self.assertNotEqual(text, box())
        zone = read(text)["zones"][0]
        self.assertEqual((zone["volume_source"], zone["volume_m3"]), ("ceiling height", round(2 * plain["floor_area_m2"], 2)))

    def test_identity_of_the_shape(self):
        self.assertEqual(read(box())["geometry_id"], read("! a comment\n" + box())["geometry_id"])
        self.assertNotEqual(read(box())["geometry_id"], read(box(north=1))["geometry_id"])

    def test_limit(self):
        before, geometry.MAX_SURFACES = geometry.MAX_SURFACES, 4
        try:
            out = read(box())
        finally:
            geometry.MAX_SURFACES = before
        self.assertEqual((out["truncated"], len(out["surfaces"]), out["totals"]["surfaces"]), (True, 4, 6))

    def test_terminals_and_loop_come_from_the_graph(self):
        out = read((APP / "examples" / "two_zone" / "two_zone.idf").read_text(encoding="utf-8"))
        self.assertEqual(len(out["zones"]), 2)
        for zone in out["zones"]:
            self.assertTrue(zone["terminals"], zone["name"])
            self.assertTrue(zone["air_loops"], zone["name"])


@unittest.skipUnless(SCHEMA, "needs Energy+.schema.epJSON (ENERGYPLUS_DIR)")
class Route(unittest.TestCase):
    def test_geometry_of_the_model_that_was_asked_for(self):
        with TestClient(create_app(EnergyPlusAdapter())) as http:
            identity = http.get("/api/model/identity", params={"version": "baseline"}).json()
            answer = http.get("/api/model/geometry", params={"version": "baseline"})
            self.assertEqual(answer.status_code, 200, answer.text)
            body = answer.json()
            self.assertEqual((body["selector"], body["sha256"], body["version_id"]), ("baseline", identity["sha256"], identity["version_id"]))
            self.assertTrue(body["surfaces"] and body["zones"] and body["geometry_id"])
            self.assertEqual(http.get("/api/model/geometry", params={"version": "0" * 12}).status_code, 404)


# --- against EnergyPlus ------------------------------------------------------------------------
def eio(text: str, epw: Path, folder: Path) -> list[list[str]]:
    """The surfaces EnergyPlus itself builds from a text. Only the design days are started where there are some; the report is written before them."""
    for kind in ("SimulationControl", "Output:Surfaces:List"):
        text = re.sub(rf"(?im)^[ \t]*{kind}\s*,(?:![^\n]*\n|[^;!])*;", "", text)
    design = re.search(r"(?im)^[ \t]*SizingPeriod:DesignDay\s*,", text) is not None
    control = f"\nSimulationControl,No,No,No,{'Yes,No' if design else 'No,Yes'};\nOutput:Surfaces:List,DetailsWithVertices;\n"
    (folder / "in.idf").write_text(text + control, encoding="latin-1")
    subprocess.run([str(EXE), *(["-D"] if design else []), "-w", str(epw), "-d", str(folder), str(folder / "in.idf")], capture_output=True, timeout=600, check=False)
    return [[f.strip() for f in line.split(",")] for line in (folder / "eplusout.eio").read_text(encoding="latin-1").splitlines()]


def _angle(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def differences(text: str, rows: list[list[str]]) -> tuple[list[str], dict[str, int]]:
    """Every difference between the drawing and EnergyPlus, and how much was compared."""
    out = read(text)
    found: list[str] = []
    count = {"surfaces": 0, "windows": 0, "shading": 0, "zones": 0, "pairs": 0, "volumes": 0}
    mine = {r["name"].upper(): (kind, r) for kind in ("surfaces", "fenestration", "shading") for r in out[kind]}
    seen = set()
    for row in rows:
        if row[0] not in ("HeatTransfer Surface", "Shading Surface") or row[1].upper().startswith(("IZ-", "MIR-")) or row[2] == "Internal Mass":
            continue
        name = row[1].upper()
        if name not in mine:
            found.append(f"{row[1]}: EnergyPlus has it and the drawing has not")
            continue
        seen.add(name)
        kind, r = mine[name]
        count["windows" if kind == "fenestration" else kind] += 1
        sides = int(float(row[26]))
        theirs = [tuple(float(v) for v in row[27 + 3 * i:30 + 3 * i]) for i in range(sides)]
        points = corners(r)
        if len(points) != sides or any(min(math.dist(p, q) for q in points) > 0.03 for p in theirs):
            found.append(f"{row[1]}: vertices {theirs} and here {points}")
        gross, azimuth, tilt = float(row[10]), float(row[12]), float(row[13])
        area = r["area_m2"] * (r.get("multiplier", 1) if kind == "fenestration" else 1)
        if abs(area - gross) > max(0.005 * gross, 0.0051):
            found.append(f"{row[1]}: area {gross} m2 and here {area}")
        if kind == "shading":
            continue
        if abs(r["tilt"] - tilt) > 0.5:
            found.append(f"{row[1]}: tilt {tilt} and here {r['tilt']}")
        if r.get("azimuth") is not None and 1 < tilt < 179 and _angle(r["azimuth"], azimuth) > 0.5:
            found.append(f"{row[1]}: azimuth {azimuth} and here {r['azimuth']}")
        if kind == "surfaces" and r["boundary"].casefold() == "surface":
            other = row[17].upper()
            if other != name:
                count["pairs"] += 1
                if (r.get("pair") or "").upper() != other:
                    found.append(f"{row[1]}: faces {other} and here {r.get('pair')}")
    found += [f"{r['name']}: drawn, and EnergyPlus does not list it" for name, (_, r) in mine.items() if name not in seen]
    zones = {z["name"].upper(): z for z in out["zones"]}
    for row in rows:
        if row[0] != "Zone Information" or row[1].upper() not in zones:
            continue
        z = zones[row[1].upper()]
        count["zones"] += 1
        if any(abs(a - float(b)) > 0.011 for a, b in zip(z["origin"], row[3:6])):
            found.append(f"{row[1]}: origin {row[3:6]} and here {z['origin']}")
        if (z["multiplier"], z["list_multiplier"]) != (float(row[10]), float(row[11])):
            found.append(f"{row[1]}: multiplier {row[10]} x {row[11]} and here {z['multiplier']} x {z['list_multiplier']}")
        if abs((z["floor_area_m2"] or 0) - float(row[22])) > max(0.005 * float(row[22]), 0.011):
            found.append(f"{row[1]}: floor area {row[22]} and here {z['floor_area_m2']}")
        if z["volume_m3"] is not None:
            count["volumes"] += 1
            if abs(z["volume_m3"] - float(row[19])) > max(0.005 * float(row[19]), 0.011):
                found.append(f"{row[1]}: volume {row[19]} and here {z['volume_m3']}")
    return found, count


def example(name: str) -> str:
    return (EXAMPLES / name).read_text(encoding="latin-1")


def turned(text: str) -> str:
    """The same file with a turned building and turned zones, which no example combines with simple objects."""
    m = idf.Model(text, SCHEMA)
    m = m.set(m.one("Building"), 1, 30)
    for n, name in enumerate([z.get(0) for z in m.all("Zone")]):
        m = m.set(m.one("Zone", name), 1, 15 * (n + 1))
    return m.text


BUILDABLE = """Material,Slab,Rough,0.1,1,2000,900;
Construction,C,Slab;
WindowMaterial:SimpleGlazingSystem,Glazing,2.5,0.5;
Construction,G,Glazing;
Site:Location,Here,42,-87,-6,200;
SizingPeriod:DesignDay,Day,7,21,SummerDesignDay,30,10,DefaultMultipliers,,WetBulb,20,,,,,100000,3,180,No,No,No,ASHRAEClearSky,,,,,1;
"""


def started(corner: str, **more) -> str:
    """The box with its vertices listed from another corner, a window on a wall and on the roof, and shading of every kind."""
    turn = ("UpperLeftCorner", "LowerLeftCorner", "LowerRightCorner", "UpperRightCorner").index(corner)
    text = box(start=corner, **more)

    def rotate(match: re.Match) -> str:
        values = match[2].split(",")
        points = [values[i:i + 3] for i in range(0, len(values), 3)]
        step = -turn % 4 if more.get("entry") == "Clockwise" else turn
        return match[1] + ",".join(v for p in points[step:] + points[:step] for v in p) + ";"

    text = re.sub(r"(BuildingSurface:Detailed,.*?,,,,,4,)(.*);", rotate, text)
    return (text + BUILDABLE + "Window,Pane,G,South,,1,1,0.8,2,1.2;\nWindow,Sky,G,Roof,,1,1,0.5,2,1;\nDoor,Entry,C,North,1,0.5,0,1,2.1;\n"
            "Shading:Overhang,Hood,Pane,0.3,60,0.2,0.4,0.8;\nShading:Fin,Blade,Pane,0.2,0.1,0.3,70,0.5,0.3,0.2,0.1,110,0.6;\n"
            "Shading:Building,Screen,135,80,8,-2,0,3,2;\nShading:Site,Fence,90,90,-4,0,0,5,2;\n"
            "Shading:Building:Detailed,Flag,,4,9,0,3,9,0,0,11,0,0,11,0,3;\nShading:Site:Detailed,Pole,,3,-6,1,4,-6,1,0,-5,1,0;\n"
            "Shading:Zone:Detailed,Lip,South,,4,0,0,3,0,-1,3,6,-1,3,6,0,3;\n")


@unittest.skipUnless(READY, "needs EnergyPlus (ENERGYPLUS_DIR)")
class AgainstEnergyPlus(unittest.TestCase):
    def compare(self, text: str, least: int):
        with tempfile.TemporaryDirectory() as folder:
            found, count = differences(text, eio(text, model.weather_file(ROOT), Path(folder)))
        self.assertGreaterEqual(count["surfaces"], least, count)
        self.assertEqual(found[:20], [], f"{len(found)} differences, compared {count}")

    def test_every_starting_corner(self):
        for corner in ("UpperLeftCorner", "LowerLeftCorner", "LowerRightCorner", "UpperRightCorner"):
            for entry in ("Counterclockwise", "Clockwise"):
                with self.subTest(corner=corner, entry=entry):
                    self.compare(started(corner, entry=entry, north=25, turn=40, x=3, y=-2), 6)

    def test_a_floor_written_upside_down(self):
        text = box(extra=BUILDABLE).replace("4,0,0,0,0,4,0,6,4,0,6,0,0;", "4,6,0,0,6,4,0,0,4,0,0,0,0;")
        self.assertEqual(named(read(text)["surfaces"], "Floor")["tilt"], 180.0)
        self.compare(text, 6)

    def test_house(self):
        self.compare(model.calibrated_idf(), 6)

    def test_two_zone(self):
        self.compare((APP / "examples" / "two_zone" / "two_zone.idf").read_text(encoding="utf-8"), 10)

    def test_simple_objects_in_world_coordinates(self):
        self.compare(example("4ZoneWithShading_Simple_1.idf"), 20)

    def test_simple_objects_in_relative_coordinates(self):
        self.compare(example("4ZoneWithShading_Simple_2.idf"), 20)

    def test_simple_objects_in_a_turned_building(self):
        self.compare(turned(example("4ZoneWithShading_Simple_2.idf")), 20)

    def test_world_coordinates_with_a_north_axis(self):
        self.compare(example("GeometryTest.idf"), 20)

    def test_turned_building(self):
        self.compare(example("ShopWithPVandStorage.idf"), 20)

    def test_spaces(self):
        self.compare(example("5ZoneAirCooledWithSpaces.idf"), 30)

    def test_clockwise_from_the_lower_left(self):
        self.compare(example("ASHRAE901_ApartmentMidRise_STD2019_Denver.idf"), 100)

    def test_large_office(self):
        self.compare(example("ASHRAE901_OfficeLarge_STD2019_Denver.idf"), 100)


if __name__ == "__main__":
    unittest.main()
