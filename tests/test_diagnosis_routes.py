"""Healthy references, events, diagnosis and drill-down over HTTP: read only, the same answer later and after a restart."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "energyplus-twin"), str(ROOT / "energyplus-twin" / "examples" / "forecast")]

import isolated_twin  # noqa: E402,F401
import synthetic  # noqa: E402
from adapter_contract import FirstOrderLagAdapter  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from test_detect import TWINS, made  # noqa: E402
from twin_server import auth, detect, forecast, model_workspace, telemetry  # noqa: E402
from twin_server.api import create_app  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402
from twin_server.store import SqliteRepository  # noqa: E402

READY = EnergyPlusAdapter().health().ok
UNITS = {"T": "degC", "FLOW": "kg/s", "DAMPER": "1", "DAT": "degC", "SAT": "degC", "FAN": "kg/s"}
HEAD = {"format": telemetry.FORMAT, "origin": "synthetic", "points": [{"point": n, "kind": "feedback" if n == "DAMPER" else "observation", "twin": t, "unit": UNITS[n]} for n, t in TWINS.items()]}
TERMINAL, LOOP, COIL, ZONE = "air_terminal:zone_b_vav_reheat", "air_loop:ahu", "heating_coil:zone_b_reheat_coil", "zone:zone_b"


def point(name, obj, unit, variable="v", key="k", writable=False):
    return {"name": name, "direction": "input" if writable else "output", "unit": unit, "value_type": "number", "writable": writable, "object": obj, "label": name, **({} if writable else {"variable": variable, "key": key})}


NODE_T, NODE_M = "System Node Temperature", "System Node Mass Flow Rate"
GRAPH = {"format": "twin-graph/v1", "zones": [{"id": ZONE, "name": "Zone B", "inlets": ["B Supply"], "returns": ["B Return"]}],
         "equipment": [{"id": LOOP, "category": "air loop", "type": "AirLoopHVAC", "name": "AHU", "serves": [ZONE], "inlets": ["Loop In"], "outlets": ["Loop Out"]},
                       {"id": "splitter:s", "category": "splitter", "type": "AirLoopHVAC:ZoneSplitter", "name": "S", "parent": LOOP, "serves": [ZONE], "inlets": ["Path In"], "outlets": ["B In"]},
                       {"id": "fan:f", "category": "fan", "type": "Fan:VariableVolume", "name": "F", "parent": LOOP, "serves": [ZONE], "inlets": ["Coil Out"], "outlets": ["Loop Out"]},
                       {"id": TERMINAL, "category": "air terminal", "type": "AirTerminal:SingleDuct:VAV:Reheat", "name": "B VAV", "serves": [ZONE], "inlets": ["B In"], "outlets": ["B Damper", "B Supply"]},
                       {"id": COIL, "category": "heating coil", "type": "Coil:Heating:Electric", "name": "B Coil", "parent": TERMINAL, "serves": [ZONE], "inlets": ["B Damper"], "outlets": ["B Supply"]}],
         "connections": [{"from": "splitter:s", "to": TERMINAL, "node": "B In"}, {"from": COIL, "to": ZONE, "node": "B Supply"}],
         "points": [point(TWINS["T"], ZONE, "degC"), point("zone_b.cooling_setpoint_c", ZONE, "degC", writable=True), point(TWINS["FLOW"], TERMINAL, "kg/s", NODE_M, "B Supply"),
                    point(TWINS["DAT"], TERMINAL, "degC", NODE_T, "B Supply"), point(TWINS["DAMPER"], TERMINAL, "1"), point("zone_b_vav_reheat.inlet_temp_c", TERMINAL, "degC", NODE_T, "B In"),
                    point("zone_b_reheat_coil.heating_w", COIL, "W"), point(TWINS["SAT"], LOOP, "degC", NODE_T, "Loop Out"), point(TWINS["FAN"], LOOP, "kg/s", NODE_M, "Loop Out")],
         "notes": []}


def biased(at=300, size=0.6, what="T"):
    return lambda i, n, v: v + size if n == what and i >= at else v


class Made:
    """Forecasts with made records and recordings, written into the store of a server."""

    def __init__(self, repo):
        self.store = object.__new__(forecast.Store)
        self.store.repo = repo

    def add(self, seed, change=lambda i, n, v: v, minutes=720, stored=None, state="done", day=0, withheld=range(0), model="m" * 64, weather="persistence", engine="1", outdoor=28.0):
        d = made(seed, change, minutes, outdoor)
        times = [dt.datetime.fromisoformat(t) + dt.timedelta(days=day or seed) for t in d["targets"]]
        lines = [HEAD] + [{"point": n, "event": t.isoformat(), "receipt": (t + dt.timedelta(seconds=5)).isoformat(), "value": p["measured"][i]} for n, p in d["points"].items() for i, t in enumerate(times) if p["measured"][i] is not None]
        text = "".join(json.dumps(x) + "\n" for x in lines)
        source = telemetry.MemorySource(*telemetry.parse_lines(text)[:2])
        trace = self.store.add_trace(text, {"name": "made", "origin": "synthetic", "header": source.header.doc})
        bindings = telemetry.bind(source.header, GRAPH["points"], GRAPH)
        issued = minutes - len(withheld)
        doc = {"title": f"day {seed}", "trace_id": trace["trace_id"], "trace_sha256": trace["file_sha256"], "origin": "synthetic", "claim": "causal", "claim_condition": None, "availability": "recorded",
               "config": {"weather": weather}, "model": {"sha256": model, "version_id": "v1", "revision": 1}, "engine": {"version": engine}, "targets": list(TWINS), "bindings": bindings, "graph": GRAPH,
               "first_issue_at": times[0].isoformat(), "last_target": times[-1].isoformat(), "steps": minutes}
        key = self.store.add(doc, {"model.idf": b"made model " + model.encode(), "weather.epw": b"w"})["forecast_id"]
        rows = []
        for i, t in enumerate(times):
            cmd = {"requested": 24.0, "used": 24.0, "rule": "used", "point": "SP", "event": times[0].isoformat(), "receipt": times[0].isoformat()}
            rows.append({"format": forecast.FORMAT, "k": i, "issue_at": (t - forecast.STEP).isoformat(), "cutoff": (t - forecast.STEP).isoformat(), "target": t.isoformat(), "status": "withheld" if i in withheld else "issued",
                         "why": ["weather is old"] if i in withheld else [], "stale": [], "weather": {"dry_bulb_c": {"value": d["outdoor"][i], "point": "OA", "event": t.isoformat(), "receipt": t.isoformat()}}, "weather_used": {},
                         "commands": {"zone_b.cooling_setpoint_c": cmd}, "applied": {"zone_b.cooling_setpoint_c": 24.0}, "predictions": {n: {"simulated": p["simulated"][i], "value": p["simulated"][i]} for n, p in d["points"].items()}})
        self.rows = {**getattr(self, "rows", {}), key: rows}
        self.keep(key, len(rows) if stored is None else stored)
        self.store.update(key, state=state, result={"issued": issued, "withheld": len(withheld)} if state == "done" else None)
        return key

    def keep(self, key, upto):
        for r in self.rows[key][self.store.count(key):upto]:
            self.store.keep(key, r["k"], r, f"chain-{key}-{r['k']}", 1.0)


class Base(unittest.TestCase):
    env: dict = {}

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.open()

    def open(self):
        with mock.patch.dict(os.environ, self.environment()):
            self.repo = SqliteRepository(str(self.folder / "runs.sqlite"))
            self.http = TestClient(create_app(FirstOrderLagAdapter(), self.repo), raise_server_exceptions=False)
        self.http.__enter__()
        self.addCleanup(self.http.__exit__, None, None, None)
        self.made = Made(self.repo) if not hasattr(self, "made") else self.reopened()

    def reopened(self):
        self.made.store.repo = self.repo
        return self.made

    def environment(self):
        return self.env

    def get(self, path, status=200, **params):
        answer = self.http.get(path, params=params)
        self.assertEqual(answer.status_code, status, answer.text)
        return answer.json()

    def post(self, ids, status=201, **more):
        answer = self.http.post("/api/diagnosis/references", json={"title": "july", "forecast_ids": ids, "checked_by_note": "walked the plant, all normal", **more})
        self.assertEqual(answer.status_code, status, answer.text)
        return answer.json()

    def reference(self):
        self.healthy = [self.made.add(s) for s in (1, 2, 3)]
        return self.post(self.healthy)["reference_id"]


def timeless(doc):
    return {k: v for k, v in doc.items() if k not in ("computed_ms", "cached", "stored_minutes", "complete", "state", "judged", "decided_at")}


FIXED = ("id", "point", "kind", "sign", "limit", "from", "alarm", "alarm_at", "basis")


class ReferenceTests(Base):
    def test_the_limits_are_those_of_detect_and_carry_the_hashes(self):
        key = self.reference()
        doc = self.get(f"/api/diagnosis/references/{key}")
        self.assertEqual([f["forecast_id"] for f in doc["forecasts"]], self.healthy)
        self.assertEqual(doc["forecasts"][0]["chain"], f"chain-{self.healthy[0]}-719")
        self.assertRegex(doc["limits_sha256"], "^[0-9a-f]{64}$")
        self.assertEqual(set(doc["limits"]["points"]), set(TWINS))
        self.assertEqual([r["reference_id"] for r in self.get("/api/diagnosis/references")["references"]], [key])
        again = self.post(self.healthy, status=201)
        self.assertEqual((again["reference_id"], len(self.get("/api/diagnosis/references")["references"])), (key, 1))
        self.assertEqual(self.http.delete(f"/api/diagnosis/references/{key}").status_code, 405)
        self.assertIn(f"Only {len(self.healthy)} healthy days", doc["warning"])

    def test_days_that_can_not_be_references_are_refused_with_plain_words(self):
        good = self.made.add(1)
        for why, status, other in (("no such forecast", 404, "00000000-0000-4000-8000-000000000000"), ("not finished", 409, self.made.add(2, state="running")), ("model", 409, self.made.add(3, model="n" * 64)),
                                   ("weather", 409, self.made.add(4, weather="forecast")), ("EnergyPlus", 409, self.made.add(5, engine="2")), ("withheld", 409, self.made.add(6, withheld=range(100, 300))),
                                   ("same day", 409, self.made.add(1))):
            with self.subTest(why):
                self.assertIn(why, self.post([good, other], status=status)["detail"])
        self.post([good], status=422)
        self.post([good, good], status=422)
        self.get("/api/diagnosis/references/00000000-0000-4000-8000-000000000000", 404)


class EventTests(Base):
    def test_an_event_with_everything_that_it_was_drawn_from(self):
        ref, judged = self.reference(), self.made.add(10, biased())
        doc = self.get(f"/api/forecasts/{judged}/events", reference=ref)
        self.assertIn("no proof of a fault", doc["note"])
        e = doc["events"][0]
        self.assertEqual((e["point"], e["sign"], e["kind"]), ("T", 1, "deviation"))
        alarm = e["alarm_minute"]
        self.assertTrue(314 <= alarm <= 330)
        self.assertIn(e["test"], ("level", "jump"))
        self.assertTrue(e["from_minute"] <= e["since_minute"] <= alarm)
        self.assertEqual((e["links"]["forecast_id"], e["links"]["chain"], e["links"]["model"]["version_id"]), (judged, f"chain-{judged}-{alarm}", "v1"))
        self.assertEqual(e["links"]["evidence"], f"/api/forecasts/{judged}/steps/{alarm}")
        self.assertEqual(e["links"]["weather"]["observed"]["dry_bulb_c"]["point"], "OA")
        self.assertEqual(e["links"]["zones"], [ZONE])
        self.assertIn(TERMINAL, e["links"]["equipment"])
        used = [r for r in e["readings"] if r["point"] == "T"]
        self.assertEqual(used[-1]["minute"], alarm)
        self.assertTrue(all(r["event"] and r["receipt"] for r in used))
        self.assertGreaterEqual(e["alarm_at"], used[-1]["receipt"])
        self.assertEqual((e["basis"]["status"], e["basis"]["claim"], e["basis"]["origin"], e["basis"]["availability"]), ("issued", "causal", "synthetic", "recorded"))
        self.assertIsInstance(doc["computed_ms"], float)
        self.assertNotIn(str(self.folder), json.dumps(doc))
        self.assertTrue(self.get(f"/api/forecasts/{judged}/events", reference=ref)["cached"])

    def test_minutes_that_were_not_judged_are_listed_with_the_reason(self):
        ref = self.reference()
        judged = self.made.add(10, lambda i, n, v: None if n == "T" and 290 <= i < 295 else biased()(i, n, v), withheld=range(280, 283))
        e = self.get(f"/api/forecasts/{judged}/events", reference=ref)["events"][0]
        why = {(x["from_minute"], x["to_minute"], x["reason"]) for x in e["excluded"]}
        self.assertIn((280, 282, "withheld: weather is old"), why)
        self.assertIn((290, 294, "no good reading in this minute"), why)
        self.assertTrue(any(a == 295 and "the stretch had just begun" in text for a, _, text in why), why)

    def test_a_day_that_could_not_be_judged_says_so(self):
        ref, dark = self.reference(), self.made.add(10, lambda i, n, v: None if n == "T" else v, withheld=range(300, 400))
        doc = self.get(f"/api/forecasts/{dark}/events", reference=ref)
        lost = {x["point"]: x for x in doc["not_judged"]}
        self.assertEqual((doc["judged"]["T"], lost["T"]["minutes"]), (0, 720))
        self.assertEqual({r["reason"]: r["minutes"] for r in lost["T"]["reasons"]}, {"no good reading in this minute": 620, "withheld: weather is old": 100})

    def test_pages_lose_and_repeat_nothing(self):
        ref = self.reference()
        judged = self.made.add(10, lambda i, n, v: v + {"T": 0.6, "FLOW": -0.06, "SAT": 2, "DAT": 2, "FAN": -0.06}.get(n, 0) * (i >= 250 and (i // 60) % 2 == 0))
        whole = self.get(f"/api/forecasts/{judged}/events", reference=ref, limit=100)
        self.assertGreater(len(whole["events"]), 3)
        self.assertIsNone(whole["next_cursor"])
        self.assertEqual([(e["alarm"], e["id"]) for e in whole["events"]], sorted((e["alarm"], e["id"]) for e in whole["events"]))
        seen, cursor = [], None
        while True:
            page = self.get(f"/api/forecasts/{judged}/events", reference=ref, limit=2, **({"cursor": cursor} if cursor else {}))
            seen += page["events"]
            if not (cursor := page["next_cursor"]):
                break
        self.assertEqual(seen, whole["events"])
        for bad in ({"cursor": "nonsense"}, {"limit": 0}, {"limit": 101}):
            self.get(f"/api/forecasts/{judged}/events", 422, reference=ref, **bad)

    def test_a_running_forecast_gives_the_same_events_later_and_after_a_restart(self):
        ref = self.reference()
        judged = self.made.add(10, biased(), stored=400, state="running")
        early = self.get(f"/api/forecasts/{judged}/events", reference=ref)
        self.assertEqual((early["stored_minutes"], early["complete"], len(early["events"])), (400, False, 1))
        self.made.keep(judged, 720)
        self.made.store.update(judged, state="done")
        late = self.get(f"/api/forecasts/{judged}/events", reference=ref)
        self.assertEqual(late["stored_minutes"], 720)
        for a, b in zip(early["events"], late["events"]):
            self.assertEqual({k: a[k] for k in FIXED}, {k: b[k] for k in FIXED})
        self.http.__exit__(None, None, None)
        self.open()
        after = self.get(f"/api/forecasts/{judged}/events", reference=ref)
        self.assertEqual((timeless(after), after["cached"]), (timeless(late), False))

    def test_the_diagnosis_is_a_review_of_the_day(self):
        ref, judged = self.reference(), self.made.add(10, biased())
        doc = self.get(f"/api/forecasts/{judged}/diagnosis", reference=ref)
        self.assertEqual(doc["kind"], "retrospective")
        self.assertIn("no proof of a fault", doc["note"])
        d = doc["diagnoses"][0]
        self.assertEqual(d["cause"], "zone air sensor")
        self.assertEqual(d["event_ids"], [self.get(f"/api/forecasts/{judged}/events", reference=ref)["events"][0]["id"]])
        self.assertIn("as expected", {w["evidence"] for w in d["witnesses"]})
        self.assertTrue(d["possible"] and d["evidence"] and d["points"])
        self.assertIn("next_measurement", d)
        self.assertTrue(doc["decided_at"])
        quiet = self.get(f"/api/forecasts/{self.made.add(11)}/diagnosis", reference=ref)
        self.assertEqual(quiet["diagnoses"], [])
        self.assertGreater(quiet["judged"]["T"], 0.9)
        empty = self.get(f"/api/forecasts/{self.made.add(12, stored=0, state='queued')}/diagnosis", reference=ref)
        self.assertEqual((empty["diagnoses"], empty["decided_at"], empty["stored_minutes"]), ([], None, 0))

    def test_what_can_not_be_judged(self):
        ref = self.reference()
        none = "00000000-0000-4000-8000-000000000000"
        for path in ("events", "diagnosis"):
            self.assertIn("forecast", self.get(f"/api/forecasts/{none}/{path}", 404, reference=ref)["detail"])
            self.assertIn("reference", self.get(f"/api/forecasts/{self.healthy[0]}/{path}", 404, reference=none)["detail"])
            self.assertIn("healthy", self.get(f"/api/forecasts/{self.healthy[0]}/{path}", 409, reference=ref)["detail"])
            self.assertIn("healthy", self.get(f"/api/forecasts/{self.made.add(1)}/{path}", 409, reference=ref)["detail"])
            self.assertIn("model", self.get(f"/api/forecasts/{self.made.add(20, model='n' * 64)}/{path}", 409, reference=ref)["detail"])
            self.get(f"/api/forecasts/{self.healthy[0]}/{path}", 422)

    def test_a_day_of_1440_minutes_answers_in_seconds(self):
        ref = self.post([self.made.add(s, minutes=1440) for s in (1, 2)])["reference_id"]
        judged = self.made.add(10, biased(), minutes=1440)
        began = time.perf_counter()
        first = self.get(f"/api/forecasts/{judged}/events", reference=ref)
        print(f"\n1440 minutes, {len(TWINS)} points: {first['computed_ms']:.0f} ms, request {1000 * (time.perf_counter() - began):.0f} ms", file=sys.stderr)
        self.assertLess(first["computed_ms"], 20000)


class DrillTests(Base):
    def test_neighbours_and_values_of_one_minute(self):
        judged = self.made.add(10, lambda i, n, v: None if n == "DAT" and i == 5 else v)
        doc = self.get(f"/api/forecasts/{judged}/equipment/{TERMINAL}", k=5)
        self.assertEqual((doc["minute"], doc["equipment"]["id"], doc["equipment"]["parts"]), (5, TERMINAL, [COIL]))
        self.assertEqual([n["id"] for n in doc["upstream"]], ["splitter:s"])
        self.assertEqual([n["id"] for n in doc["downstream"]], [ZONE])
        self.assertEqual([n["id"] for n in self.get(f"/api/forecasts/{judged}/equipment/{COIL}")["upstream"]], [TERMINAL])
        self.assertEqual([n["id"] for n in self.get(f"/api/forecasts/{judged}/equipment/splitter:s")["upstream"]], ["fan:f"])
        self.assertEqual([n["id"] for n in self.get(f"/api/forecasts/{judged}/equipment/{LOOP}")["downstream"]], ["splitter:s"])
        self.assertEqual([n["id"] for n in self.get(f"/api/forecasts/{judged}/equipment/fan:f")["downstream"]], ["splitter:s"])
        t = doc["leaving"]["temp_c"]
        self.assertEqual((t["simulated"]["value"], t["simulated"]["source"], t["simulated"]["unit"]), (13.0, "simulated", "degC"))
        lost = t["measured"]
        self.assertEqual((lost["value"], lost["source"], lost["point"]), (None, "missing", "DAT"))
        self.assertTrue(lost["why"] and lost["needed"])
        flow = doc["leaving"]["flow_kg_s"]["measured"]
        self.assertEqual((flow["source"], flow["age_s"], flow["quality"]), ("measured", 0.0, "good"))
        self.assertTrue(flow["receipt"] and flow["ts"])
        for side in ("simulated", "measured"):
            entering = doc["entering"]["temp_c"][side]
            self.assertEqual((entering["value"], entering["source"]), (None, "missing"))
            self.assertTrue(entering["needed"])
        self.assertEqual(doc["heat"]["total_w"]["simulated"]["source"], "missing")
        zone = self.get(f"/api/forecasts/{judged}/equipment/{ZONE}")
        command = zone["commands"][0]
        self.assertEqual((command["point"], command["requested"]["value"], command["used"]["value"], command["applied"]["value"], command["requested"]["source"]), ("zone_b.cooling_setpoint_c", 24.0, 24.0, 24.0, "command"))
        self.assertEqual((command["accepted"]["value"], command["feedback"]["source"]), (None, "missing"))
        self.assertEqual(zone["minute"], 719)
        self.get(f"/api/forecasts/{judged}/equipment/fan:nothing", 404)
        self.get(f"/api/forecasts/{judged}/equipment/{ZONE}", 404, k=720)
        self.get(f"/api/forecasts/{judged}/equipment/{ZONE}", 422, k=-1)
        self.get(f"/api/runs/00000000-0000-4000-8000-000000000000/equipment/{ZONE}", 404)


class AccessTests(Base):
    def environment(self):
        rows = []
        self.tokens = {}
        for role in ("viewer", "engineer"):
            self.tokens[role], row = auth.new_token(role, role)
            rows.append(row)
        path = self.folder / "tokens.json"
        path.write_text(json.dumps({"tokens": rows}), encoding="utf-8")
        return {"TWIN_TOKENS_FILE": str(path), "TWIN_PROTECT_READS": "1"}

    def test_a_viewer_reads_and_only_an_engineer_names_healthy_days(self):
        ids = [self.made.add(s) for s in (1, 2)]
        body = {"title": "t", "forecast_ids": ids, "checked_by_note": "checked"}
        as_ = lambda role: {"Authorization": f"Bearer {self.tokens[role]}"}
        self.assertEqual(self.http.post("/api/diagnosis/references", json=body).status_code, 401)
        self.assertEqual(self.http.post("/api/diagnosis/references", json=body, headers=as_("viewer")).status_code, 403)
        sent = self.http.post("/api/diagnosis/references", json=body, headers=as_("engineer"))
        self.assertEqual(sent.status_code, 201, sent.text)
        ref, judged = sent.json()["reference_id"], self.made.add(10, biased())
        for path in ("/api/diagnosis/references", f"/api/forecasts/{judged}/events?reference={ref}", f"/api/forecasts/{judged}/diagnosis?reference={ref}", f"/api/forecasts/{judged}/equipment/{ZONE}"):
            self.assertEqual(self.http.get(path, headers=as_("viewer")).status_code, 200, path)
            self.assertEqual(self.http.get(path).status_code, 401, path)

    def test_an_agent_finds_the_way_from_the_entry_document(self):
        doc = self.http.get("/api/agent", headers={"Authorization": f"Bearer {self.tokens['viewer']}"}).json()
        guide = doc["diagnosis"]
        self.assertIn("no proof of a fault", guide["reading"])
        calls = [s["call"] for s in guide["steps"]]
        self.assertEqual(calls, ["GET /api/forecasts", "POST /api/diagnosis/references", "GET /api/diagnosis/references", "GET /api/forecasts/{forecast_id}/events", "GET /api/forecasts/{forecast_id}/steps/{k}",
                                 "GET /api/forecasts/{forecast_id}/equipment/{equipment_id}", "GET /api/forecasts/{forecast_id}/diagnosis"])
        for s in guide["steps"]:
            self.assertIn("viewer" if s["call"].startswith("GET") else "engineer", s["roles"], s)
        listed = {p["call"]: p for p in doc["permissions"]}
        self.assertEqual(listed["POST /api/diagnosis/references"]["permission"], "propose")
        self.assertEqual(listed["GET /api/runs/{run_id}/equipment/{equipment_id}"]["permission"], "read")


@unittest.skipUnless(READY, "EnergyPlus 26.1 is not installed")
class EngineTests(unittest.TestCase):
    def test_from_made_building_to_diagnosis_and_a_run(self):
        self.addCleanup(model_workspace.reset_to_baseline)  # all tests of one process share a store
        adapter, lead, count = EnergyPlusAdapter(), 60, 120
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, TestClient(create_app(adapter, SqliteRepository(str(Path(folder) / "runs.sqlite")))) as c:
            model = synthetic.MODEL.read_text(encoding="utf-8")
            imported = c.post("/api/model/imports", json={"kind": "fresh", "model": {"name": "m.idf", "text": model}}).json()
            candidate = c.post(f"/api/model/imports/{imported['id']}/candidate").json()["id"]
            head, rows, _ = synthetic.make(adapter, 3, "07-15", lead, count, trouble=False)
            first = synthetic.window("07-15", lead)[1]

            def forecast_of(change, note):
                lines = [{**head, "title": note}] + [change(r) for r in rows]
                trace = c.post("/api/traces", json={"text": "".join(json.dumps(x) + "\n" for x in lines)})
                self.assertEqual(trace.status_code, 201, trace.text)
                key = c.post("/api/forecasts", json={"trace_id": trace.json()["trace_id"], "first_issue_at": first.isoformat(), "lead_in_minutes": lead, "intervals": count, "version": f"candidate:{candidate}"}).json()["forecast_id"]
                end = time.monotonic() + 90
                while (doc := c.get(f"/api/forecasts/{key}").json())["state"] not in ("done", "failed"):
                    self.assertLess(time.monotonic(), end)
                    time.sleep(0.1)
                self.assertEqual(doc["state"], "done", doc["error"])
                return key

            def shifted(size, after=None):
                def change(r):
                    on = r["point"] == "ZB-T" and r["value"] is not None and (after is None or dt.datetime.fromisoformat(r["event"]) >= first + dt.timedelta(minutes=after))
                    return {**r, "value": r["value"] + size} if on else r
                return change
            # Two recordings of one window can not be two healthy days, so the second starts a minute later.
            healthy = [forecast_of(shifted(0.0), "a")]
            first += dt.timedelta(minutes=1)
            healthy.append(forecast_of(shifted(0.02), "b"))
            sent = c.post("/api/diagnosis/references", json={"title": "made", "forecast_ids": healthy, "checked_by_note": "made without a fault"})
            self.assertEqual(sent.status_code, 201, sent.text)
            judged = forecast_of(shifted(1.5, after=40), "bias")
            events = c.get(f"/api/forecasts/{judged}/events", params={"reference": sent.json()["reference_id"]}).json()
            mine = [e for e in events["events"] if e["point"] == "ZB-T"]
            self.assertEqual(mine[0]["sign"], 1, events)
            self.assertIn("zone:zone_b", mine[0]["links"]["zones"])
            zone = c.get(f"/api/forecasts/{judged}/equipment/zone:zone_b", params={"k": mine[0]["alarm_minute"]}).json()
            temp = next(p for p in zone["points"] if p["point"] == "zone_b.temp_c")
            self.assertGreater(temp["measured"]["value"] - temp["simulated"]["value"], 0.5)
            near = c.get(f"/api/forecasts/{judged}/equipment/{zone['upstream'][0]['id']}").json()
            self.assertEqual(near["equipment"]["category"], "heating coil")
            terminal = c.get(f"/api/forecasts/{judged}/equipment/{near['upstream'][0]['id']}").json()
            self.assertEqual(terminal["equipment"]["category"], "air terminal")
            self.assertEqual(terminal["upstream"][0]["id"].split(":")[0], "splitter")
            # The house names its points in another way than the graph does; the values are the same ones.
            house = c.post("/api/runs", json={"clock_mode": "external", "config": {"start_at": "07-15T12:00"}}).json()["run_id"]
            c.post(f"/api/runs/{house}/inputs", json={"inputs": {"heating_setpoint_c": 20.0, "cooling_setpoint_c": 25.0}}, headers={"Idempotency-Key": "a"})
            self.assertEqual(c.post(f"/api/runs/{house}/advance", json={"steps": 3, "wait": True}).status_code, 200)
            room = c.get(f"/api/runs/{house}/equipment/{c.get('/api/model/graph').json()['zones'][0]['id']}").json()
            self.assertEqual(next(p for p in room["points"] if p["point"].endswith(".temp_c"))["simulated"]["source"], "simulated", room["points"])
            setpoint = next(x for x in room["commands"] if x["point"].endswith(".cooling_setpoint_c"))
            self.assertEqual((setpoint["requested"]["value"], setpoint["applied"]["value"]), (25.0, 25.0), setpoint)
            c.post(f"/api/runs/{house}/stop")
            self.assertEqual(c.post(f"/api/model/candidates/{candidate}/check").status_code, 200)
            self.assertEqual(c.post(f"/api/model/candidates/{candidate}/publish").status_code, 200)
            run = c.post("/api/runs", json={"clock_mode": "external", "config": {"start_at": "07-15T12:00"}}).json()["run_id"]
            self.assertEqual(c.post(f"/api/runs/{run}/advance", json={"steps": 5, "wait": True}).status_code, 200)
            coil = c.get(f"/api/runs/{run}/equipment/cooling_coil:ahu_cooling_coil").json()
            self.assertEqual(coil["heat"]["total_w"]["simulated"]["source"], "simulated", coil["heat"])
            self.assertLess(coil["heat"]["total_w"]["simulated"]["value"], 0)
            self.assertEqual(coil["heat"]["total_w"]["measured"]["source"], "missing")
            self.assertEqual(coil["entering"]["temp_c"]["measured"]["source"], "missing")
            self.assertIsNotNone(coil["leaving"]["humidity_ratio"]["simulated"]["value"])
            zone_b = c.get(f"/api/runs/{run}/equipment/zone:zone_b").json()
            self.assertIsNotNone(next(x for x in zone_b["commands"] if x["point"] == "zone_b.cooling_setpoint_c")["applied"]["source"])
            c.post(f"/api/runs/{run}/stop")


if __name__ == "__main__":
    unittest.main()
