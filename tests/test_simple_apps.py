"""The office and site apps (energyplus-twin/viewer/simple): score, model reading, and the building package between them. No server, no EnergyPlus."""
import importlib.util
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("simple_serve", Path(__file__).resolve().parents[1] / "energyplus-twin/viewer/simple/serve.py")
serve = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serve)


def package(**change):
    day = {"date": "2026-01-15", "step_min": 10, "series": {"zone_temp_c": [20.0] * 145}}
    return {"format": serve.PACKAGE, "id": "shed", "name": "Shed", "model_sha256": "a" * 64, "calibration": {"pass": True},
            "model": {"sha256": "a" * 64, "zones": [{"name": "Z"}], "surfaces": [{"name": "S"}]}, "days": {"winter": day, "summer": day}, **change}


PLANT = {"equipment": [{"id": "cooling_coil:cc", "category": "cooling coil"}, {"id": "terminal:box", "category": "air terminal", "type": "AirTerminal:SingleDuct:VAV:Reheat"},
                       {"id": "terminal:dry", "category": "air terminal", "type": "AirTerminal:SingleDuct:VAV:NoReheat"}, {"id": "fan:sf", "category": "fan"}],
         "points": [{"name": f"{n}.outlet_temp_c", "object": o} for n, o in (("cc", "cooling_coil:cc"), ("box", "terminal:box"), ("dry", "terminal:dry"))] + [{"name": "box.damper_fraction", "object": "terminal:box"}, {"name": "box.outlet_flow_kg_s", "object": "terminal:box"}, {"name": "cc.total_cooling_w", "object": "cooling_coil:cc"}]}


class SimpleApps(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        old, serve.CACHE = serve.CACHE, Path(folder.name)
        self.addCleanup(setattr, serve, "CACHE", old)

    def start(self, site):
        server = ThreadingHTTPServer(("127.0.0.1", 0), serve.Page)
        server.first_page, server.site = ("index.html" if site else "office.html"), site
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}"

    def ask(self, url, body=None, **headers):
        request = urllib.request.Request(url, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(request, timeout=10) as answer:
                return answer.status, json.load(answer)
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, json.load(exc)

    def test_score_by_hand(self):
        same = serve.score([100.0] * 12, [100.0] * 12)
        self.assertEqual((same["nmbe"], same["cvrmse"], same["pass"]), (0, 0, True))
        low = serve.score([100.0] * 12, [90.0] * 12)  # 10 too low each month: 120 / (11 * 100), and the root of 1200 / 11
        self.assertEqual((low["nmbe"], low["cvrmse"], low["pass"]), (10.91, 10.44, False))
        swing = serve.score([100.0] * 12, [80.0, 120.0] * 6)  # the year is right and the months are not
        self.assertEqual((swing["nmbe"], swing["pass"]), (0, False))

    def test_objects_of_a_model(self):
        found = serve.objects("Material, Brick, Rough, 0.1, 0.5;  ! a comment; with, signs\n\nConstruction,\n  Wall,  !- Name\n  Brick;\n")
        self.assertEqual(found["material"], [["Brick", "Rough", "0.1", "0.5"]])
        self.assertEqual(found["construction"], [["Wall", "Brick"]])

    def test_a_package_reaches_the_site(self):
        site = self.start(True)
        self.assertEqual(self.ask(site + "/data/buildings"), (200, []))
        self.assertEqual(self.ask(site + "/data/package", package())[0], 200)
        self.assertEqual(self.ask(site + "/data/buildings"), (200, [{"id": "shed", "name": "Shed"}]))
        self.assertEqual(self.ask(site + "/data/shed/model")[1]["calibration"], {"pass": True})
        self.assertEqual(len(self.ask(site + "/data/shed/day/winter")[1]["series"]["zone_temp_c"]), 145)

    def test_what_is_no_package_changes_nothing(self):
        site = self.start(True)
        for wrong in (None, [], {}, package(format="other"), package(id="../up"), package(model_sha256="b" * 64), package(days={})):
            self.assertEqual(self.ask(site + "/data/package", {"x": 1} if wrong is None else wrong)[0], 422, wrong)
        self.assertEqual(list(serve.CACHE.iterdir()), [])

    def test_other_pages_and_the_office_can_not_load(self):
        self.assertEqual(self.ask(self.start(True) + "/data/package", package(), Origin="http://elsewhere.example")[0], 403)
        self.assertEqual(self.ask(self.start(False) + "/data/package", package())[0], 404)

    def test_bills_need_twelve_good_numbers(self):
        office = self.start(False)
        for wrong in ([1] * 11, [1] * 11 + [-1], ["1"] * 12, [0] * 12, [True] * 12):
            self.assertEqual(self.ask(office + "/data/house/bills", wrong)[0], 422, wrong)
        self.assertEqual(self.ask(office + "/data/house/bills", [5] * 12)[0], 200)
        self.assertEqual(serve.stored("house-bills.json"), [5] * 12)

    def test_only_a_sensible_setpoint_reaches_a_run(self):
        one = [{"name": f"zone_one.{x}_setpoint_c", "writable": True} for x in ("heating", "cooling")]
        two = one + [{"name": f"zone_two.{x}_setpoint_c", "writable": True} for x in ("heating", "cooling")]
        with patch.object(serve, "ask", return_value={"points": one}):
            self.assertEqual(serve.setpoints("house", {"zone_one": [20, 25.0]}), {"heating_setpoint_c": 20, "cooling_setpoint_c": 25.0})
            for wrong in (None, {}, {"zone_one": [25, 20]}, {"zone_one": [20]}, {"zone_one": [5, 25]}, {"zone_one": [True, 25]}, {"zone_one": [float("nan"), 25]}, {"other": [20, 25]}):
                with self.assertRaises(ValueError, msg=str(wrong)):
                    serve.setpoints("house", wrong)
        with patch.object(serve, "ask", return_value={"points": two}):
            self.assertEqual(serve.setpoints("house", {"zone_two": [20, 25]}), {"zone_two.heating_setpoint_c": 20, "zone_two.cooling_setpoint_c": 25})

    def test_a_try_needs_the_model_of_the_package(self):
        with patch.object(serve, "inputs_of", return_value=("b" * 64, "w")), self.assertRaises(ValueError):
            serve.day("house", "winter", {"heating_setpoint_c": 20}, "a" * 64)
        self.assertEqual(self.ask(self.start(False) + "/data/house/try/winter", {"zone_one": [20, 25]})[0], 404)  # the office has no thermostats

    def test_weather_by_day(self):
        rows = [f"2002,1,{d},{h},60,x,{t},0,0,0,0,0,0,{sun},0" for d, h, t, sun in ((1, 1, -5, 0), (1, 12, 3, 500), (2, 1, -7, 0), (2, 12, 1, 9999))]
        with patch.object(serve, "text_of", return_value="\n".join(["LOCATION,Town,ON,CAN,Made,1,43.0,-79.0,-5.0,170.0", *["x"] * 7, *rows])):
            w = serve.weather("house")
        self.assertEqual((w["place"], w["elevation_m"]), ("Town, ON, CAN", 170.0))
        self.assertEqual(w["days"], [{"month": 1, "day": 1, "low": -5.0, "high": 3.0, "sun": 0.5}, {"month": 1, "day": 2, "low": -7.0, "high": 1.0, "sun": 0.0}])

    def test_the_newest_minute_with_both(self):
        zone = {"point": "a", "twin": "a.temp_c", "sensor": "ok", "state": ["ok"] * 3, "age_s": [0] * 3, "measured": [20.0, 21.0, 22.0], "simulated": [19.0, 20.5, None]}
        doc = {"session": "s", "minutes": [{"target": f"2026-01-01T10:0{i}:00+00:00", "status": "issued"} for i in range(3)], "zones": [zone, {**zone, "point": "old", "state": ["stale"] * 3, "age_s": [480, 540, 600]}, {**zone, "simulated": [None] * 3}]}
        relay, silent = {"point": "heat_relay", "value": 0.0, "simulated": None}, {"point": "cool_relay", "value": None, "simulated": None}
        wall = {"point": "physics:south_wall_in_c", "value": None, "simulated": 15.5}
        with patch.object(serve, "ask", side_effect=lambda b, path: {"session": "s", "points": [relay, silent, wall]} if path == "/api/live/latest" else doc):
            self.assertEqual(serve.rooms_now("house"), {"session": "s", "rooms": [{"point": "a", "twin": "a.temp_c", "at": "2026-01-01T10:01:00+00:00", "sensor": 21.0, "model": 20.5, "good": True, "held": False},
                                                                  {"point": "old", "twin": "a.temp_c", "at": "2026-01-01T09:52:00+00:00", "sensor": 21.0, "model": 20.5, "good": False, "held": False}], "points": [relay, wall]})
            doc["minutes"][1]["status"] = "withheld"  # the outdoor temperature is too old, and the rooms go on
            self.assertEqual([r["held"] for r in serve.rooms_now("house")["rooms"]], [True, True])
            doc["minutes"][1]["status"], doc["minutes"][2]["status"] = "issued", "withheld"  # the reading of the withheld minute is late: the pair before is no comparison of now
            self.assertEqual([(r["at"][14:16], r["held"]) for r in serve.rooms_now("house")["rooms"]], [("01", True), ("52", True)])
            doc["session"] = "of another link"
            self.assertEqual(serve.rooms_now("house"), {"session": None, "rooms": [], "points": []})

    def test_rooms_that_miss_their_setpoint(self):
        import gzip
        path, flat = serve.CACHE / "day.gz", lambda v: [v] * 145
        series = {f"{room}{x}": flat(v) for room, t in (("cold", 5.0), ("fine", 21.0), ("warm", 30.0)) for x, v in ((".temp_c", t), (".heating_setpoint_sensed_c", 20.0), (".cooling_setpoint_sensed_c", 24.0))}
        path.write_bytes(gzip.compress(json.dumps({"series": {**series, "supply.temp_c": flat(13.0)}}).encode()))
        self.assertEqual(serve.off_setpoint(path, 0), {"rooms": 3, "cold": 1, "warm": 1})

    def test_practice_follows_the_running_model(self):
        series, noon = {"a.temp_c": [10.0] * 145}, serve.datetime(2026, 1, 15, 12, tzinfo=serve.timezone.utc)
        before, now = (serve.practice_readings(series, noon, {"a": "a.temp_c"}, 0, m)[0]["value"] for m in (None, {"a": 20.0}))
        self.assertAlmostEqual(now - before, 10, delta=0.5)

    def test_a_link_brings_every_room(self):
        series = {f"room_{i}.temp_c": [20.0] * 145 for i in range(3)}
        sent = []

        def ask(building, path, body=None):
            sent.append((path, body))
            return {"/api/model/graph": {"zones": [{"id": f"zone:room_{i}"} for i in range(4)], **PLANT}, "/api/live": {"on": False}}.get(path, {})
        with patch.object(serve, "ask", ask), patch.object(serve, "winter", return_value=series):
            self.assertEqual([r["id"] for r in serve.point_list("house")["bindings"]], ["outdoor_temp", "room:room_0", "room:room_1", "room:room_2", "temp:cc.outlet_temp_c", "temp:box.outlet_temp_c", "temp:dry.outlet_temp_c", "damper:box.damper_fraction", "valve:cc", "status:sf"])  # the fourth has no temperature, and what only EnergyPlus knows needs no point
            serve.link("house", True)
            self.assertEqual([p["point"] for p in sent[-1][1]["header"]["points"] if p.get("optional")], ["outdoor_humidity", "sun_direct", "sun_diffuse", "wind_speed", "wind_direction"])
            self.assertEqual((sent[-1][1]["replaces"], sent[-1][1]["header"]["origin"], "weather_max_age_s" in sent[-1][1]), ("", "recorded", False))  # a sensor that stopped is not good for an hour
            self.assertEqual([p["point"] for p in sent[-1][1]["header"]["points"] if not p.get("optional")], ["outdoor_temp", "room_0", "room_1", "room_2", "cc.outlet_temp_c", "box.outlet_temp_c", "dry.outlet_temp_c", "box.damper_fraction", "valve:cc", "status:sf", "physics:box.outlet_flow_kg_s", "physics:cc.total_cooling_w"])
            serve.keep("house-practice.json", {"since": "now"})
            with self.assertRaises(ValueError):
                serve.link("house", True)

    def test_unlink_ends_only_the_link_that_was_on_the_screen(self):
        runs, asked = ["b"], []

        def ask(building, path, body=None):
            asked.append(path)
            if path == "/api/live/stop":
                if body["session"] != runs[0]:
                    raise urllib.error.HTTPError(path, 409, "conflict", {}, io.BytesIO(b"{}"))
                runs[0] = None
            return {"session": runs[0], "on": bool(runs[0])}
        url = self.start(False)
        with patch.object(serve, "ask", ask), patch.dict(serve.BUILDINGS, {"house": {"id": "house", "name": "House", "practice": True}}):
            for body, code in (({"on": False, "session": "a"}, 409), ({"on": False}, 422), (False, 422)):  # somebody replaced a by b; a page of before names none
                self.assertEqual((self.ask(f"{url}/data/house/link", body)[0], runs), (code, ["b"]))
            serve.keep("house-practice.json", {"since": "now", "session": "b"})
            self.assertEqual(self.ask(f"{url}/data/house/practice", {"on": False, "session": "a"})[0], 409)
            self.assertIsNotNone(serve.stored("house-practice.json"))
            self.assertEqual(self.ask(f"{url}/data/house/practice", {"on": False, "session": "b"})[0], 200)  # its worker ends it
            self.assertIsNone(serve.stored("house-practice.json"))
            self.assertEqual((self.ask(f"{url}/data/house/link", {"on": False, "session": "b"})[0], runs), (200, [None]))
        self.assertNotIn("/api/live", asked)  # what runs is never looked up to be ended

    def practise_against(self, live, refuse=(), answers="synthetic"):
        """The practice link with a twin server on which something runs already. Returns every change that it asked for."""
        series, sent = {"zone_temp_c": [20.0] * 145, "outdoor_temp_c": [0.0] * 145}, []

        def ask(building, path, body=None):
            if body is not None:
                sent.append((path, body))
                if path in refuse:
                    raise urllib.error.HTTPError(path, 409, "conflict", {}, io.BytesIO(b"{}"))
                if path == "/api/live/start":
                    return {"session": f"mine-{sum(p == path for p, _ in sent)}", "origin": answers}
                if path == "/api/live/readings" and len(body["readings"]) < 100:
                    (serve.CACHE / "house-practice.json").unlink()  # the first minute was sent: somebody unlinks
                return {}
            return {"/api/config": {"config": {"building": {}}}, "/api/live": live, "/api/live/latest": {"points": [{"point": "zone_temp", "kind": "observation", "value": 20, "simulated": None, "twin": None}]}}[path]
        with patch.object(serve, "ask", ask), patch.object(serve, "day", return_value=(200, serve.gzip.compress(json.dumps({"series": series}).encode()), True)):
            serve.practise("house")
        return sent

    def test_practice_never_touches_a_link_of_somebody_else(self):
        serve.keep("house-practice.json", {"since": "before", "session": "mine-0"})  # as after a restart of this page
        sent = self.practise_against({"on": True, "session": "a building", "points": []}, refuse=("/api/live/start",))
        self.assertEqual([(p, b["replaces"]) for p, b in sent], [("/api/live/start", "")])  # it asked to start only if nothing runs; no reading, no stop
        self.assertIsNone(serve.stored("house-practice.json"))

    def test_practice_uses_only_its_own_session(self):
        serve.keep("house-practice.json", {"since": "now"})
        sent = self.practise_against({"on": False, "session": None, "points": []})
        starts = [b for p, b in sent if p == "/api/live/start"]
        self.assertEqual([(b["replaces"], b["exclusive"], b["header"]["origin"]) for b in starts], [("", True, "synthetic"), ("mine-1", True, "synthetic")])
        self.assertTrue(all(b["session"] in ("mine-1", "mine-2") for p, b in sent if p == "/api/live/readings"))
        self.assertEqual(sent[-1], ("/api/live/stop", {"by": "practice link", "session": "mine-2"}))

    def test_practice_takes_no_session_that_is_not_its_own(self):
        serve.keep("house-practice.json", {"since": "now"})
        stop = [0]

        def sleep(_):  # the worker would try again in a minute: somebody unlinks first
            stop[0] += 1
            (serve.CACHE / "house-practice.json").unlink(missing_ok=True)
        with patch.object(serve.threading.Event, "wait", lambda *a: sleep(0) or False):
            sent = self.practise_against({"on": False, "session": None, "points": []}, answers="recorded")
        self.assertEqual([p for p, _ in sent], ["/api/live/start"])  # no reading, and no stop

    def test_a_package_of_two_models_is_refused(self):
        who, day = ("a" * 64, "w" * 64), {"series": {"zone_temp_c": [20.0]}, "model_sha256": "a" * 64, "weather_sha256": "w" * 64}
        for days, after, good in ((day, who, True), ({**day, "model_sha256": "b" * 64}, who, False), ({**day, "weather_sha256": "x" * 64}, who, False), (day, ("b" * 64, "w" * 64), False)):
            with patch.object(serve, "inputs_of", side_effect=[who, after]), patch.object(serve, "model", return_value={"name": "Shed", "sha256": "a" * 64}), patch.object(serve, "day", return_value=(200, json.dumps(days).encode(), False)), \
                    patch.object(serve, "calibration", return_value={"pass": True, "basis": "Practice bills"}), patch.object(serve, "point_list", return_value={"bindings": [{"id": "zone_temp"}]}):
                if good:
                    doc = serve.package("shed")
                    self.assertEqual((doc["points"], doc["weather_sha256"], doc["calibration"]["basis"]), (["zone_temp"], "w" * 64, "Practice bills"))
                else:
                    with self.assertRaises(serve.Busy):
                        serve.package("shed")

    def test_the_list_of_a_house_names_no_output(self):
        with patch.object(serve, "winter", return_value={"zone_temp_c": [20.0]}):
            self.assertEqual([r["id"] for r in serve.point_list("house")["bindings"]], ["zone_temp", "outdoor_temp", "supply_air_temp"])

    def test_the_made_thermostat_switches_the_made_relays(self):
        latest = {n: {"kind": k, "value": None, "simulated": None, "twin": n} for n, k in (("zone_temp", "observation"), ("heat_relay", "feedback"), ("cool_relay", "feedback"))}
        hold, noon, seen = {}, serve.datetime(2026, 1, 15, 12, tzinfo=serve.timezone.utc), []
        for room in (22, 20, 21, 22, 25, 24, 23):
            latest["zone_temp"]["value"] = room
            rows = {r["point"]: r["value"] for r in serve.practice_equipment({}, noon, 0, latest, hold)}
            seen.append((rows["heat_relay"], rows["cool_relay"]))
            self.assertEqual(rows["heating_setpoint_c"] > 21, rows["heat_relay"] == 1)
        self.assertEqual(seen, [(0, 0), (1, 0), (1, 0), (0, 0), (0, 1), (0, 1), (0, 0)])

    def test_the_made_thermostat_can_be_turned(self):
        latest = {n: {"kind": k, "value": v, "simulated": None, "twin": n} for n, k, v in (("zone_temp", "observation", 21), ("heat_relay", "feedback", None), ("cool_relay", "feedback", None))}
        noon, heats = serve.datetime(2026, 1, 15, 12, tzinfo=serve.timezone.utc), lambda pair: next(r["value"] for r in serve.practice_equipment({}, noon, 0, latest, {"setpoints": pair}) if r["point"] == "heat_relay")
        self.assertEqual([heats(None), heats([24.0, 27.0]), heats([15.0, 27.0])], [0, 1, 0])
        serve.BUILDINGS["house"] = serve.BUILDINGS.get("house") or {}
        with patch.object(serve, "winter", return_value={"zone_temp_c": [20.0]}):
            self.assertIsNone(serve.control("house"))  # no practice link: nothing to turn
            serve.keep("house-practice.json", {"since": "now"})
            site, office = self.start(True), self.start(False)
            self.assertEqual(self.ask(f"{site}/data/house/hold", [22.0, 25.0])[0], 200)
            self.assertEqual(serve.control("house"), {"heat_c": 22.0, "cool_c": 25.0, "held": True, "writes": "practice"})
            for bad in ([22, 22.5], [5, 25], [22, 40], [22], ["22", 25], [True, 25], {"heat": 1}):
                self.assertEqual(self.ask(f"{site}/data/house/hold", bad)[0], 422, bad)
            self.assertNotEqual(self.ask(f"{office}/data/house/hold", [20.0, 25.0])[0], 200)
            self.assertEqual(serve.control("house")["heat_c"], 22.0)
            self.assertEqual(self.ask(f"{site}/data/house/hold", [21.0, 24.0])[0], 200)
            serve.turn("house", None)
            self.assertFalse(serve.control("house")["held"])

    def test_setpoints_that_never_change(self):
        found = serve.objects("Schedule:Constant,Lo,T,20;Schedule:Constant,Hi,T,24;ThermostatSetpoint:DualSetpoint,D,Lo,Hi;ZoneControl:Thermostat,C,Room,S,ThermostatSetpoint:DualSetpoint,D;")
        self.assertEqual(serve.held(found), {"ROOM": (20.0, 24.0)})


if __name__ == "__main__":
    unittest.main()
