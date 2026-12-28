"""Where things are: spaces, lists, glazed doors and room air nodes, as EnergyPlus 26.1 itself reports them."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))

from twin_server import advice, drawing, engine_log, idf, model, physics  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402

ADAPTER = EnergyPlusAdapter()
READY = ADAPTER.health().ok
BASE = (APP / "examples" / "two_zone" / "two_zone.idf").read_text(encoding="utf-8")
SPACES = "\nSpace,Sp A,Zone A;\nSpace,Sp B,Zone B;\nSpaceList,Some Spaces,SP A,Sp B;\nZoneList,Every Zone,zone a,ZONE B;\n"


def zones(more: str) -> dict:
    return {z["zone"]: z for z in advice.answers(BASE + SPACES + more)["zones"]}


class PlaceTests(unittest.TestCase):
    def test_an_air_flow_of_a_space_belongs_to_its_zone(self):
        text = BASE + SPACES
        for kind in ("ZoneInfiltration:DesignFlowRate", "ZoneVentilation:DesignFlowRate"):
            z = {x["zone"]: x["airflow"] for x in advice.answers(text + f"\n{kind},One,sp a,,Flow/Zone,0.01;\n{kind},Both,Some Spaces,,Flow/Zone,0.01;\n")["zones"]}
            key = "infiltration" if "Infil" in kind else "ventilation"
            self.assertLessEqual({"One", "Both"}, set(z["Zone A"][key]))
            self.assertIn("Both", z["Zone B"][key])
            self.assertNotIn("One", z["Zone B"][key])

    def test_one_object_is_not_counted_twice_in_a_zone(self):
        more = "Space,Sp A2,Zone A;\nSpaceList,Halves,Sp A,Sp A2;\nZoneInfiltration:DesignFlowRate,Halves Leak,Halves,,Flow/Zone,0.01;\n"
        self.assertEqual(zones(more)["Zone A"]["airflow"]["infiltration"].count("Halves Leak"), 1)

    def test_internal_mass_of_a_list_is_in_every_zone_of_it(self):
        z = zones("InternalMass,Desk,Inner Wall,Every Zone,,20;\nInternalMass,Shelf,Inner Wall,,Some Spaces,20;\nInternalMass,Safe,Inner Wall,,Sp A,20;\n")
        names = {k: {s["name"].casefold() for s in v["surfaces"] if s["class"] == "InternalMass"} for k, v in z.items()}
        self.assertEqual(names, {"Zone A": {"zone a desk", "sp a shelf", "safe"}, "Zone B": {"zone b desk", "sp b shelf"}})

    def test_every_kind_of_glass_is_a_window(self):
        wall = "Wall:Exterior,Plain,Outer Wall,Zone A,0,90,0,0,0,4,3;\n"
        z = zones(wall + "WindowMaterial:SimpleGlazingSystem,Pane,2.0,0.4;\nConstruction,Glass,Pane;\nGlazedDoor,Way Out,Glass,Plain,,,1,0,0,1,2;\nWindow:Interzone,Inside,Glass,Plain,Other,1,2,0,1,1;\nDoor,Solid,Outer Wall,Plain,1,3,0,0.5,2;\n")
        mine = {w["name"]: w["exterior"] for w in z["Zone A"]["windows"] if w["surface"] == "Plain"}
        self.assertEqual(mine, {"Way Out": True, "Inside": False})

    def test_a_capacitance_multiplier_reaches_a_list_and_is_not_taken_for_moisture(self):
        z = zones("ZoneCapacitanceMultiplier:ResearchSpecial,Mass,Every Zone,8,1,1,1;\n")
        self.assertEqual({k: v["zone_air"]["capacitance_multiplier"] for k, v in z.items()}, {"Zone A": 8.0, "Zone B": 8.0})
        said = lambda humidity: next(q["answer"] for q in advice.answers(BASE + f"\nZoneCapacitanceMultiplier:ResearchSpecial,Mass,,8,{humidity};\n")["questions"] if q["id"] == "moisture")
        self.assertNotIn("multiplier", said(1))
        self.assertIn("multiplier", said(5))

    def test_a_mundt_node_is_named_by_the_output_that_exists(self):
        nodes = "RoomAirModelType,Air,Zone A,OneNodeDisplacementVentilation,DIRECT;\nRoomAirSettings:OneNodeDisplacementVentilation,Zone A,0.1,0.001;\nRoomAir:Node,Low,MundtRoom,Zone A,0.5;\nRoomAir:Node,High,MundtRoom,Zone A,2.5;\nRoomAir:Node,Blow,Inlet,Zone A,1.1;\n"
        got = advice.sensor(BASE + "\n" + nodes, "Zone A", "wall", {"height_m": 1.0})
        if got["variable"] is None:
            self.fail(got["why"])
        self.assertEqual((got["variable"], got["key"]), ("Room Air Node Air Temperature", "Low"))


class DrawingTests(unittest.TestCase):
    def test_a_physics_choice_of_a_zone_does_not_change_the_drawing(self):
        house = model.calibrated_idf()
        zone = next(i.get(0) for i in idf.Model(house).all("Zone"))
        for setting in ("zone_inside_convection", "zone_outside_convection"):
            changed = physics.preview(house, [{"id": setting, "value": "TARP", "name": zone}])["idf"]
            self.assertNotEqual(changed, house)
            self.assertEqual(drawing.of(changed)["kind"], "bundled_house")

    def test_a_moved_zone_still_does(self):
        m = idf.Model(model.calibrated_idf())
        item = next(iter(m.all("Zone")))
        self.assertIsNone(drawing.of(m.set(item, 2, 5).text)["kind"])


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed")
class EngineTests(unittest.TestCase):
    def test_energyplus_uses_the_same_names_and_zones(self):
        more = "InternalMass,Desk,Inner Wall,Every Zone,,20;\nInternalMass,Shelf,Inner Wall,,Some Spaces,20;\nInternalMass,Safe,Inner Wall,,Sp A,20;\n"
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "in.idf").write_text(BASE + SPACES + more + "\nOutput:Surfaces:List,Details;\n", encoding="utf-8")
            Path(folder, "in.epw").write_bytes(ADAPTER.weather())
            exe = next(p for p in (ADAPTER.root / "energyplus.exe", ADAPTER.root / "energyplus") if p.exists())
            done = subprocess.run([str(exe), "-D", "-w", "in.epw", "in.idf"], cwd=folder, capture_output=True, timeout=100)
            self.assertEqual(done.returncode, 0)
            used = engine_log.used_physics(Path(folder, "eplusout.eio").read_text(encoding="utf-8", errors="replace"))
        rows = [s for z in advice.answers(BASE + SPACES + more, engine=used)["zones"] for s in z["surfaces"] if s["class"] == "InternalMass"]
        self.assertEqual(len(rows), 5)
        self.assertEqual({s["conduction"]["basis"] for s in rows}, {"engine"})


if __name__ == "__main__":
    unittest.main()
