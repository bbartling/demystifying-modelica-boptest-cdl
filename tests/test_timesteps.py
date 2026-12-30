"""Time steps: same equipment against equipment sized again, and what may be said about the difference."""
from __future__ import annotations

import os
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_twin  # noqa: E402,F401
from repo_paths import APP  # noqa: E402

sys.path[:0] = [str(APP), str(APP / "examples" / "buildings")]
import make  # noqa: E402
from twin_server import idf, study, timesteps  # noqa: E402

ROOT = Path(os.environ.get("ENERGYPLUS_DIR") or r"C:\EnergyPlusV26-1-0")
HAS_EP = (ROOT / ("energyplus.exe" if os.name == "nt" else "energyplus")).is_file() and (ROOT / "Energy+.schema.epJSON").is_file()
EPW = b"LOCATION,X,Y,USA,TMY3,1,41,-87,-6,201\nDESIGN CONDITIONS,0\nTYPICAL/EXTREME PERIODS,3,Summer - Week Nearest Max,Extreme,7/13,7/19,Summer - Week Nearest Average,Typical,8/24,8/30,Winter - Week Nearest Average,Typical,12/22,12/28\n"


class TextTests(unittest.TestCase):
    def test_weeks_come_from_the_weather_file(self):
        self.assertEqual([(p["name"], p["start"]) for p in timesteps.typical(EPW)], [("winter", [12, 22]), ("summer", [8, 24])])
        self.assertEqual([p["start"] for p in timesteps.typical(b"LOCATION,X\n")], [[1, 15], [7, 15]])
        self.assertEqual(timesteps.typical(b"TYPICAL/EXTREME PERIODS,1,Winter - Week,Typical,12/29,1/4\n")[0]["start"], [12, 25])

    def test_a_report_is_read_by_its_heading(self):
        eio = "! <Component Sizing Information>, Component Type, Component Name, Input Field Description, Value\n Component Sizing Information, Fan:X, F 1, Design Size Maximum Flow Rate [m3/s], 1.5E-002\n"
        self.assertEqual(timesteps.sizes(eio), {("fan:x", "f 1"): {"maximum_flow_rate": "1.5E-002"}})

    def test_what_is_large_has_its_amount(self):
        far = {"energy": {"gas": {"reference_kwh": 20, "kwh": 22, "difference_pct": 10.0}, "electricity": {"reference_kwh": 100, "kwh": 100.5, "difference_pct": 0.5}}, "peak": {}, "zone_k": {"worst_zone": "A", "rmse": 0.1}}
        self.assertEqual(timesteps._large(far), ["gas by +2.0 kWh (+10.0 %)"])


@unittest.skipUnless(HAS_EP, "EnergyPlus is not installed")
class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from twin_server.eplus_adapter import EnergyPlusAdapter
        cls.adapter, cls.sch = EnergyPlusAdapter(ROOT), idf.schema(ROOT)
        cls.office = make.office(ROOT, floors=2)
        cls.epw = cls.adapter.default_weather() if hasattr(cls.adapter, "default_weather") else next((ROOT / "WeatherData").glob("USA_IL*.epw")).read_bytes()
        cls.body = {"steps": [4, 60], "periods": [{"name": "days", "start": [1, 21], "days": 1}]}
        cls.plan = timesteps.plan(cls.office, cls.epw, cls.body, cls.sch)
        cls.doc = timesteps.run(cls.office, cls.epw, cls.adapter, cls.plan, 2, threading.Event(), lambda *_: None)

    def case(self, group, steps):
        return next(c for g in self.doc["groups"] if g["group"] == group for c in g["cases"] if c["steps_per_hour"] == steps)

    def test_a_plan_that_can_not_be_compared_is_refused(self):
        for body in ({"steps": [7]}, {"steps": [6]}, {"periods": [{"name": "x", "start": [1, 1], "days": 40}]}, {"periods": [{"name": "x", "start": [12, 30], "days": 7}]}, {"steps": [4, 10, 12, 60], "periods": [{"name": str(i), "start": [1, 1], "days": 1} for i in range(3)]}):
            with self.assertRaises(ValueError, msg=str(body)):
                timesteps.plan(self.office, self.epw, body, self.sch)

    def test_copied_sizes_repeat_the_first_result(self):
        self.assertEqual(self.doc["copied_sizes"]["missing"], [])
        self.assertEqual(self.doc["copied_sizes"]["fields"], self.plan["autosized_fields"])
        self.assertTrue(all(c["ok"] for c in self.doc["copied_sizes_proof"]), self.doc["copied_sizes_proof"])

    def test_sizes_change_only_in_the_group_that_sizes(self):
        self.assertGreater(self.case("resized", 60)["sizes"]["changed"], 0)
        self.assertNotIn("sizes", self.case("fixed", 60))
        self.assertIsNone(self.case("fixed", 60)["sizing_average_minutes"])
        self.assertEqual(self.case("resized", 60)["sizing_average_minutes"], 60)

    def test_every_case_says_how_it_was_computed(self):
        self.assertEqual(self.doc["window_minutes"], 30)  # 10 and 15 minutes meet only every half hour
        for g in self.doc["groups"]:
            for c in g["cases"]:
                self.assertEqual(c["effective_steps_per_hour"], c["steps_per_hour"])
                self.assertGreaterEqual(c["system_steps"], c["steps_per_hour"] * 24)
                self.assertLessEqual(c["shortest_system_step_minutes"], 60 / c["steps_per_hour"])
                self.assertGreater(c["warmup_days"], 0)
                self.assertLessEqual(c["peak_w"]["electricity"], c["own_step_peak_w"]["electricity"] + 0.01)  # a mean is never above the highest step in it
                self.assertIsNone(c["unmet"]["heating_occupied"])  # nobody is in this building, so 0 would be a wrong comfort

    def test_a_size_that_is_not_reported_leaves_no_fixed_group(self):
        first = study.run_cases([("a", study.period_text(self.office, (1, 21), 1, 6))], self.epw, self.adapter, detail={"window_minutes": 30, "zones": []})["a"]
        less = "\n".join(l for l in first["eio"].splitlines() if "Boiler:HotWater" not in l)
        text, _, missing = timesteps.fix_sizes(self.office, less, self.sch)
        self.assertIsNone(text)
        self.assertEqual(len(missing), 2)

    def test_a_model_without_autosized_equipment_has_one_group(self):
        text = make.workshop(1)
        planned = timesteps.plan(text, self.epw, {"steps": [60], "periods": [{"name": "day", "start": [7, 21], "days": 1}]}, self.sch)
        self.assertEqual(planned["groups"], ["fixed"])
        doc = timesteps.run(text, self.epw, self.adapter, planned, 2, threading.Event(), lambda *_: None)
        self.assertIsNone(doc["copied_sizes"])
        self.assertEqual([c["state"] for c in doc["groups"][0]["cases"]], ["done"] * len(planned["steps"]))

    def test_through_http_the_model_stays(self):
        from fastapi.testclient import TestClient
        from twin_server.api import create_app
        with TestClient(create_app(self.adapter, max_runs=2)) as c:
            before = c.get("/api/model/identity").json()
            self.assertEqual(c.post("/api/experiments/timesteps", json={"steps": [7]}).status_code, 422)
            r = c.post("/api/experiments/timesteps", json=self.body)
            self.assertEqual(r.status_code, 202, r.text)
            key, end = r.json()["id"], time.monotonic() + 240
            while (doc := c.get(f"/api/experiments/{key}").json())["state"] in ("queued", "running") and time.monotonic() < end:
                time.sleep(0.5)
            self.assertEqual(doc["state"], "done", doc["error"])
            self.assertEqual(doc["done"], doc["total"])
            self.assertTrue(doc["result"]["says"])
            self.assertEqual(c.get("/api/model/identity").json(), before)


if __name__ == "__main__":
    unittest.main()
