"""Calibration with bills: what is odd in a bill, what may be fitted, and a holdout that the fit can not see.

Most tests replace the engine with a building of four straight lines whose true values are known. One test runs EnergyPlus.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import random
import sys
import tempfile
import threading
import time
import unittest
from functools import lru_cache
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path[:0] = [str(APP), str(APP / "examples" / "calibration")]
from fastapi import Depends, FastAPI, HTTPException  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import billing_plan  # noqa: E402
from twin_server import api_calibration, auth, bills, calibration_plan as cal, experiments, idf, model_workspace, study  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402
from adapter_contract import FirstOrderLagAdapter  # noqa: E402
from twin_server.store import SqliteRepository  # noqa: E402

READY = bool(os.environ.get("ENERGYPLUS_DIR"))
TEXT = billing_plan.with_gas(billing_plan.MODEL.read_text(encoding="utf-8"))
TZ = "America/Chicago"
E_READ = (0, 33, 61, 94, 122, 154, 183, 215, 246, 275, 308, 336, 365)  # days after 1 January; the two meters are read on other days
G_READ = (0, 28, 59, 87, 119, 148, 180, 210, 242, 271, 302, 334, 365)


@lru_cache(maxsize=16)
def epw(year: int, warmer: float = 0.0, offset: int = -6, mixed: bool = False) -> bytes:
    """A made weather file with a cold winter. Only the dry bulb matters for the straight-line building."""
    head = [f"LOCATION,Made,-,-,made,0,41.98,-87.9,{offset},200", "DESIGN CONDITIONS,0", "TYPICAL/EXTREME PERIODS,0", "GROUND TEMPERATURES,0", "HOLIDAYS/DAYLIGHT SAVINGS,No,0,0,0", "COMMENTS 1", "COMMENTS 2", "DATA PERIODS,1,1,Data,Sunday, 1/ 1,12/31"]
    rows, rng, shift = [], random.Random(year), 0.0
    for d in range(365):
        shift = 0.7 * shift + rng.gauss(0, 2)
        day = dt.date(2025, 1, 1) + dt.timedelta(days=d)
        for h in range(24):
            t = 10 - 14 * math.cos(2 * math.pi * (d - 20) / 365) + 4 * math.sin(2 * math.pi * (h - 9) / 24) + shift + warmer
            rows.append(f"{year - (day.month if mixed else 0)},{day.month},{day.day},{h + 1},60,?,{t:.1f},{t - 5:.1f},70,98000,0,0,300,0,0,0,0,0,0,0,180,3.0" + ",0" * 13)
    return ("\n".join([*head, *rows]) + "\n").encode()


@lru_cache(maxsize=8)
def temperatures(data: bytes) -> list[float]:
    return [float(line.split(",")[6]) for line in data.decode().splitlines()[8:]]


FIELDS = {
    "Zone": ["name", "direction_of_relative_north", "x_origin", "y_origin", "z_origin", "type", "multiplier", "ceiling_height", "volume", "floor_area"],
    "BuildingSurface:Detailed": ["name", "surface_type", "construction_name", "zone_name", "space_name", "outside_boundary_condition", "outside_boundary_condition_object", "sun_exposure", "wind_exposure", "view_factor_to_ground", "number_of_vertices"],
    "ZoneInfiltration:DesignFlowRate": ["name", "zone_or_zonelist_or_space_or_spacelist_name", "schedule_name", "design_flow_rate_calculation_method", "design_flow_rate", "flow_rate_per_floor_area", "flow_rate_per_exterior_surface_area", "air_changes_per_hour"],
    "Lights": ["name", "zone_or_zonelist_or_space_or_spacelist_name", "schedule_name", "design_level_calculation_method", "lighting_level", "watts_per_floor_area", "watts_per_person"],
    "ElectricEquipment": ["name", "zone_or_zonelist_or_space_or_spacelist_name", "schedule_name", "design_level_calculation_method", "design_level", "watts_per_floor_area", "watts_per_person"],
    "People": ["name", "zone_or_zonelist_or_space_or_spacelist_name", "number_of_people_schedule_name", "number_of_people_calculation_method", "number_of_people", "people_per_floor_area", "floor_area_per_person"],
    "Coil:Heating:Fuel": ["name", "availability_schedule_name", "fuel_type", "burner_efficiency", "nominal_capacity"],
    "Boiler:HotWater": ["name", "fuel_type", "nominal_capacity", "nominal_thermal_efficiency"],
}


def small_schema() -> str:
    """The part of Energy+.schema.epJSON that this work reads, so that no installation is needed."""
    first = {"ZoneInfiltration:DesignFlowRate": "Flow/Zone", "Lights": "LightingLevel", "ElectricEquipment": "EquipmentLevel", "People": "People"}
    return json.dumps({"properties": {k: {"name": {}, "legacy_idd": {"fields": f}, "patternProperties": {".*": {"properties": {n: {"default": first[k]} if n.endswith("calculation_method") else {} for n in f[1:]}}}} for k, f in FIELDS.items()}})


class Straight:
    """Energy that is a straight line in every value but the efficiency of the burner."""

    def __init__(self, root: Path):
        self.root = root
        (root / "Energy+.schema.epJSON").write_text(small_schema(), encoding="utf-8")
        self.cases, self.gate, self.broken, self.years = 0, None, "", []

    def prepare(self): ...

    def build(self):
        return {"name": "straight", "version": "1", "build": "a", "schema_sha256": "b"}

    def weather(self):
        return epw(2025)

    def answer(self, text: str, data: bytes) -> dict:
        m = idf.Model(text, idf.schema(self.root))
        ach, plug, light, burner = (cal.describe(m, k)["value"] for k in ("infiltration", "plug_load", "lighting", "heating_efficiency"))
        load = (plug + light) * 0.16  # kW
        t = temperatures(data)
        return {"hourly": {"electricity": [load + 0.05 * max(v - 18, 0) + 0.02 * load * max(v - 18, 0) / 10 for v in t], "gas": [max(0.0, (0.05 + 0.25 * ach) * max(18 - v, 0) - 0.02 * load) / burner for v in t]}, "runtime_s": 0.01, "from_cache": False}

    def run_cases(self, cases, data, adapter, workers=None, stop=None, progress=None):
        out = {}
        for i, (name, text) in enumerate(list(cases)):
            if self.gate:
                self.gate()
            if stop is not None and stop.is_set():
                out[name] = {"error": "cancelled"}
                continue
            self.cases += 1
            self.years.append(idf.Model(text).one("RunPeriod").get(3))
            out[name] = {"error": self.broken} if self.broken else self.answer(text, data)
            if progress:
                progress(i + 1, len(cases))
        return out


def record(fuel, start, end, value, unit="kWh", meter=None, **more):
    return {"meter": meter or f"{fuel} main", "fuel": fuel, "start": start, "end": end, "value": value, "unit": unit, **more}


def read(records, tz="UTC", **more):
    return bills.read({"records": records, "tz": tz, **more})


def codes(doc):
    return [f["code"] for f in doc["findings"]]


class BillTests(unittest.TestCase):
    def test_units_follow_published_factors(self):
        for unit, kwh in (("kWh", 1), ("MWh", 1000), ("GJ", 277.7777778), ("MMBtu", 293.0710702), ("therm", 29.3001111)):
            self.assertAlmostEqual(bills.factor(unit, "natural_gas"), kwh, delta=kwh * 1e-8 + 1e-7, msg=unit)
        heat = {"value": 1036, "unit": "Btu/ft3", "basis": "higher"}
        self.assertAlmostEqual(bills.factor("ccf", "natural_gas", heat) / bills.factor("MMBtu", "natural_gas"), 0.1036, places=9)  # 100 cubic feet of 1036 Btu
        self.assertAlmostEqual(bills.factor("m3", "natural_gas", {"value": 38.6, "unit": "MJ/m3", "basis": "higher"}), 10.7222222, places=6)

    def test_a_volume_without_a_heating_value_is_refused(self):
        for unit in ("ccf", "m3"):
            with self.assertRaisesRegex(ValueError, "record 0: .*heating value.*none is assumed"):
                read([record("natural_gas", "2025-01-01", "2025-02-01", 10, unit)])
        with self.assertRaisesRegex(ValueError, "electricity has none"):
            read([record("electricity", "2025-01-01", "2025-02-01", 10, "m3")], heating_value={"value": 38, "unit": "MJ/m3", "basis": "higher"})
        with self.assertRaisesRegex(ValueError, "not natural gas"):
            read([record("natural_gas", "2025-01-01", "2025-02-01", 10, "m3")], heating_value={"value": 38, "unit": "kWh/m3", "basis": "higher"})
        low = read([record("natural_gas", "2025-01-01", "2025-02-01", 10, "m3")], heating_value={"value": 35, "unit": "MJ/m3", "basis": "lower"})
        self.assertIn("lower-heating-value", codes(low))

    def test_every_odd_record_is_named_and_left_out(self):
        doc = read([
            record("electricity", "2025-01-01", "2025-02-01", 100),
            record("electricity", "2025-01-01", "2025-02-01", 100),  # 1 the same bill again
            record("electricity", "2025-02-01", "2025-03-01", 90),
            record("electricity", "2025-02-20", "2025-03-20", 90),  # 3 shares days with 2
            record("electricity", "2025-04-01", "2025-05-01", 0),  # 4 zero, after a gap
            record("electricity", "2025-05-01", "2025-06-01", -5),
            record("electricity", "2025-06-01", "2025-07-01", 80), record("electricity", "2025-06-01", "2025-07-01", 81),  # 6 and 7 contradict
            record("electricity", "2025-07-01", "2025-08-01", 70, estimated=True), record("electricity", "2025-08-01", "2025-09-01", 60),  # 9 begins at an estimate
            record("electricity", "2025-09-01", "2025-10-01", 50),
            record("natural_gas", "2025-06-01", "2025-07-01", 0),
        ])
        by = {f["code"]: f["records"] for f in doc["findings"]}
        self.assertEqual({k: by[k] for k in ("duplicate", "overlap", "negative", "contradiction", "estimated", "after-estimate")},
                         {"duplicate": [1], "overlap": [2, 3], "negative": [5], "contradiction": [6, 7], "estimated": [8], "after-estimate": [9]})
        self.assertIn([4], [f["records"] for f in doc["findings"] if f["code"] == "gap"])
        self.assertEqual([o["id"] for o in doc["observations"] if o["usable"]], ["electricity:2025-01-01:2025-02-01", "electricity:2025-09-01:2025-10-01", "natural_gas:2025-06-01:2025-07-01"])
        self.assertTrue(all(o["reasons"] for o in doc["observations"] if not o["usable"]))
        self.assertEqual([r["kwh"] for r in doc["rows"]], [100, 100, 90, 90, 0, -5, 80, 81, 70, 60, 50, 0])  # nothing was repaired

    def test_estimated_bills_count_together_with_the_next_reading_only_when_asked(self):
        rows = [record("electricity", "2025-01-01", "2025-02-01", 100, estimated=True), record("electricity", "2025-02-01", "2025-03-01", 90, estimated=True), record("electricity", "2025-03-01", "2025-04-01", 80), record("electricity", "2025-04-01", "2025-05-01", 7, estimated=True)]
        self.assertFalse(any(o["usable"] for o in read(rows)["observations"]))
        joined = read(rows, join_estimated=True)["observations"]
        self.assertEqual([(o["id"], o["kwh"], o["records"], o["usable"]) for o in joined], [("electricity:2025-01-01:2025-04-01", 270, [0, 1, 2], True), ("electricity:2025-04-01:2025-05-01", 7, [3], False)])

    def test_several_meters_add_up_only_when_that_was_said(self):
        rows = [record("electricity", "2025-01-01", "2025-02-01", 100, meter="A"), record("electricity", "2025-01-01", "2025-02-01", 30, meter="B"), record("electricity", "2025-02-01", "2025-03-01", 90, meter="A"), record("electricity", "2025-02-02", "2025-03-01", 20, meter="B")]
        with self.assertRaisesRegex(ValueError, "add_meters"):
            read(rows)
        seen = read(rows, add_meters=True)["observations"]
        self.assertEqual([(o["kwh"], o["usable"]) for o in seen], [(130, True), (90, False), (20, False)])
        same = read([dict(r, meter=m) for m in ("A", "copy") for r in (rows[0], rows[2])])
        self.assertIn("duplicate-meter", codes(same))
        self.assertEqual([(o["kwh"], o["usable"]) for o in same["observations"]], [(100, True), (90, True)])

    def test_bad_records_are_refused_with_their_number(self):
        good = record("electricity", "2025-01-01", "2025-02-01", 1)
        for bad in ({"end": "2025-01-01"}, {"start": "2025-02-30"}, {"start": "1 Jan"}, {"fuel": "coal"}):
            with self.assertRaisesRegex(ValueError, "^record 1: "):
                read([good, {**good, **bad, "meter": "other"}])
        with self.assertRaisesRegex(ValueError, "two fuels"):
            read([good, {**good, "fuel": "natural_gas"}])
        with self.assertRaisesRegex(ValueError, "time zone"):
            read([good], tz="Mars/Base")

    def test_the_simulated_energy_is_that_of_the_same_days(self):
        daily = [float(1 + (37 * d) % 101) for d in range(365)]
        hourly = {y: {"hourly": {"electricity": [v / 24 for v in daily for _ in range(24)], "gas": [0.0] * 8760}} for y in (2025, 2026)}
        cut = [0, 33, 34, 61, 122, 300, 365]
        date = lambda n: (dt.date(2025, 1, 1) + dt.timedelta(days=n)).isoformat()
        rows = [{"fuel": "electricity", "start": date(a), "end": date(b)} for a, b in zip(cut, cut[1:])]
        for got, a, b in zip(bills.modelled(hourly, rows, "UTC", 0), cut, cut[1:]):
            self.assertAlmostEqual(got, sum(daily[a:b]), places=6)
        across = bills.modelled(hourly, [{"fuel": "electricity", "start": "2025-12-10", "end": "2026-01-15"}], "UTC", 0)[0]
        self.assertAlmostEqual(across, sum(daily[343:]) + sum(daily[:14]), places=6)

    def test_a_clock_change_moves_the_reading_by_an_hour_and_loses_nothing(self):
        rows = [record("electricity", a, b, 1) for a, b in (("2025-02-01", "2025-03-01"), ("2025-03-01", "2025-04-01"), ("2025-04-01", "2025-11-01"), ("2025-11-01", "2025-12-01"))]
        doc = read(rows, tz=TZ)
        self.assertEqual([r["hours"] - 24 * r["days"] for r in doc["rows"]], [0, -1, 0, 1])
        self.assertEqual(codes(doc).count("clock-change"), 2)
        self.assertEqual(bills.pieces("2025-03-01", "2025-04-01", TZ, -6), {2025: (59 * 24, 90 * 24 - 1)})
        hours = [float(h) for h in range(8760)]
        got = bills.modelled({2025: {"hourly": {"electricity": hours}}}, [{"fuel": "electricity", "start": "2025-03-01", "end": "2025-04-01"}], TZ, -6)
        self.assertEqual(got, [sum(hours[1416:2159])])

    def test_a_leap_day_is_simulated_or_the_bill_is_left_out(self):
        doc = read([record("electricity", "2024-02-01", "2024-03-01", 1), record("electricity", "2024-03-01", "2024-04-01", 1)])
        self.assertEqual((doc["rows"][0]["days"], codes(doc)), (29, ["leap-day"]))
        short, long = ({2024: {"utc_offset_h": 0, "hours": h}} for h in (8760, 8784))
        self.assertIn("no 29 February", bills.coverage("2024-02-01", "2024-03-01", "UTC", short)[1])
        self.assertEqual([bills.coverage("2024-02-01", "2024-03-01", "UTC", long), bills.coverage("2024-03-01", "2024-04-01", "UTC", short)], [([2024], None)] * 2)
        for size in (8760, 8784):
            days = [d for d in range(366) if size == 8784 or d != 59]
            series = {2024: {"hourly": {"electricity": [float(d) for d in days for _ in range(24)]}}}
            self.assertEqual(bills.modelled(series, [{"fuel": "electricity", "start": "2024-03-01", "end": "2024-03-03"}], "UTC", 0), [24.0 * (60 + 61)])
        self.assertEqual(bills.modelled(series, [{"fuel": "electricity", "start": "2024-02-29", "end": "2024-03-01"}], "UTC", 0), [24.0 * 59])

    def test_a_typical_year_can_not_pass_for_an_actual_one(self):
        facts = {"problems": [], "hours": 8760, "typical_year": True, "years": ["2001", "2005"]}
        with self.assertRaisesRegex(ValueError, "typical year and not the weather of the bills"):
            bills.weather_years(facts, "actual", None, [2025], "x.epw")
        self.assertEqual(bills.weather_years(facts, "typical", None, [2025, 2026], "x.epw")[0], [2025, 2026])
        with self.assertRaisesRegex(ValueError, "weather of 2024, not of 2025"):
            bills.weather_years({**facts, "typical_year": False, "years": ["2024"]}, "actual", [2025], [2025], "x.epw")
        self.assertIn("no weather for 2026", bills.coverage("2026-01-01", "2026-02-01", "UTC", {2025: {"utc_offset_h": 0, "hours": 8760}})[1])


class SplitTests(unittest.TestCase):
    ROWS = [{"id": f"e{m}", "fuel": "electricity", "start": f"2025-{m:02d}-01", "end": f"2025-{m + 1:02d}-01", "days": 30, "kwh": 100.0, "reasons": ["odd"] if m == 3 else []} for m in range(1, 10)]

    def uses(self, holdout, faults=(), rows=None):
        return {r["id"]: (r["use"], r["reason"]) for r in cal.split(rows or self.ROWS, holdout, faults, lambda o: None)}

    def test_every_bill_has_one_use_and_a_reason(self):
        got = self.uses({"start": "2025-07-15"}, [{"start": "2025-05-10", "end": "2025-05-12", "reason": "boiler was off"}])
        self.assertEqual({k: v[0] for k, v in got.items()}, {"e1": "fit", "e2": "fit", "e3": "excluded", "e4": "fit", "e5": "excluded", "e6": "fit", "e7": "excluded", "e8": "holdout", "e9": "holdout"})
        self.assertTrue(all(v[1] for v in got.values()))
        self.assertIn("boiler was off", got["e5"][1])
        self.assertIn("crosses", got["e7"][1])
        self.assertEqual(self.uses({"observations": ["e2"]})["e2"][0], "holdout")

    def test_a_fuel_that_is_not_fitted_can_not_be_a_holdout(self):
        gas = {**self.ROWS[8], "id": "g9", "fuel": "natural_gas"}
        got = self.uses({"start": "2025-08-01"}, rows=[*self.ROWS, gas])
        self.assertEqual((got["g9"][0], got["e9"][0]), ("excluded", "holdout"))
        self.assertIn("no bill of this fuel", got["g9"][1])

    def test_a_split_without_a_holdout_or_with_shared_days_is_refused(self):
        for holdout, words in (({"start": "2026-01-01"}, "no usable bill is left for the holdout"), ({}, "name the holdout"), ({"observations": ["e3"]}, "odd"), ({"observations": ["zz"]}, "not there"), ({"start": "2024-01-01"}, "left for fitting")):
            with self.assertRaisesRegex(ValueError, words):
                self.uses(holdout)
        twin = {**self.ROWS[0], "id": "other", "end": "2025-01-20"}
        with self.assertRaisesRegex(ValueError, "share days"):
            self.uses({"observations": ["e1"]}, rows=[*self.ROWS, twin])


class Bench:
    """The routes over a database file, with straight lines as the engine."""

    def __init__(self, path: Path, root: Path):
        self.engine, self.repo, self.path = Straight(root), SqliteRepository(str(path)), path
        self.lab, self.app = experiments.Lab(self.engine), FastAPI()

        @self.app.exception_handler(HTTPException)
        async def plain(_request, exc):
            return JSONResponse(exc.detail, exc.status_code)

        def fail(code, error, detail):
            return HTTPException(code, {"error": error, "detail": detail})
        api_calibration.add_routes(self.app, self.engine, model_workspace.ensure_baseline(), self.repo, self.lab, fail, Depends(lambda: None))
        self.http = TestClient(self.app)

    def close(self):
        self.lab.close()
        self.repo.close()

    def wait(self, path: str, states=("done",)) -> dict:
        end = time.monotonic() + 60
        while time.monotonic() < end:
            doc = self.http.get(path).json()
            if doc["state"] not in ("queued", "running"):
                if doc["state"] not in states:
                    raise AssertionError(f"{doc['state']}: {doc['error']}")
                return doc
            time.sleep(0.01)
        raise AssertionError("it took too long")


TRUTH = {"infiltration": 0.44, "plug_load": 28.0}


class WorkbenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.version = "candidate:" + model_workspace.stage(TEXT, "building")["id"]
        store = model_workspace.ensure_baseline()
        cls.weather = {y: store.add_import({"kind": "fresh", "title": "w", "sha256": None, "weather_file": "w.epw", "model_file": "m", "calibration": {"status": "none"}}, {"w.epw": epw(y, warm)})["id"] for y, warm in ((2025, 0.0), (2026, 1.2))}

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.server = self.open()

    def open(self, name: str = "t.db") -> Bench:
        server = Bench(self.folder / name, self.folder)
        self.addCleanup(server.close)
        patch = mock.patch.object(study, "run_cases", server.engine.run_cases)
        patch.start()
        self.addCleanup(patch.stop)
        return server

    def made(self, truth=None, noise: float = 0.01, held: float = 1.0, change=None, years=(2025, 2026)) -> dict:
        """Bills of a building with these values. held: a factor on every bill of 2026."""
        sch, rng = idf.schema(self.folder), random.Random(3)
        text = cal.apply(TEXT, sch, {**TRUTH, **(truth or {})})
        rows = []
        for y in years:
            result = {y: self.server.engine.answer(text, epw(y, 0.0 if y == 2025 else 1.2))}
            for fuel, days, unit in (("electricity", E_READ, "kWh"), ("natural_gas", G_READ, "therm")):
                for a, b in zip(days, days[1:]):
                    start, end = ((dt.date(y, 1, 1) + dt.timedelta(days=n)).isoformat() for n in (a, b))
                    kwh = bills.modelled(result, [{"fuel": fuel, "start": start, "end": end}], TZ, -6)[0] * (1 + rng.gauss(0, noise)) * (held if y == 2026 else 1)
                    rows.append(record(fuel, start, end, round(kwh / bills.KWH[unit], 3), unit))
        if change:
            change(rows)
        return {"title": "made", "tz": TZ, "origin": "synthetic", "evidence": "made for a test", "records": rows, "weather": [{"import_id": self.weather[y], "kind": "actual"} for y in years]}

    def plan(self, body=None, server=None, expect=202, **more) -> dict:
        http = (server or self.server).http
        kept = http.post("/api/calibration/bills", json=body or self.made())
        self.assertEqual(kept.status_code, 201, kept.text)
        got = http.post("/api/calibration/plans", json={"bills_id": kept.json()["bills_id"], "version": self.version, "holdout": {"start": "2026-01-01"}, "schedules_known": True, **more})
        self.assertEqual(got.status_code, expect, got.text)
        return (server or self.server).wait(f"/api/calibration/plans/{got.json()['plan_id']}") if expect == 202 else got.json()

    def fitted(self, plan, server=None) -> dict:
        server = server or self.server
        got = server.http.post(f"/api/calibration/plans/{plan['plan_id']}/fit")
        self.assertEqual(got.status_code, 202, got.text)
        return server.wait(f"/api/calibration/fits/{got.json()['fit_id']}")

    def test_a_plan_never_uses_a_finer_step_than_the_model(self):
        self.assertEqual([cal.steps_used(asked, own) for asked, own in ((None, 60), (4, 60), (4, 4), (4, 1), (60, 6))], [60, 4, 4, 1, 6])
        plan = self.plan(steps_per_hour=4)
        self.assertEqual((plan["steps_per_hour"], plan["model_steps_per_hour"]), (4, 60))

    def test_a_plan_fits_two_numbers_and_says_why_not_the_others(self):
        plan = self.plan()
        self.assertEqual(plan["observations"], {"fit": 24, "holdout": 24, "excluded": 0})
        rows = {p["id"]: p for p in plan["answer"]["parameters"]}
        self.assertEqual(sorted(plan["answer"]["fit"]), ["infiltration", "plug_load"])
        self.assertEqual({k: p["status"] for k, p in rows.items()}, {"infiltration": "eligible", "plug_load": "eligible", "lighting": "locked", "occupancy": "locked", "heating_efficiency": "locked", "schedule_shift": "locked"})
        self.assertIn("can not separate it from plug_load", rows["lighting"]["reason"])
        self.assertIn("the model has no People", rows["occupancy"]["reason"])
        self.assertIn("outside of tier 0", rows["heating_efficiency"]["reason"])
        self.assertEqual(rows["schedule_shift"]["reason"], "the schedules are known")
        self.assertEqual((rows["plug_load"]["value"], rows["infiltration"]["value"]), (25.0, 0.3))
        self.assertGreater(rows["infiltration"]["sensitivity"]["natural_gas"]["percent"], 5)
        self.assertEqual(rows["infiltration"]["sensitivity"]["electricity"]["percent"], 0)
        size = len(plan["answer"]["order"])
        self.assertEqual((len(plan["answer"]["correlation"]), size), (4, 4))
        self.assertLess(plan["answer"]["condition_fit"], 3)
        self.assertGreater(plan["answer"]["condition_all"], 100)
        self.assertFalse(plan["answer"]["prior_sensitivity"]["parameters"]["plug_load"]["follows_the_prior"])
        self.assertEqual(set(self.server.engine.years), {"2025"})  # the plan does not simulate the year of the holdout
        self.assertIn("no statement of compliance", plan["statement"])

    def test_the_fit_finds_the_truth_and_helps_on_days_it_never_saw(self):
        fit = self.fitted(self.plan())["answer"]
        for p in fit["parameters"]:
            self.assertAlmostEqual(p["after"] / TRUTH[p["id"]], 1, delta=0.03, msg=p)
            self.assertTrue(p["interval_95"][0] < TRUTH[p["id"]] < p["interval_95"][1])
            self.assertIsNone(p["at_bound"])
            self.assertTrue(any(not q["bills_allow_it"] for q in fit["profile"][p["id"]]))
        self.assertTrue(fit["starts_agree"])
        self.assertEqual((len(fit["starts"]), fit["improves_holdout"]), (3, {"electricity": True, "natural_gas": True}))
        s = fit["scores"]["natural_gas"]
        self.assertEqual([(s[u][k]["n"], s[u][k]["p"]) for u in ("fit", "holdout") for k in ("before", "after")], [(12, 0), (12, 2), (12, 0), (12, 0)])
        self.assertLess(s["holdout"]["after"]["cvrmse_pct"], s["holdout"]["before"]["cvrmse_pct"] / 5)
        self.assertLessEqual(fit["simulations"] + fit["from_store"], 60)

    def test_another_holdout_leaves_the_fitted_values_bit_identical(self):
        found = []
        for i, held in enumerate((1.0, 1.7)):
            server = self.open(f"h{i}.db")
            fit = self.fitted(self.plan(self.made(held=held), server), server)["answer"]
            found.append(fit)
        a, b = found
        for key in ("values", "parameters", "starts", "profile", "misfit", "misfit_scale"):
            self.assertEqual(json.dumps(a[key]), json.dumps(b[key]), key)
        self.assertEqual(a["scores"]["electricity"]["fit"], b["scores"]["electricity"]["fit"])
        self.assertNotEqual(a["scores"]["electricity"]["holdout"], b["scores"]["electricity"]["holdout"])
        self.assertTrue(a["improves_holdout"]["electricity"])
        self.assertTrue(any("not better on the holdout" in w for w in b["warnings"]) or b["improves_holdout"]["electricity"])

    def test_the_fit_is_not_given_the_holdout(self):
        plan, given, real = self.plan(), [], cal.fit
        with mock.patch.object(cal, "fit", lambda rows, used, bench, share: given.append((used, sorted(bench.years))) or real(rows, used, bench, share)):
            self.fitted(plan)
        self.assertEqual({o["use"] for o in given[0][0]}, {"fit"})
        self.assertEqual(given[0][1], [2025])

    def test_a_fit_that_does_not_help_says_so(self):
        fit = self.fitted(self.plan(self.made(held=0.7)))["answer"]
        self.assertFalse(fit["improves_holdout"]["electricity"])
        self.assertTrue(any("electricity: the fitted model is not better on the holdout" in w for w in fit["warnings"]))

    def test_a_wrong_burner_moves_the_leakage_and_the_answer_warns_of_it(self):
        plan = self.plan(self.made({"heating_efficiency": 0.76}))
        fit = self.fitted(plan)["answer"]
        p = next(p for p in fit["parameters"] if p["id"] == "infiltration")
        self.assertGreater(p["after"], TRUTH["infiltration"] * 1.05)
        self.assertGreater(p["from_locked"], p["standard_error"])
        self.assertTrue(p["interval_95_with_locked"][0] < TRUTH["infiltration"] < p["interval_95_with_locked"][1])
        self.assertTrue(any("infiltration would move by" in w and "heating_efficiency" in w for w in fit["warnings"]))
        self.assertTrue(fit["improves_holdout"]["natural_gas"])  # good scores do not show it

    def test_a_bound_that_decides_is_named(self):
        fit = self.fitted(self.plan(parameters=[{"id": "infiltration", "low": 0.2, "high": 0.36}]))["answer"]
        p = next(p for p in fit["parameters"] if p["id"] == "infiltration")
        self.assertEqual((p["after"], p["at_bound"]), (0.36, "high"))
        self.assertTrue(any("ended at its high bound" in w for w in fit["warnings"]))

    def test_a_wrong_expectation_does_not_move_the_answer_and_its_pull_is_shown(self):
        plain = self.fitted(self.plan())["answer"]
        wrong = self.fitted(self.plan(parameters=[{"id": "infiltration", "prior": 0.2, "prior_sd": 0.06}, {"id": "plug_load", "prior": 20, "prior_sd": 2.5}]))["answer"]
        self.assertEqual(wrong["values"], plain["values"])
        for key, seen in wrong["expectation"].items():
            self.assertTrue(seen["expected"] < seen["with_expectation"] < seen["bills_alone"] == plain["values"][key], seen)
        self.assertGreater(abs(wrong["expectation"]["infiltration"]["with_expectation"] - plain["values"]["infiltration"]), abs(plain["expectation"]["infiltration"]["with_expectation"] - plain["values"]["infiltration"]))

    def test_locks(self):
        rows = lambda plan: {p["id"]: (p["status"], p["reason"]) for p in plan["answer"]["parameters"]}
        plan = self.plan(parameters=[{"id": "plug_load", "known": True, "evidence": "audit of 2024"}], schedules_known=False)
        self.assertEqual(set(plan["answer"]["influence_of_locked"]), {"heating_efficiency"})  # what was measured adds no doubt
        known = rows(plan)
        self.assertEqual(known["plug_load"], ("locked", "known by the user: audit of 2024"))
        self.assertEqual(known["lighting"][0], "eligible")
        self.assertIn("can not see when", known["schedule_shift"][1])
        few = self.plan(holdout={"start": "2025-03-04"})
        self.assertEqual((few["answer"]["fit"], few["observations"]["fit"]), ([], 4))
        self.assertIn("too few observations", rows(few)["infiltration"][1])
        self.assertEqual(self.server.http.post(f"/api/calibration/plans/{few['plan_id']}/fit").status_code, 422)
        one = self.plan(holdout={"start": "2025-06-04"})
        self.assertEqual((one["observations"]["fit"], len(one["answer"]["fit"])), (10, 2))
        measured = {**self.made(), "origin": "measured", "weather": {"import_id": self.weather[2025], "kind": "typical"}}
        self.assertIn("the weather is typical", rows(self.plan(measured))["infiltration"][1])

    def test_a_solver_is_no_parameter_and_bounds_hold_the_model(self):
        for bad, words in (({"id": "timestep"}, "never fitted"), ({"id": "infiltration", "low": 0.4, "high": 0.9}, "inside the bounds"), ({"id": "plug_load", "prior": 900}, "inside the bounds")):
            self.assertIn(words, self.plan(expect=422, parameters=[bad])["detail"])

    def test_bills_and_plans_never_change(self):
        plan = self.plan()
        again = self.server.http.post("/api/calibration/bills", json=self.made()).json()
        self.assertEqual((again["bills_id"], again["already_stored"], again["sha256"]), (plan["bills_id"], True, plan["bills_sha256"]))
        other = self.server.http.post("/api/calibration/bills", json={**self.made(), "evidence": "somebody else"}).json()
        self.assertNotEqual(other["sha256"], again["sha256"])
        for sql in ("UPDATE calibration_bills SET doc = '{}'", "UPDATE calibration_jobs SET doc = '{}'", "UPDATE calibration_jobs SET answer = '{}'"):
            with self.assertRaisesRegex(Exception, "do not change"):
                self.server.repo._all(sql)
        for method in ("PUT", "PATCH", "POST"):
            self.assertEqual(self.server.http.request(method, f"/api/calibration/plans/{plan['plan_id']}", json={"holdout": {"start": "2025-06-01"}}).status_code, 405)

    def test_a_later_plan_says_that_the_holdout_was_seen(self):
        first = self.plan()
        self.assertEqual(self.plan()["holdout_seen_before"], [])  # nobody has looked yet
        self.fitted(first)
        renamed = {**self.made(), "title": "the same bills under another name"}
        second = self.plan(renamed)
        self.assertEqual([(s["plan_id"], s["how"], len(s["observations"])) for s in second["holdout_seen_before"]], [(first["plan_id"], "scored as holdout", 24)])
        other = self.plan(holdout={"observations": [r["id"] for r in first["split"] if r["start"] < "2025-05-01"]})
        self.assertEqual(other["holdout_seen_before"][0]["how"], "used for fitting")
        late = self.fitted(second)["answer"]
        self.assertEqual(late["holdout_seen_before"][0]["plan_id"], first["plan_id"])

    def test_a_holdout_is_known_again_in_other_numbers_and_periods(self):
        first = self.plan()
        self.fitted(first)
        def nudged(rows):
            for r in rows:
                r["value"] = round(r["value"] + 0.01, 3)
        def doubled(rows):
            late = [r for r in rows if r["start"] >= "2026" and r["fuel"] == "electricity"]
            for a, b in zip(late[::2], late[1::2]):
                a.update(end=b["end"], value=a["value"] + b["value"])
                rows.remove(b)
        def in_mwh(rows):
            for r in rows:
                if r["unit"] == "therm":
                    r.update(value=round(r["value"] * bills.KWH["therm"] / 1000, 3), unit="MWh")
        for change in (nudged, doubled, in_mwh):
            with self.subTest(change.__name__):
                plan = self.plan(self.made(change=change))
                seen, = plan["holdout_seen_before"]
                self.assertEqual((len(seen["observations"]), seen["same_values"]), (plan["observations"]["holdout"], False))

    def test_a_bill_without_a_sense_is_refused_and_not_kept(self):
        for change, words in (({"value": 1e308, "unit": "MWh"}, "more than any building"), ({"start": "0001-01-01", "end": "0001-02-01"}, "between the years"), ({"end": "9999-12-31"}, "between the years")):
            body = self.made()
            body["records"][0].update(change)
            got = self.server.http.post("/api/calibration/bills", json=body)
            self.assertEqual(got.status_code, 422, got.text)
            self.assertIn(words, got.text)
        self.assertEqual(self.server.http.get("/api/calibration/bills").json()["bills"], [])

    def test_bills_of_another_time_zone_than_the_weather_are_noticed(self):
        codes = lambda tz: [f["code"] for f in self.server.http.post("/api/calibration/bills", json={**self.made(), "tz": tz}).json()["findings"]]
        self.assertIn("other-time-zone", codes("Asia/Tokyo"))
        self.assertIn("other-time-zone", codes("Pacific/Auckland"))
        self.assertNotIn("other-time-zone", codes(TZ))

    def test_the_next_step_does_not_name_a_candidate_that_is_gone(self):
        fit = self.fitted(self.plan())
        made = self.server.http.post(f"/api/calibration/fits/{fit['fit_id']}/candidate").json()["id"]
        step = lambda: self.server.http.get("/api/calibration/start", params={"version": self.version}).json()["next"]
        self.assertIn(made, step()["call"])
        is_open = lambda: self.server.http.get(f"/api/calibration/fits/{fit['fit_id']}").json()["candidate_open"]
        self.assertTrue(is_open())
        model_workspace.ensure_baseline().discard_candidate(made)
        self.assertNotIn(made, step()["call"])
        self.assertIs(is_open(), False)
        self.assertIn("published or discarded", step()["why"])

    def test_an_estimated_bill_and_a_fault_stay_out_of_the_fit(self):
        def spoil(rows):
            rows[4]["value"] *= 1.6
            rows[5]["value"] *= 0.4
            rows[4]["estimated"] = True
        plan = self.plan(self.made(change=spoil), exclude=[{"start": "2025-01-10", "end": "2025-01-20", "reason": "gas valve stuck", "fuel": "natural_gas"}])
        out = {r["id"]: r["reason"] for r in plan["split"] if r["use"] == "excluded"}
        self.assertEqual(len(out), 3)
        self.assertIn("gas valve stuck", out["natural_gas:2025-01-01:2025-01-29"])
        fit = self.fitted(plan)["answer"]
        self.assertAlmostEqual(fit["values"]["plug_load"] / TRUTH["plug_load"], 1, delta=0.03)

    def test_a_cancelled_fit_goes_on_with_what_it_has(self):
        reference = self.fitted(self.plan(), None)["answer"]
        server = self.open("cancel.db")
        plan = self.plan(server=server)
        reached, go = threading.Event(), threading.Event()
        begun = server.engine.cases

        def gate():
            if server.engine.cases >= begun + 12:
                reached.set()
                go.wait(20)
        server.engine.gate = gate
        fit = server.http.post(f"/api/calibration/plans/{plan['plan_id']}/fit").json()
        path = f"/api/calibration/fits/{fit['fit_id']}"
        self.assertTrue(reached.wait(20))
        self.assertTrue(server.http.delete(path).json()["progress"]["stopping"])
        self.assertEqual(server.http.post(f"{path}/resume").status_code, 409)  # it still stops
        go.set()
        self.assertEqual(server.wait(path, ("cancelled",))["answer"], None)
        server.engine.gate, before = None, server.engine.cases
        self.assertEqual(server.http.post(f"{path}/resume").status_code, 202)
        done = server.wait(path)["answer"]
        self.assertEqual(json.dumps(done["parameters"]), json.dumps(reference["parameters"]))
        self.assertGreater(done["from_store"], 0)
        self.assertLess(server.engine.cases - before, reference["simulations"])
        self.assertEqual(server.http.post(f"{path}/resume").status_code, 409)

    def test_a_restart_interrupts_and_resume_gives_the_same_answer(self):
        plan = self.plan()
        fit = self.fitted(plan)
        path = self.folder / "t.db"
        self.server.close()
        import sqlite3
        db = sqlite3.connect(path)
        db.execute("DROP TRIGGER calibration_answers_stay")
        db.execute("UPDATE calibration_jobs SET state = 'running', attempt = 'gone', answer = NULL WHERE kind = 'fit'")  # as after a crash in the middle
        db.commit()
        db.close()
        server = self.open()
        where = f"/api/calibration/fits/{fit['fit_id']}"
        stopped = server.http.get(where).json()
        self.assertEqual((stopped["state"], stopped["answer"]), ("interrupted", None))
        self.assertEqual(server.http.get(f"/api/calibration/plans/{plan['plan_id']}").json()["answer"], plan["answer"])
        self.assertEqual(server.http.get("/api/calibration/start", params={"version": self.version}).json()["next"]["call"], f"POST {where}/resume")
        server.http.post(f"{where}/resume")
        again = server.wait(where)["answer"]
        self.assertEqual((again["values"], again["scores"], again["simulations"]), (fit["answer"]["values"], fit["answer"]["scores"], 0))

    def test_a_failed_simulation_fails_the_job_and_nothing_is_guessed(self):
        self.server.engine.broken = "EnergyPlus failed: severe"
        kept = self.server.http.post("/api/calibration/bills", json=self.made()).json()
        got = self.server.http.post("/api/calibration/plans", json={"bills_id": kept["bills_id"], "version": self.version, "holdout": {"start": "2026-01-01"}, "schedules_known": True}).json()
        doc = self.server.wait(f"/api/calibration/plans/{got['plan_id']}", ("failed",))
        self.assertIn("severe", doc["error"])
        self.assertEqual(self.server.http.post(f"/api/calibration/plans/{got['plan_id']}/fit").status_code, 409)
        self.server.engine.broken = ""
        self.server.http.post(f"/api/calibration/plans/{got['plan_id']}/resume")
        self.assertEqual(self.server.wait(f"/api/calibration/plans/{got['plan_id']}")["state"], "done")

    def test_asking_twice_for_a_fit_gives_one(self):
        plan = self.plan()
        ids = []
        threads = [threading.Thread(target=lambda: ids.append(self.server.http.post(f"/api/calibration/plans/{plan['plan_id']}/fit").json()["fit_id"])) for _ in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual((len(ids), len(set(ids))), (6, 1))
        self.server.wait(f"/api/calibration/fits/{ids[0]}")

    def test_a_result_becomes_a_candidate_and_is_not_published(self):
        store = model_workspace.ensure_baseline()
        before = store.active()[0]
        plan = self.plan()
        fit = self.fitted(plan)
        where = f"/api/calibration/fits/{fit['fit_id']}/candidate"
        got = self.server.http.post(where, json={"note": "for review"})
        self.assertEqual(got.status_code, 201, got.text)
        doc = got.json()
        self.assertEqual(store.active()[0], before)
        for word in (plan["plan_id"], plan["bills_sha256"], "holdout CV(RMSE)", "synthetic", "for review"):
            self.assertIn(word, doc["note"])
        text = store.candidate_text(doc["id"])
        self.assertEqual({k: round(cal.describe(idf.Model(text, idf.schema(self.folder)), k)["value"], 3) for k in TRUTH}, {k: round(v, 3) for k, v in fit["answer"]["values"].items()})
        same = [(a.kind, a.get(0)) for a, b in zip(idf.parse(TEXT), idf.parse(text)) if a.fields != b.fields]
        self.assertEqual({k for k, _ in same}, {"ZoneInfiltration:DesignFlowRate", "ElectricEquipment"})
        self.assertEqual(self.server.http.post(where).json()["id"], doc["id"])
        self.assertEqual(self.server.http.get("/api/calibration/start", params={"version": self.version}).json()["next"]["call"], f"POST /api/model/candidates/{doc['id']}/check")

    def test_the_start_follows_stored_facts(self):
        store = model_workspace.ensure_baseline()
        ask = lambda v: self.server.http.get("/api/calibration/start", params={"version": v}).json()
        self.assertEqual((ask("active")["path"], ask("active")["next"]["call"]), ("fresh model", "POST /api/calibration/bills"))
        text = TEXT + "\n! another\n"
        version = "candidate:" + model_workspace.stage(text, "claimed")["id"]
        doc = store.add_import({"kind": "calibrated", "title": "claimed", "sha256": model_workspace.digest(text), "weather_file": None, "model_file": "m.idf", "calibration": {"status": "declared", "declared": {"nmbe_pct": 1}, "verified": None}}, {"m.idf": text.encode(), "bills.csv": b"x"})
        got = ask(version)
        self.assertEqual((got["path"], got["next"]["call"]), ("calibrated import", f"POST /api/model/imports/{doc['id']}/verify-calibration"))
        self.assertEqual(got["facts"]["imports"][0]["evidence"], ["bills.csv"])
        store.update_import(doc["id"], calibration={"status": "not_reproduced", "declared": {}, "verified": None})
        got = ask(version)
        self.assertEqual(got["next"]["call"], "POST /api/calibration/bills")
        self.assertIn("not reproduced", got["next"]["why"])
        self.assertEqual(self.server.http.get("/api/calibration/start", params={"version": "0" * 12}).status_code, 404)

    def test_missing_things_are_404_and_wrong_bills_422(self):
        nobody, http = "0b9e6d1c-5f0a-4c57-8f8e-6a1d2c3b4a59", self.server.http
        for path in ("bills", "plans", "fits"):
            self.assertEqual(http.get(f"/api/calibration/{path}/{nobody}").status_code, 404)
            self.assertEqual(http.get(f"/api/calibration/{path}").json(), {path: []})
        self.assertEqual(http.post(f"/api/calibration/plans/{nobody}/fit").status_code, 404)
        body = self.made()
        self.assertEqual(http.post("/api/calibration/bills", json={**body, "weather": {"import_id": nobody, "kind": "actual"}}).status_code, 404)
        self.assertEqual(http.post("/api/calibration/bills", json={**body, "weather": [body["weather"][0]] * 2}).status_code, 422)
        self.assertEqual(http.post("/api/calibration/bills", json={**body, "weather": {"kind": "actual"}}).status_code, 422)


class MethodTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        Straight(Path(cls.folder.name))
        cls.sch = idf.schema(Path(cls.folder.name))

    def test_values_are_read_in_the_unit_that_the_model_allows(self):
        area = "Lights, Hall, Zone A, Internal Gains, Watts/Area, , 6;\nLights, Office, Zone A, Internal Gains, LightingLevel, 160;\n"
        base = TEXT.split("\nLights,")[0]
        m = idf.Model(base + area, self.sch)
        self.assertEqual(cal.describe(m, "lighting")["value"], 8.0)  # 480 W and 160 W on 80 m2
        new = idf.Model(cal.apply(base + area, self.sch, {"lighting": 12.0}), self.sch)
        self.assertEqual([i.get(4) or i.get(5) for i in new.all("Lights")], ["9", "240"])
        crowd = idf.Model("People, P, Zone A, On, Area/Person, , , 10;\n", self.sch)
        self.assertEqual(next(idf.Model(cal.apply(crowd.text, self.sch, {"occupancy": 2.0}), self.sch).all("People")).get(6), "5")  # twice the people
        flow = idf.Model("ZoneInfiltration:DesignFlowRate, I, Zone A, On, , 0.05;\n", self.sch)
        self.assertEqual((cal.describe(flow, "infiltration")["value"], cal.describe(flow, "infiltration")["unit"]), (1.0, "times the values in the model"))
        with self.assertRaisesRegex(ValueError, "no plain number"):
            cal.describe(idf.Model("Lights, L, Zone A, On, Watts/Area, , autosize;\n", self.sch), "lighting")

    def test_the_search_stays_in_its_bounds_and_agrees_with_a_known_minimum(self):
        def run(truth):
            walk = cal._descend([0.9, 0.1], 2)
            places, seen = next(walk), []
            f = lambda z: [3 * (z[0] - truth[0]) + 0.5 * (z[1] - truth[1]), (z[1] - truth[1]) * (2 + z[1]), 0.3 * (z[0] - truth[0]) ** 2, 1.0]
            while True:
                seen += places
                try:
                    places = walk.send([f(z) for z in places])
                except StopIteration as end:
                    return end.value["z"], seen
        z, seen = run((0.3, 0.6))
        self.assertAlmostEqual(z[0], 0.3, delta=0.003)
        self.assertAlmostEqual(z[1], 0.6, delta=0.003)
        self.assertLess(len(seen), 12)
        z, seen = run((0.3, 1.4))
        self.assertEqual(z[1], 1.0)
        self.assertTrue(all(0 <= v <= 1 for p in seen for v in p))

    def test_a_doubt_that_stays_locked_is_carried_to_the_answer(self):
        got = cal.influence({"a": [1.0, 0.0], "b": [0.5, 0.0]}, ["a"], {"a": 2.0, "b": 1.0})
        self.assertEqual(got, {"b": {"a": -1.0}})
        self.assertEqual(cal.prior_sensitivity([[3.0, 0.0]], ["a"])["parameters"]["a"], {"answer_moves_by": 0.1, "follows_the_prior": False})


class RoleTests(unittest.TestCase):
    def test_only_those_who_may_propose_can_write(self):
        with tempfile.TemporaryDirectory() as folder:
            tokens, rows = {}, []
            for role in auth.ROLES:
                tokens[role], entry = auth.new_token(role, role)
                rows.append(entry)
            file = Path(folder) / "tokens.json"
            file.write_text(json.dumps({"tokens": rows}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"TWIN_TOKENS_FILE": str(file)}), TestClient(create_app(FirstOrderLagAdapter())) as c:
                calls = [p for p in c.get("/api/agent").json()["permissions"] if "/api/calibration/" in p["call"] and any(w in p["call"] for w in ("bills", "plans", "fits", "start"))]
                self.assertEqual(len(calls), 15)
                for p in calls:
                    method, path = p["call"].split(" ")
                    self.assertEqual(p["permission"], "read" if method == "GET" else "propose")
                    for name in ("bills_id", "plan_id", "fit_id"):
                        path = path.replace("{" + name + "}", "0b9e6d1c-5f0a-4c57-8f8e-6a1d2c3b4a59")
                    for role in (None, *auth.ROLES):
                        code = c.request(method, path, headers={"Authorization": f"Bearer {tokens[role]}"} if role else {}).status_code
                        self.assertEqual(code in (401, 403), method != "GET" and role in (None, "viewer", "operator"), (p["call"], role, code))


@unittest.skipUnless(READY, "ENERGYPLUS_DIR is not set")
class EnergyPlusTests(unittest.TestCase):
    def test_a_real_year_is_summed_over_the_days_of_the_bills_and_the_wrong_load_is_found(self):
        adapter = EnergyPlusAdapter()
        sch = idf.schema(adapter.root)
        lines = adapter.weather().decode("latin-1").splitlines()
        data = ("\n".join(lines[:8] + [",".join(["2025", *line.split(",")[1:]]) for line in lines[8:]]) + "\n").encode("latin-1")
        years = {2025: {"weather": data, "utc_offset_h": -6}}
        date = lambda n: (dt.date(2025, 1, 1) + dt.timedelta(days=n)).isoformat()
        rows = [{"id": f"{f}{a}", "fuel": f, "start": date(a), "end": date(b), "days": b - a} for f, days in (("electricity", E_READ), ("natural_gas", G_READ)) for a, b in zip(days, days[1:])]
        bench = cal.Bench(TEXT, sch, adapter, years, TZ, 4, 2)
        real = bench([{"plug_load": 28.0}], rows)[0]
        whole = study.run_cases([("a", bills.year_text(cal.apply(TEXT, sch, {"plug_load": 28.0}), 2025, 4))], data, adapter, 1)["a"]
        self.assertTrue(whole["from_cache"])
        self.assertAlmostEqual(math.fsum(real[:12]), math.fsum(whole["monthly_kwh"]["electricity"]), delta=0.01)  # no hour is lost or counted twice
        self.assertAlmostEqual(math.fsum(real[12:]), math.fsum(whole["monthly_kwh"]["gas"]), delta=0.01)
        rows = [{**r, "kwh": v} for r, v in zip(rows, real)]
        plug = next(p for p in cal.candidates(idf.Model(TEXT, sch), [], True, {}) if p["id"] == "plug_load")
        with mock.patch.object(cal, "STARTS", 1):  # each start needs four more years
            found = cal.fit([plug], rows, bench, 0.05)
        self.assertAlmostEqual(found["values"]["plug_load"], 28.0, delta=0.05)
        self.assertLessEqual(bench.simulations, 12)


if __name__ == "__main__":
    unittest.main()
