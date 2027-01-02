"""What the two pages get from the server: building, inputs, Guideline 14 result, one day, and the building file for the edge device."""
from __future__ import annotations

import functools
import gzip
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from energyplus_root import HAS_EP, ROOT  # noqa: E402
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))

from fastapi.testclient import TestClient  # noqa: E402
from physics_fixtures import TWO_ZONE  # noqa: E402
from twin_server import idf, model, model_workspace, pages  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402
from twin_server.store import SqliteRepository  # noqa: E402

HOUSE = model.calibrated_idf()
LIMITS = {"nmbe_pct": 5.0, "cvrmse_pct": 15.0}
read = lambda text: idf.Model(text, idf.schema(ROOT))


class BillTests(unittest.TestCase):
    """The one Guideline 14 result of a page: none, pass or fail."""

    def reference(self, **score):
        row = {"bill_kwh": 100.0, "model_kwh": 98.0, "baseline_kwh": 80.0}
        return {"months": [row] * 12, "monthly": {"pass": True, "nmbe_pct": 2.2, "cvrmse_pct": 2.1, "limits": LIMITS, **score}, "target": {"kind": "synthetic"}}

    def no_import(self, _):
        self.fail("no import is asked for")

    def test_none_is_no_result(self):
        for decision in ({"applies": False, "reason": "no score is known for this text"}, {"applies": None, "reason": "a supplier says so", "evidence": {"kind": "import", "import_id": "i", "verified": None}}):
            got = pages.bills(decision, self.reference(), self.no_import)
            self.assertEqual(got, {"state": "none", "limits": LIMITS, "why": decision["reason"]})

    def test_the_bundled_house_says_that_its_bills_are_made_up(self):
        decision = {"applies": True, "evidence": {"kind": "server"}}
        got = pages.bills(decision, self.reference(), self.no_import)
        self.assertEqual((got["state"], got["made_up"], got["nmbe"], got["cvrmse"], len(got["bills"]), got["model"][0], got["before"][0]), ("pass", True, 2.2, 2.1, 12, 98.0, 80.0))
        self.assertEqual(pages.bills(decision, self.reference(**{"pass": False}), self.no_import)["state"], "fail")
        self.assertFalse(pages.bills(decision, {**self.reference(), "target": {"kind": "measured"}}, self.no_import)["made_up"])

    def test_an_import_shows_the_months_only_of_the_check_that_counts(self):
        found = {"pass": False, "fuel": "gas", "nmbe_pct": 9.0, "cvrmse_pct": 20.0, "checked_at": "10:00"}
        decision = {"applies": True, "evidence": {"kind": "import", "import_id": "i", "verified": found}}
        ask = lambda at: pages.bills(decision, self.reference(), lambda _: {"calibration": {"verified": {**found, "checked_at": at, "measured_kwh": [5.0] * 12, "modeled_kwh": [6.0] * 12}}})
        self.assertEqual([ask("10:00")[k] for k in ("state", "made_up", "fuel", "nmbe", "bills", "model")], ["fail", False, "gas", 9.0, [5.0] * 12, [6.0] * 12])
        self.assertIsNone(ask("11:00")["bills"])


class DayTests(unittest.TestCase):
    def test_a_key_belongs_to_everything_that_changes_the_day(self):
        base = ("winter", "a" * 64, None, {"heating_setpoint_c": 20.0, "cooling_setpoint_c": 24.0})
        others = [("summer", *base[1:]), (base[0], "b" * 64, *base[2:]), (*base[:2], "w" * 64, base[3]), (*base[:3], {**base[3], "heating_setpoint_c": 21.0}), (*base[:3], {})]
        self.assertEqual(len({pages.Days.key(*x) for x in (base, *others)}), 6)
        self.assertEqual(pages.Days.key(*base), pages.Days.key(*base[:3], dict(reversed(base[3].items()))))

    def days(self, folder, run):
        rows = [{"ts": f"2026-01-{13 + i // 144:02d}T00:00", "values": {"zone_temp_c": float(i), "gone": None}} for i in range(289)]
        self.started, self.forgotten = [], []
        return pages.Days(folder, lambda doc: self.started.append(doc) or str(len(self.started)), run, lambda _: rows, lambda _: None, self.forgotten.append)

    def finished(self, days, key, seconds=10):
        end = time.monotonic() + seconds
        while key in days.jobs and "error" not in days.jobs[key] and time.monotonic() < end:
            time.sleep(0.01)

    def test_a_day_is_simulated_once_and_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            days = self.days(Path(folder), lambda _: {"status": "completed", "progress_pct": 100, "model_sha256": "a"})
            self.assertEqual(days.ask("winter", "k", {}), {"progress": 0})
            self.finished(days, "k")
            doc = json.loads(gzip.decompress(days.get("k")))
            self.assertEqual((doc["season"], doc["date"], doc["model_sha256"], list(doc["series"])), ("winter", "2026-01-14", "a", ["zone_temp_c"]))
            self.assertEqual((doc["series"]["zone_temp_c"][0], len(doc["series"]["zone_temp_c"])), (144.0, 145))  # the first day is not shown
            self.assertEqual((len(self.started), self.forgotten), (1, ["1"]))
            self.assertEqual(self.days(Path(folder), None).get("k"), days.get("k"))  # also after a restart

    def test_an_error_is_told_once_and_then_tried_again(self):
        days = self.days(None, lambda _: {"status": "failed", "error": "no licence"})
        days.ask("winter", "k", {})
        self.finished(days, "k")
        self.assertIn("no licence", days.ask("winter", "k", {})["error"])
        self.assertEqual(days.ask("winter", "k", {}), {"progress": 0})
        self.finished(days, "k")
        self.assertIsNone(days.get("k"))


@unittest.skipUnless(HAS_EP, "EnergyPlus 26.1 is not installed")
class ModelTests(unittest.TestCase):
    def test_inputs_are_shown_in_us_units(self):
        weather = "\n".join(["LOCATION,Town,ON,CAN,Made,1,43.0,-79.0,-5.0,170.0", *["x"] * 7, *(f"2002,1,{d},{h},60,x,{t},0,0,0,0,0,0,{sun},0" for d, h, t, sun in ((1, 1, -5, 0), (1, 12, 3, 500), (2, 1, -7, 0), (2, 12, 1, 9999)))])
        got = pages.inputs(read(HOUSE), HOUSE, "26.1.0", weather.encode(), "town.epw")
        # 8.05 and 6 W/m2, and constant setpoints of 21 and 24 °C
        self.assertEqual({r["name"]: r["value"] for r in got["energy"]}, {"Lighting": "0.748 W/ft²", "Plug loads": "0.557 W/ft²", "Air leakage": "0.389 air changes an hour", "Heat to": "70 °F", "Cool to": "75 °F"})
        self.assertEqual({w["name"]: w["r_ip"] for w in got["walls"]}, {"Wall": 11.4, "Roof": 19.9, "Floor": 0.3})
        self.assertIn("ConductionTransferFunction", [x["value"] for x in got["heat"]])
        self.assertEqual([got["weather"][k] for k in ("file", "place", "elevation_m")], ["town.epw", "Town, ON, CAN", 170.0])
        self.assertEqual(got["weather"]["days"], [{"month": 1, "day": 1, "low": -5.0, "high": 3.0, "sun": 0.5}, {"month": 1, "day": 2, "low": -7.0, "high": 1.0, "sun": 0.0}])
        self.assertIn({"name": "Plug loads", "value": "500 to 3,500 W"}, pages.energy(read(TWO_ZONE)))

    def test_a_model_of_a_part_of_the_year_shows_days_of_that_part(self):
        house = read(HOUSE).without("RunPeriod")
        days = lambda *periods: [d.strftime("%m-%d") for d in pages.seasons(functools.reduce(lambda m, p: m.append("RunPeriod", ["p", p[0], p[1], "", p[2], p[3], ""]), periods, house)).values()]
        self.assertEqual(days(), ["01-15", "07-15"])
        self.assertEqual(days((1, 1, 12, 31)), ["01-15", "07-15"])
        self.assertEqual(days((9, 1, 11, 20)), ["11-20", "09-02"])  # the day before belongs to the run and has to be in the period too
        self.assertEqual(days((11, 1, 2, 29)), ["01-15", "11-02"])  # over the end of the year, and a leap day
        self.assertEqual(days((1, 10, 1, 20), (7, 10, 7, 20)), ["01-15", "07-15"])
        self.assertEqual(days((3, 7, 3, 8)), ["01-15", "07-15"])  # a weekend has no working day with one before it

    def test_a_schedule_that_never_changes_is_a_constant_setpoint(self):
        m = read(HOUSE)
        before, fixed = pages.held(m), m.all("Schedule:Constant")
        m = m.without("Schedule:Constant")
        for i in fixed:
            m = m.append("Schedule:Compact", [i.get(0), "", "Through: 12/31", "For: AllDays", "Until: 24:00", i.get(2)])
        self.assertEqual((pages.held(m), list(before.values())), (before, [(21, 24)]))
        m = m.without("Schedule:Compact").append("Schedule:Compact", ["HeatSetpoint", "", "Through: 12/31", "For: AllDays", "Until: 06:00", 16, "Until: 24:00", 21])
        self.assertEqual(list(pages.held(m).values()), [(None, None)])

    def test_only_a_sensible_setpoint_of_a_known_room_reaches_a_run(self):
        house, two = read(HOUSE), read(TWO_ZONE)
        room = pages.building(house, "", {}, "")["zones"][0]["id"].split(":")[1]
        self.assertEqual(pages.commands(house, {}), {})
        self.assertEqual(pages.commands(house, {room: [20, 25.0]}), {"heating_setpoint_c": 20, "cooling_setpoint_c": 25.0})
        self.assertEqual(pages.commands(two, {"zone_b": [20, 25]}), {"zone_b.heating_setpoint_c": 20, "zone_b.cooling_setpoint_c": 25})
        for wrong in ([25, 20], [20, 20.5], [20], [20, 25, 30], [5, 25], [20, 36], [True, 25], ["20", 25], [float("nan"), 25], None):
            with self.subTest(wrong), self.assertRaisesRegex(ValueError, "at least 1"):
                pages.commands(two, {"zone_b": wrong})
        with self.assertRaisesRegex(ValueError, "no such room"):
            pages.commands(two, {"zone_c": [20, 25]})


@unittest.skipUnless(HAS_EP, "EnergyPlus 26.1 is not installed")
class RouteTests(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(create_app(EnergyPlusAdapter(ROOT)))
        self.c.__enter__()
        self.addCleanup(self.c.__exit__, None, None, None)
        self.addCleanup(model_workspace.revert, "baseline")

    def publish(self, text):
        store = model_workspace.ensure_baseline()
        store.publish_candidate(store.stage(text, "test")["id"])

    def file(self):
        answer = self.c.get("/api/pages/building-file")
        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertIn(".building.json", answer.headers["content-disposition"])
        doc = answer.json()
        self.assertEqual((doc["format"], set(doc)), ("building-package/v2", {"format", "id", "name", "made", "model_sha256", "weather_sha256", "calibration", "points", "link", "model"}))
        for secret in ("BuildingSurface:Detailed", "Schedule:Constant", "LOCATION,", "DESIGN CONDITIONS"):  # no IDF text and no weather file
            self.assertNotIn(secret.casefold(), answer.text.casefold())
        return doc

    def test_the_example_is_the_file_of_the_house(self):
        made, example = self.file(), json.loads((APP / "examples" / "house.building.json").read_text(encoding="utf-8"))
        own = ("made", "calibration", "weather_sha256")  # the time, and what depends on the EnergyPlus of this computer
        self.assertEqual({k: v for k, v in made.items() if k not in own}, {k: v for k, v in example.items() if k not in own})
        self.assertEqual(set(made["calibration"]), set(example["calibration"]))
        self.assertEqual(made["points"], ["zone_temp", "supply_air_temp", "outdoor_temp"])
        points = {p["point"]: p for p in made["link"]["points"]}
        self.assertEqual([n for n, p in points.items() if p["kind"] == "command"], ["heating_setpoint_c", "cooling_setpoint_c", "unit_enable"])
        self.assertEqual([n for n, p in points.items() if p["kind"] == "feedback"], ["heat_relay", "cool_relay"])
        self.assertEqual([n for n, p in points.items() if p.get("optional")], ["outdoor_humidity", "sun_direct", "sun_diffuse", "wind_speed", "wind_direction"])

    def test_the_step_of_the_edge_is_ten_minutes_or_what_was_asked_for(self):
        self.assertEqual(self.file()["link"]["step_minutes"], 10)
        self.assertEqual(self.c.get("/api/pages/building-file?step_minutes=5").json()["link"]["step_minutes"], 5)
        self.assertEqual(self.c.get("/api/pages/building-file?step_minutes=7").status_code, 422)

    def test_the_building_of_a_link_keeps_its_name_when_it_is_calibrated(self):
        house = self.file()["link"]["building"]
        self.publish(HOUSE.replace("0.3;", "0.31;", 1) if "0.3;" in HOUSE else HOUSE + "\n! calibrated\n")
        self.assertEqual(self.file()["link"]["building"], house)
        self.publish(TWO_ZONE)
        self.assertNotEqual(self.file()["link"]["building"], house)

    def test_two_shops_with_the_same_model_have_two_names(self):
        """Each has a server of its own. The mark lies with its data, so it outlives a restart and another calibration."""
        def name(folder):
            db = str(Path(folder) / "twin.db")
            with mock.patch.dict(os.environ, {"TWIN_DB": db}), TestClient(create_app(EnergyPlusAdapter(ROOT), repo=SqliteRepository(db))) as c:
                return c.get("/api/pages/building-file").json()["link"]["building"]
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
            first = name(one)
            self.assertEqual(name(one), first)
            self.assertNotEqual(name(two), first)
            self.assertEqual(first.rsplit("-", 1)[0], name(two).rsplit("-", 1)[0])

    def test_one_room_with_its_walls_its_neighbours_and_its_objects(self):
        answer = self.c.get("/api/pages/zone/zone:zone_one")
        self.assertEqual(answer.status_code, 200, answer.text)
        doc = answer.json()
        self.assertEqual([a["what"] for a in doc["around"]], ["North wall", "East wall", "South wall", "West wall", "Floor", "Roof"])
        self.assertEqual({a["to"] for a in doc["around"] if "wall" in a["what"]}, {"outdoors"})
        self.assertAlmostEqual(doc["floor_area_m2"], 80.0)
        self.assertTrue(doc["walls"] and doc["energy"] and doc["equipment"])
        self.assertIn("BuildingSurface:Detailed", doc["idf"])
        self.assertNotRegex(doc["idf"], r"(?im)^\s*(Construction|Material|RunPeriod)\s*,")
        self.publish(TWO_ZONE)
        room = self.c.get("/api/pages/zone/zone:zone_a").json()
        self.assertNotIn("Zone B Lights", room["idf"])
        self.assertEqual(self.c.get("/api/pages/zone/zone:nowhere").status_code, 404)

    def test_the_file_of_a_vav_building(self):
        self.publish(TWO_ZONE)
        doc = self.file()
        self.assertEqual(doc["points"], ["outdoor_temp", "room:zone_a", "room:zone_b", "temp:zone_a_vav_reheat.outlet_temp_c", "temp:zone_b_vav_reheat.outlet_temp_c", "temp:ahu_cooling_coil.outlet_temp_c", "temp:ahu.supply_temp_c",
                                         "damper:zone_a_vav_reheat.damper_fraction", "damper:zone_b_vav_reheat.damper_fraction", "valve:zone_a_reheat_coil", "valve:zone_b_reheat_coil", "valve:ahu_cooling_coil", "valve:ahu_heating_coil", "status:ahu_supply_fan"])
        points = {p["point"]: p for p in doc["link"]["points"]}
        self.assertEqual((points["zone_a"]["twin"], points["zone_a"]["unit"]), ("zone_a.temp_c", "degC"))
        self.assertEqual([n for n, p in points.items() if p["kind"] == "command"], [])  # nothing is written to this building
        asked = {n: p["unit"] for n, p in points.items() if n.startswith("physics:")}
        self.assertEqual((asked["physics:ahu.supply_flow_kg_s"], asked["physics:ahu_supply_fan.power_w"]), ("kg/s", "W"))
        self.assertEqual((doc["calibration"]["state"], [z["name"] for z in doc["model"]["zones"]]), ("none", ["Zone A", "Zone B"]))

    def test_the_pages_follow_the_active_model(self):
        ask = lambda what: self.c.get(f"/api/pages/{what}").json()
        house = ask("building")
        self.assertEqual((house["name"], len(house["zones"]), house["days"]), ("Small Office Box", 1, {"winter": "2026-01-15", "summer": "2026-07-15"}))
        self.assertIn("O'Hare".replace("'", "").casefold(), ask("inputs")["weather"]["place"].casefold())
        self.publish(TWO_ZONE)
        self.assertEqual((ask("guideline14")["state"], len(ask("building")["zones"])), ("none", 2))
        self.assertNotEqual(ask("building")["sha256"], house["sha256"])

    def test_a_day_through_the_api(self):
        url = "/api/pages/day/winter"
        self.assertEqual(self.c.get(url).status_code, 404)
        self.assertEqual(self.c.get("/api/pages/day/spring").status_code, 422)
        self.assertEqual(self.c.post(url, json={"rooms": {"attic": [20, 25]}}).status_code, 422)
        end = time.monotonic() + 90
        while (answer := self.c.post(url, json={})).status_code == 202 and time.monotonic() < end:
            time.sleep(0.2)
        self.assertEqual(answer.status_code, 200, answer.text)
        room = answer.json()["series"]["zone_temp_c"]
        self.assertEqual((answer.json()["date"][5:], len(room)), ("01-15", 145))
        self.assertGreater(min(room), 18)  # the house is heated to 21 °C
        self.assertEqual(self.c.get(url).json(), answer.json())
        self.assertEqual(self.c.get("/api/runs").json(), [])  # the run of a page takes no place


if __name__ == "__main__":
    unittest.main()
