"""Time steps: same equipment against equipment sized again, and what may be said about the difference."""
from __future__ import annotations

import os
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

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
        far = {"energy": {"gas": {"reference_kwh": 20, "kwh": 22, "difference_kwh": 2, "difference_pct": 10.0}, "electricity": {"reference_kwh": 100, "kwh": 100.5, "difference_kwh": 0.5, "difference_pct": 0.5}}, "peak": {}, "zone_k": {"worst_zone": "A", "rmse": 0.1}}
        self.assertEqual(timesteps._large(far), ["gas by +2.0 kWh (+10.0 %)"])


def result(energy=None, peaks=None, zones=None, steps=4, unmet=None):
    """What one simulation returned. A name that is not there was not reported."""
    zones = {"A": [20, 21], "B": [20, 20]} if zones is None else zones
    energy = {"electricity": [100.0]} if energy is None else energy
    peaks = {n: 1000.0 if sum(v) else 0.0 for n, v in energy.items()} if peaks is None else peaks
    return {"monthly_kwh": energy, "peak_w": {}, "window_peak_w": {n: {"w": w, "window": 1} for n, w in peaks.items()}, "series": [f"zone_temperature_k|{z}" for z in zones], "hourly": {f"zone_temperature_k|{z}": v for z, v in zones.items()},
            "unmet_h": {f"{what}|{z}": h for z, h in (unmet or dict.fromkeys(zones, 0.0)).items() for what in study.UNMET}, "log": {}, "steps_per_hour": steps, "system_steps": 96, "shortest_system_step_minutes": 1, "steps": 96, "eio": "", "runtime_s": 1, "ms_per_simulated_minute": 1,
            "memory_mb": 1, "case_sha256": "x", "from_cache": False}


class VerdictTests(unittest.TestCase):
    """Two results that somebody made up, and what may be said about them."""
    def judge(self, a, b):
        return timesteps._judge(timesteps._far(a, b))

    def test_a_fuel_that_begins_or_ends_at_zero_is_large_in_both_directions(self):
        none, much = result({"electricity": [100.0], "gas": [0.0]}, {"electricity": 1000, "gas": 0}), result({"electricity": [100.0], "gas": [100.0]}, {"electricity": 1000, "gas": 100000})
        up, down = self.judge(none, much), self.judge(much, none)
        self.assertEqual((up["verdict"], up["large"]), ("different", ["gas by +100.0 kWh from almost nothing", "the gas peak by +100.00 kW"]))
        self.assertEqual((down["verdict"], down["large"]), ("different", ["gas by -100.0 kWh (-100.0 %)", "the gas peak by -100.00 kW (-100.0 %)"]))

    def test_the_example_of_the_review(self):
        """Nothing but a fuel that goes from 0 to 100 kWh, no hour of any zone."""
        a, b = result({"district_heating": [0]}, {"district_heating": 0}, {}), result({"district_heating": [100]}, {"district_heating": 100000}, {})
        got = self.judge(a, b)
        self.assertEqual((got["verdict"], len(got["large"])), ("different", 2))
        self.assertTrue(any("zone" in g for g in got["not_compared"]))

    def test_a_little_from_zero_is_not_large_and_a_measured_zero_is_no_gap(self):
        a, b = result({"electricity": [100.0], "gas": [0.0]}), result({"electricity": [100.0], "gas": [0.4]}, {"electricity": 1000, "gas": 10})
        self.assertEqual(self.judge(a, b)["verdict"], "alike")
        self.assertEqual(self.judge(a, a)["verdict"], "alike")

    def test_a_gap_is_never_alike(self):
        full = result({"electricity": [100.0], "gas": [50.0]})
        for name, other in (("a meter", result({"electricity": [100.0]})), ("a peak", result({"electricity": [100.0], "gas": [50.0]}, {"electricity": 1000})), ("a zone", result({"electricity": [100.0], "gas": [50.0]}, zones={"A": [20, 21]})),
                            ("some hours", result({"electricity": [100.0], "gas": [50.0]}, zones={"A": [20, 21], "B": [20]})), ("every zone", result({"electricity": [100.0], "gas": [50.0]}, zones={})), ("everything", result({}, {}, {}))):
            for a, b in ((full, other), (other, full)):
                with self.subTest(missing=name, first=a is full):
                    got = self.judge(a, b)
                    self.assertEqual((got["verdict"], got["large"]), ("not enough", []))
                    self.assertTrue(got["not_compared"])
        self.assertEqual(self.judge(result({}, {}, {}), result({}, {}, {}))["verdict"], "not enough")

    def test_a_missing_meter_is_no_zero(self):
        d = study.differences(result({"electricity": [100.0]}), result({"electricity": [100.0], "gas": [5.0]}))["energy"]["gas"]
        self.assertEqual((d["reference_kwh"], d["kwh"], d["difference_kwh"], d["difference_pct"]), (None, 5.0, None, None))

    def test_equal_totals_with_other_peaks_or_rooms_are_different(self):
        self.assertEqual(self.judge(result(), result(peaks={"electricity": 1100}))["large"], ["the electricity peak by +0.10 kW (+10.0 %)"])
        self.assertEqual(self.judge(result(), result(zones={"A": [20, 21], "B": [21, 21]}))["large"], ["the room temperature by 1.00 K RMS in B"])

    # --- the copied sizes ---
    def study(self, change=None, periods=("winter",), sized=9, steps=(4, 60)):
        """A whole study without EnergyPlus: change(period, group, steps) gives the result of one case."""
        planned = {"source_steps": 4, "steps": list(steps), "periods": [{"name": p, "start": [1, 1 + 14 * n], "days": 7} for n, p in enumerate(periods)], "groups": ["resized", "fixed"] if sized else ["fixed"], "autosized_fields": sized, "window_minutes": 15, "sizing_steps": None, "people": True, "total": 8}
        order = [(p["name"], g) for p in planned["periods"] for g in planned["groups"]]

        def cases(rows, *_):
            if rows[0][0] == "first":
                return {"first": result()}
            period, group = order.pop(0)
            return {s: {"error": "it stopped"} if (r := (change(period, group, int(s)) if change else None) or result(steps=int(s))) == "failed" else r for s, _ in rows}
        adapter = SimpleNamespace(root=ROOT, build=lambda: {})
        with mock.patch.object(study, "run_cases", cases), mock.patch.object(study, "period_text", lambda text, *_: text), mock.patch.object(timesteps, "fix_sizes", lambda *_: ("fixed", [], [])), mock.patch.object(timesteps, "idf", SimpleNamespace(schema=lambda _: None, Model=lambda *_: SimpleNamespace(all=lambda _: []))):
            return timesteps.run("text", b"", adapter, planned, 1, threading.Event(), lambda *_: None)

    def words(self, doc):
        return " ".join(doc["says"])

    def test_alike_needs_every_case_and_a_copy_that_holds(self):
        doc = self.study()
        self.assertEqual([c["state"] for c in doc["copied_sizes_proof"]], ["repeats it"])
        self.assertIn("With the same equipment, 60 instead of 4 steps per hour changes less than the limits", self.words(doc))
        self.assertIn("Leave the time step as it is", self.words(doc))

    def test_a_copy_with_the_same_energy_and_another_peak_or_room_is_no_copy(self):
        for name, other in (("peak", result(peaks={"electricity": 1100})), ("room", result(zones={"A": [20, 21], "B": [21, 21]})), ("another meter", result({"electricity": [100.0], "heating_load": [3.0]}))):
            with self.subTest(name):
                doc = self.study(lambda p, g, s: other if g == "fixed" else None)
                self.assertFalse(doc["copied_sizes_proof"][0]["ok"])
                self.assertFalse(next(g for g in doc["groups"] if g["group"] == "fixed")["usable"])
                self.assertIn("With the same equipment nothing can be said", self.words(doc))
                self.assertNotRegex(self.words(doc), "With the same equipment, 60|Leave the time step as it is")

    def test_a_reference_that_failed_leaves_nothing_to_say(self):
        for failed in ("fixed", "resized"):
            with self.subTest(failed):
                doc = self.study(lambda p, g, s: "failed" if g == failed and s == 4 else None)
                self.assertEqual((doc["copied_sizes_proof"][0]["state"], doc["copied_sizes_proof"][0]["ok"]), ("not checked", False))
                self.assertIn("With the same equipment nothing can be said", self.words(doc))
                self.assertIn("There is no conclusion", self.words(doc))
                self.assertNotIn("Leave the time step", self.words(doc))
        doc = self.study(lambda p, g, s: "failed" if s == 4 else None, sized=0)
        self.assertEqual(doc["copied_sizes_proof"], [])
        self.assertIn("because the case with the 4 steps per hour of the model failed", self.words(doc))

    def test_a_period_whose_copy_was_not_checked_is_not_covered_by_the_other(self):
        doc = self.study(lambda p, g, s: "failed" if (p, g, s) == ("summer", "fixed", 4) else None, periods=("winter", "summer"))
        self.assertEqual([(c["period"], c["ok"]) for c in doc["copied_sizes_proof"]], [("winter", True), ("summer", False)])
        self.assertIn("winter: With the same equipment, 60 instead of 4 steps per hour changes less", self.words(doc))
        self.assertIn("summer: With the same equipment nothing can be said", self.words(doc))
        self.assertNotIn("Leave the time step", self.words(doc))

    def test_a_case_that_failed_is_named(self):
        doc = self.study(lambda p, g, s: "failed" if s == 60 else None)
        self.assertIn("the case with 60 steps per hour failed", self.words(doc))
        self.assertNotIn("Leave the time step", self.words(doc))

    def test_hours_that_missed_the_setpoint_are_reported_and_the_limits_are_named_as_ours(self):
        doc = self.study(lambda p, g, s: result(unmet={"A": 0.0, "B": 3.5}) if s == 60 else None)
        self.assertIn("heating occupied +3.5", self.words(doc))
        self.assertEqual(doc["limits"], {"energy_pct": 1.0, "energy_kwh": 1.0, "peak_pct": 5.0, "peak_w": 50.0, "zone_k": 0.2})
        self.assertIn("no standard", doc["limits_are"])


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
