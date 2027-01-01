"""The service with a real EnergyPlus 26.1. Skipped where it is not installed."""
from __future__ import annotations

import base64
import contextlib
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path.insert(0, str(APP))

from fastapi.testclient import TestClient  # noqa: E402
from twin_server import checks, graph, idf, model, study  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402

HOUSE = model.calibrated_idf()
TWO_ZONE = (APP / "examples" / "two_zone" / "two_zone.idf").read_text(encoding="utf-8")
READY = EnergyPlusAdapter().health().ok
KEY = iter(range(10_000))


def convert(text: str, spec: dict) -> object:
    """The epJSON value of a field."""
    if idf.is_numeric(spec) and (n := idf.number(text)) is not None:
        return int(n) if n == int(n) and "." not in text and "e" not in text.lower() else n
    for choice in (c for v in idf.variants(spec) for c in v.get("enum", ())):
        if isinstance(choice, str) and choice.casefold() == text.casefold():
            return choice
    return text


def to_epjson(items: list, sch: idf.Schema) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for item in items:
        kind = sch.name(item.kind)
        if kind is None:
            raise ValueError(f"line {item.line}: unknown object {item.kind}")
        spec, body, name = sch.objects[kind], {}, None
        extension = spec["legacy_idd"].get("extension")
        for i, text in enumerate(item.fields):
            place = sch.field_at(kind, i)
            if place is None:
                raise ValueError(f"line {item.line}: {kind} has more fields than EnergyPlus knows")
            key, fs, group = place
            if group is None and key == "name" and "name" in spec and i == 0:
                name = text
            elif text == "" and group is None:
                continue
            elif group is None:
                body[key] = convert(text, fs)
            else:
                rows = body.setdefault(extension, [])
                while len(rows) <= group:
                    rows.append({})
                if text != "":
                    rows[group][key] = convert(text, fs)
        for rows in [body.get(extension)] if extension else []:
            while rows and not rows[-1]:
                rows.pop()
        group_of = out.setdefault(kind, {})
        group_of[name if name else f"{kind} {len(group_of) + 1}"] = body
    return out


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed here")
class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # a model store of its own: other test files leave pins of their runs in the common one
        cls.addClassCleanup(folder.cleanup)
        cls.enterClassContext(mock.patch.dict(os.environ, TWIN_MODEL_DB=str(Path(folder.name) / "models.db")))
        cls.adapter = EnergyPlusAdapter()
        cls.c = TestClient(create_app(cls.adapter, max_runs=8))
        cls.c.__enter__()
        cls.addClassCleanup(cls.c.__exit__, None, None, None)

    def tearDown(self):
        self.c.post("/api/runs/reset")
        self.c.post("/api/model/revert", json={"version_id": "baseline"})

    def start(self, **body):
        body = {"clock_mode": "external", "config": {"start_at": "07-21T12:00"}, **body}
        r = self.c.post("/api/runs", json=body)
        self.assertEqual(r.status_code, 202, r.text)
        return r.json()

    def go(self, run: str, steps: int = 1, inputs: dict | None = None) -> dict:
        r = self.c.post(f"/api/runs/{run}/advance", json={"steps": steps, "inputs": inputs or {}, "wait": True})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["result"]["points"]

    def ended(self, run: str) -> dict:
        end = time.monotonic() + 60
        while time.monotonic() < end:
            doc = self.c.get(f"/api/runs/{run}").json()
            if doc["status"] in ("stopped", "failed"):
                return doc
            time.sleep(0.02)
        self.fail("the run did not end")


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed here")
class GraphTests(unittest.TestCase):
    def graph(self, text):
        return graph.build(idf.Model(text, idf.schema(EnergyPlusAdapter().root)))

    def test_the_two_zone_building(self):
        doc = self.graph(TWO_ZONE)
        self.assertEqual([z["name"] for z in doc["zones"]], ["Zone A", "Zone B"])
        names = {p["name"]: p for p in doc["points"]}
        for zone in ("zone_a", "zone_b"):
            for point in (f"{zone}.temp_c", f"{zone}.cooling_setpoint_c", f"{zone}_vav_reheat.min_flow_fraction", f"{zone}_reheat_coil.power_w"):
                self.assertIn(point, names)
        for p in names.values():
            if p["writable"]:
                self.assertEqual(len(p["actuator"]), 3)
                self.assertLess(p["low"], p["high"])
        ids = [e["id"] for e in doc["equipment"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_ids_do_not_depend_on_capitals(self):
        ids = lambda text: {z["id"] for z in self.graph(text)["zones"]}
        self.assertEqual(ids(TWO_ZONE), ids(TWO_ZONE.replace("Zone A", "ZONE A")))

    def test_a_zone_is_added_with_data_only(self):
        """One more line in the load table gives a building with three zones. No code of the service knows it."""
        change = mock.patch.object(sys, "path", [str(APP / "examples" / "two_zone"), *sys.path])
        change.start()
        self.addCleanup(change.stop)
        import make_model

        adapter = EnergyPlusAdapter()
        self.assertEqual(TWO_ZONE, make_model.build(adapter.root))
        with mock.patch.dict(make_model.LOADS_W, {"Zone C": 1200.0}):
            text = make_model.build(adapter.root)
        self.assertLessEqual({"zone_c.temp_c", "zone_c_vav_reheat.min_flow_fraction"}, {p["name"] for p in self.graph(text)["points"]})
        report = checks.verify(text, adapter)
        self.assertEqual(report["readiness"], "simulated", report["findings"])
        self.assertTrue(all("zone_c.temp_c" in case["values"] for case in report["simulation"]))


class PublicationTests(Case):
    def test_a_model_that_passes_every_static_check_but_does_not_run_is_refused(self):
        """Two materials in the wrong place, or any other fault that only the engine sees, must not reach the active model."""
        run = self.start()["run_id"]
        self.go(run, 2)
        before = self.c.get("/api/model/history").json()
        with mock.patch.object(checks, "check", side_effect=lambda *a: {"findings": [], "schema": None, "summary": None}):
            text = HOUSE.replace("Output:Meter", "!Output:Meter")
            m = idf.Model(text)
            text = m.set(next(m.all("BuildingSurface:Detailed")), 2, "No such construction").text
            r = self.c.post("/api/model/apply", json={"idf": text})
        self.assertEqual(r.status_code, 422, r.text)
        report = r.json()["report"]
        self.assertIn("simulation-failed", {f["code"] for f in report["findings"]})
        self.assertEqual(self.c.get("/api/model/history").json(), before)
        self.go(run, 2)  # the running simulation did not notice

    def test_two_zone_is_simulated_before_it_becomes_active(self):
        r = self.c.post("/api/model/apply", json={"idf": TWO_ZONE})
        self.assertEqual(r.status_code, 200, r.text)
        report = self.c.get("/api/model/report").json()
        self.assertEqual((report["readiness"], report["errors"]), ("simulated", 0))
        self.assertEqual([c["name"] for c in report["simulation"]], ["winter", "summer"])
        with mock.patch.object(checks, "_simulate", side_effect=AssertionError("simulated twice")):
            self.assertEqual(self.c.post("/api/model/revert", json={"version_id": "baseline"}).status_code, 200)
            self.assertEqual(self.c.post("/api/model/apply", json={"idf": TWO_ZONE}).status_code, 200)

    def test_import_to_active_with_own_weather_and_verified_bills(self):
        epw = self.adapter.weather()
        m = idf.Model(TWO_ZONE)
        text = m.set(m.one("Timestep"), 0, 4).text  # the year runs in seconds
        epjson = json.dumps(to_epjson(idf.parse(text), idf.schema(self.adapter.root)))
        doc = self.c.post("/api/model/imports", json={"kind": "calibrated", "model": {"name": "b.epJSON", "text": epjson}, "calibration": {"cvrmse_pct": 3},
                                                      "weather": {"name": "site.epw", "base64": base64.b64encode(epw + b"\n").decode()}, "evidence": [{"name": "bills.csv", "text": "x"}]}).json()
        self.assertEqual((doc["format"], doc["readiness"]), ("epJSON", "static_ok"), doc["findings"])
        year = study.run_cases([("y", study.period_text(text))], epw, self.adapter)["y"]["monthly_kwh"]["electricity"]
        good = self.c.post(f"/api/model/imports/{doc['id']}/verify-calibration", json={"monthly_kwh": year}).json()
        self.assertEqual(good["calibration"]["status"], "verified")
        self.assertLess(good["calibration"]["verified"]["cvrmse_pct"], 0.1)
        bad = self.c.post(f"/api/model/imports/{doc['id']}/verify-calibration", json={"monthly_kwh": [2 * v for v in year]}).json()
        self.assertEqual(bad["calibration"]["status"], "not_reproduced")
        candidate = self.c.post(f"/api/model/imports/{doc['id']}/candidate").json()
        r = self.c.post(f"/api/model/candidates/{candidate['id']}/publish")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertFalse(r.json()["matches_calibrated_sha256"])
        run = self.start()
        shas = self.c.get(f"/api/runs/{run['run_id']}/manifest").json()["artifacts"]
        self.assertEqual(shas["weather.epw"], candidate["weather_sha256"])


class ReproductionTests(Case):
    def test_an_old_run_is_repeated_exactly_after_the_model_has_changed(self):
        run = self.start(inputs={"cooling_setpoint_c": 23.0})["run_id"]
        self.go(run, 6)
        self.go(run, 3, {"cooling_setpoint_c": 21.0})
        self.c.post(f"/api/runs/{run}/inputs", json={"inputs": {"unit_enable": 0}}, headers={"Idempotency-Key": f"k{next(KEY)}"})
        self.go(run, 4)
        self.c.post(f"/api/runs/{run}/inputs", json={"inputs": {"unit_enable": None}}, headers={"Idempotency-Key": f"k{next(KEY)}"})
        self.go(run, 3, {"cooling_setpoint_c": None})
        self.assertEqual(self.c.post(f"/api/runs/{run}/reproduce").status_code, 409)  # still active
        self.assertEqual(self.c.post("/api/model/apply", json={"idf": TWO_ZONE}).json()["stopped_runs"], [run])
        key = {"Idempotency-Key": f"k{next(KEY)}"}
        again = self.c.post(f"/api/runs/{run}/reproduce", headers=key).json()
        self.assertEqual(self.c.post(f"/api/runs/{run}/reproduce", headers=key).json()["run_id"], again["run_id"])
        done = self.ended(again["run_id"])
        self.assertEqual((done["status"], done["error_text"], done["step_index"], done["replay_of"]), ("stopped", None, 16, run))
        diff = self.c.get(f"/api/runs/{run}/compare/{again['run_id']}").json()
        self.assertTrue(diff["identical"], diff["largest"])
        self.assertEqual((diff["steps_compared"], diff["different_inputs"]), (17, []))

    def test_a_refused_command_is_not_part_of_the_repetition(self):
        run = self.start()["run_id"]
        self.go(run, 2, {"heating_setpoint_c": 20.0, "cooling_setpoint_c": 24.0})
        refused = self.c.post(f"/api/runs/{run}/advance", json={"inputs": {"heating_setpoint_c": 26.0, "fan_override": 1}, "wait": True})
        self.assertEqual(refused.status_code, 409, refused.text)
        self.go(run, 5, {"heating_setpoint_c": 21.0})
        self.c.post(f"/api/runs/{run}/stop")
        again = self.c.post(f"/api/runs/{run}/reproduce").json()["run_id"]
        self.assertEqual(self.ended(again)["status"], "stopped")
        diff = self.c.get(f"/api/runs/{run}/compare/{again}").json()
        self.assertTrue(diff["identical"], diff["largest"])

    def test_another_engine_build_needs_consent(self):
        run = self.start()["run_id"]
        self.go(run, 2)
        self.c.post(f"/api/runs/{run}/stop")
        other = {**self.adapter.build(), "build": "0000000000"}
        with mock.patch.object(type(self.adapter), "build", return_value=other):
            self.assertEqual(self.c.post(f"/api/runs/{run}/reproduce").status_code, 409)
            self.assertEqual(self.c.post(f"/api/runs/{run}/reproduce", json={"allow_other_engine": True}).status_code, 202)

    def test_a_refused_start_leaves_no_pin(self):
        def pins():
            with contextlib.closing(sqlite3.connect(os.environ["TWIN_MODEL_DB"])) as db:
                return db.execute("SELECT run_id, sha256 FROM pins ORDER BY run_id").fetchall()

        kept = self.start()["run_id"]  # so that there is a pin that has to stay
        self.c.post(f"/api/runs/{kept}/stop")
        runs, before = self.c.app.state.repo.run_links().run_ids(), pins()
        self.assertIn(kept, [run for run, _ in before])
        r = self.c.post("/api/runs", json={"inputs": {"zone_a.cooling_setpoint_c": 22}})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.c.app.state.repo.run_links().run_ids(), runs)
        self.assertEqual(pins(), before)  # the same store, run by run
        self.assertEqual({run for run, _ in before}, set(runs))


class TwoZoneTests(Case):
    """One disturbance at a time, one-minute steps, both zones watched."""

    def setUp(self):
        r = self.c.post("/api/model/apply", json={"idf": TWO_ZONE})
        self.assertEqual(r.status_code, 200, r.text)
        self.run_id = self.start(config={"start_at": "07-21T13:00"})["run_id"]
        self.base = self.go(self.run_id, 30)

    def point(self, name: str) -> dict:
        return next(p for p in self.c.get(f"/api/runs/{self.run_id}/control").json()["points"] if p["name"] == name)

    def test_a_setpoint_moves_its_zone_only(self):
        after = self.go(self.run_id, 60, {"zone_a.heating_setpoint_c": 18.0, "zone_a.cooling_setpoint_c": 20.5})
        self.assertLess(after["zone_a.temp_c"], self.base["zone_a.temp_c"] - 1.0)
        self.assertAlmostEqual(after["zone_b.temp_c"], self.base["zone_b.temp_c"], delta=0.5)
        self.assertGreater(after["zone_a_vav_reheat.inlet_flow_kg_s"], self.base["zone_a_vav_reheat.inlet_flow_kg_s"])
        p = self.point("zone_a.cooling_setpoint_c")
        self.assertEqual((p["requested"], p["applied"], p["owner"]), (20.5, 20.5, "external"))
        self.assertAlmostEqual(p["sensed"], 20.5, places=3)

    def test_released_control_goes_back_to_the_model(self):
        self.assertEqual(self.point("zone_a.cooling_setpoint_c")["owner"], "native")
        self.go(self.run_id, 10, {"zone_a.cooling_setpoint_c": 22.0})
        self.go(self.run_id, 2, {"zone_a.cooling_setpoint_c": None})
        p = self.point("zone_a.cooling_setpoint_c")
        self.assertEqual((p["requested"], p["applied"], p["owner"]), (None, None, "released"))
        self.assertAlmostEqual(p["sensed"], 24.0, places=3)

    def test_unit_off_stops_air_and_coils(self):
        after = self.go(self.run_id, 15, {"ahu.enable": 0})
        self.assertAlmostEqual(after["ahu.supply_flow_kg_s"], 0, places=6)
        self.assertAlmostEqual(after["ahu_cooling_coil.total_cooling_w"], 0, places=3)
        self.assertGreater(after["zone_b.temp_c"], self.base["zone_b.temp_c"])

    def test_coil_and_mass_balance(self):
        p = self.go(self.run_id, 5, {"zone_a.cooling_setpoint_c": 22.0})
        flow = p["ahu_cooling_coil.inlet_flow_kg_s"]
        h = lambda t, w: 1004.84 * t + w * (2_500_940 + 1858.95 * t)  # moist air enthalpy, J/kg dry air
        total = flow * (h(p["ahu_cooling_coil.inlet_temp_c"], p["ahu_cooling_coil.inlet_humidity_ratio"]) - h(p["ahu_cooling_coil.outlet_temp_c"], p["ahu_cooling_coil.outlet_humidity_ratio"]))
        self.assertGreater(total, 500)
        self.assertAlmostEqual(total / p["ahu_cooling_coil.total_cooling_w"], 1, delta=0.03)
        self.assertAlmostEqual(p["ahu_cooling_coil.sensible_cooling_w"] + p["ahu_cooling_coil.latent_cooling_w"], p["ahu_cooling_coil.total_cooling_w"], delta=0.01 * total)
        self.assertLess(p["ahu_cooling_coil.power_w"], p["ahu_cooling_coil.total_cooling_w"])  # electricity is not cooling
        self.assertAlmostEqual(p["zone_a_vav_reheat.inlet_flow_kg_s"] + p["zone_b_vav_reheat.inlet_flow_kg_s"], p["ahu.supply_flow_kg_s"], delta=1e-4)

    def test_opposite_setpoints_and_unknown_points_are_refused(self):
        for inputs, code in (({"zone_a.cooling_setpoint_c": 15.0}, 409), ({"cooling_setpoint_c": 22}, 422), ({"zone_a.cooling_setpoint_c": 200}, 422)):
            r = self.c.post(f"/api/runs/{self.run_id}/advance", json={"inputs": inputs, "wait": True})
            self.assertEqual(r.status_code, code, r.text)
        self.go(self.run_id, 1)


if __name__ == "__main__":
    unittest.main()
