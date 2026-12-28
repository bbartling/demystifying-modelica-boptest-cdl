"""What does this service do with a large building? Measured through a real server process on the loopback interface.

    python examples/scale/large_models.py --work DIR [--buildings office,hospital] [--write RESULTS.md]

The buildings are example files of the installed EnergyPlus (ENERGYPLUS_DIR/ExampleFiles). They are read from there and never copied
into the repository. The server gets new, disposable stores under DIR, which must be new or empty. The recording of the sensors is made
here by running the model and adding small noise: it is synthetic. A route that refuses or fails is recorded with its message.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import platform
import random
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Mapping

LAB = Path(__file__).resolve().parents[2]
for _folder in (LAB, LAB / "examples" / "forecast", Path(__file__).resolve().parent):
    if str(_folder) not in sys.path:
        sys.path.append(str(_folder))

import soak  # noqa: E402

BUILDINGS = {"office": "ASHRAE901_OfficeLarge_STD2019_Denver.idf", "hospital": "ASHRAE901_Hospital_STD2019_Denver.idf"}
WEATHER = "USA_CO_Golden-NREL.724666_TMY3.epw"  # EnergyPlus ships no Denver file of these examples; Golden is next to Denver
DAY, ZONE = dt.datetime(2026, 7, 15), dt.timezone(dt.timedelta(hours=-7))
PORTS = range(5121, 5200)
NOISE = {"dry_bulb_c": 0.05, "relative_humidity_pct": 0.5, "direct_w_m2": 2.0, "diffuse_w_m2": 1.0, "wind_speed_m_s": 0.05, "wind_direction_deg": 1.0}
ZONE_NOISE, SEED = 0.05, 7


def spread(ms: list[float]) -> dict[str, Any]:
    """Nearest rank, so that each figure is a time that was measured. With 30 samples p99 is the largest."""
    if not ms:
        return {"n": 0}
    v = sorted(ms)
    at = lambda q: round(v[max(0, math.ceil(q * len(v)) - 1)], 1)
    return {"n": len(v), "p50": at(0.5), "p95": at(0.95), "p99": at(0.99), "max": round(v[-1], 1)}


def folder_bytes(folder: Path) -> int:
    total = 0
    for path in folder.rglob("*"):
        try:
            total += path.stat().st_size if path.is_file() else 0
        except OSError:
            pass
    return total


class Server:
    def __init__(self, work: Path):
        self.work, self.data, self.scratch = work, work / "data", work / "temp"
        self.data.mkdir(parents=True, exist_ok=True)
        self.scratch.mkdir(exist_ok=True)
        self.process, self.peak, self._stop = None, 0.0, threading.Event()

    def start(self) -> float:
        for port in PORTS[1:]:
            with socket.socket() as s:
                try:
                    s.bind(("127.0.0.1", port))
                    break
                except OSError:
                    continue
        env = {k: v for k, v in os.environ.items() if not k.startswith("TWIN_")}
        env |= {"TWIN_DB": str(self.data / "runs.db"), "TWIN_MODEL_DB": str(self.data / "models.db"), "TWIN_ARCHIVE_DIR": str(self.data / "archive"),
                "TEMP": str(self.scratch), "TMP": str(self.scratch), "TMPDIR": str(self.scratch), "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        self.url = f"http://127.0.0.1:{port}"
        began = time.perf_counter()
        with (self.work / "server.log").open("ab") as log:
            self.process = subprocess.Popen([sys.executable, "-m", "uvicorn", "twin_server.api:create_app", "--factory", "--host", "127.0.0.1", "--port", str(port), "--no-access-log"],
                                            cwd=LAB, env=env, stdout=log, stderr=subprocess.STDOUT)
        while time.perf_counter() - began < 60:
            if self.process.poll() is not None:
                break
            try:
                with urllib.request.urlopen(f"{self.url}/health", timeout=5):
                    self._stop = threading.Event()
                    threading.Thread(target=self._watch, args=(self._stop, self.process.pid), daemon=True).start()
                    return time.perf_counter() - began
            except OSError:
                time.sleep(0.1)
        self.stop()
        raise SystemExit(f"the server did not start: {soak.tail(self.work / 'server.log')}")

    def _watch(self, stop: threading.Event, pid: int) -> None:
        while not stop.wait(0.2):
            self.peak = max(self.peak, soak.used(pid)["mb"])

    def memory(self) -> dict[str, Any]:
        now = soak.used(self.process.pid)
        self.peak = max(self.peak, now["mb"])
        return {"peak_mb": self.peak, "after_mb": now["mb"], "processes": now["processes"], "handles": now["handles"]}

    def stop(self) -> None:
        self._stop.set()
        if self.process is not None:
            soak.end_tree(self.process.pid)
            self.process.wait(20)
            self.process = None


class Meter:
    """Every request with its time, size and, when it was refused, the message."""

    def __init__(self, server: Server):
        self.server, self.routes = server, {}

    def call(self, route: str | None, method: str, path: str, body: Any = None, cold: bool = False, timeout: float = 900) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.server.url + path, data, {"Content-Type": "application/json"}, method=method)
        began = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=timeout) as answer:
                status, raw, kind = answer.status, answer.read(), answer.headers.get("Content-Type", "")
        except urllib.error.HTTPError as exc:
            status, raw, kind = exc.code, exc.read(), "application/json"
        except OSError as exc:
            status, raw, kind = 0, str(exc).encode(), ""
        ms = (time.perf_counter() - began) * 1000
        doc = raw.decode("utf-8", "replace")
        if "json" in kind:
            try:
                doc = json.loads(doc)
            except ValueError:
                pass
        if route:
            entry = self.routes.setdefault(route, {"cold": [], "warm": [], "bytes": 0, "status": {}, "refusal": None})
            entry["cold" if cold else "warm"].append(ms)
            entry["bytes"] = max(entry["bytes"], len(raw))
            entry["status"][str(status)] = entry["status"].get(str(status), 0) + 1
            if not 200 <= status < 300 and entry["refusal"] is None:
                entry["refusal"] = f"{status}: {json.dumps(doc) if isinstance(doc, dict) else doc}"[:600]
        return status, doc

    def table(self) -> dict[str, Any]:
        return {r: {"cold": spread(e["cold"]), "warm": spread(e["warm"]), "bytes": e["bytes"], "status": e["status"], "refusal": e["refusal"]} for r, e in self.routes.items()}


def recording(adapter: Any, text: str, epw: bytes, zones: list[str], minutes: int = 1439) -> tuple[dict, list[dict], dict]:
    """One day of the model itself under made weather, with small noise on every value. Everything in it is synthetic."""
    import synthetic
    from adapter_contract import RunConfig
    from twin_server import forecast, model

    began = time.perf_counter()
    start = (DAY + dt.timedelta(minutes=1)).replace(tzinfo=ZONE)
    weather = synthetic.make_weather(SEED, start, minutes, 14.0, 31.0)
    table = forecast.point_table(text, adapter.root)
    files = {"model.idf": text.encode(), "effective.idf": model.live_idf(text, start.date()).encode(), "weather.epw": forecast.made_weather(epw, weather[0]), "points.json": json.dumps(table).encode()}
    state = adapter.start(RunConfig("scale", "synthetic", adapter.engine, adapter.engine_version, 60, config={"start_at": start.strftime("%m-%dT%H:%M")}, artifacts=files))
    started = time.perf_counter() - began
    try:
        states = [dict(adapter.read_points(state))]
        for i in range(1, minutes):
            states.append(dict(adapter.advance(state, 60, {f"weather.{k}": v for k, v in weather[i].items()}).points))
        missing = sorted(state.data.get("missing", ()))
    finally:
        adapter.stop(state)
    present = [z for z in zones if z not in missing and states[-1].get(z) is not None]
    units = {d: forecast.DRIVERS[d][1] for d in forecast.DRIVERS}
    header = {"format": "twin-telemetry/v1", "origin": "synthetic", "title": "Made from a run of the model with small noise", "tz": "America/Denver",
              "occupied": {"from": "07:00", "to": "19:00", "days": [0, 1, 2, 3, 4], "tz": "America/Denver"},
              "points": [{"point": d, "kind": "observation", "twin": f"weather.{d}", "unit": u} for d, u in units.items()] + [{"point": z, "kind": "observation", "twin": z, "unit": "degC"} for z in present]}
    rng, rows = random.Random(SEED), []

    def row(point: str, t: dt.datetime, value: float) -> None:
        rows.append({"point": point, "event": t.isoformat(), "receipt": (t + dt.timedelta(seconds=round(rng.uniform(1, 8), 1))).isoformat(), "value": round(value, 2)})

    for i in range(-10, len(states)):  # the weather station was on before the building was
        t = start + dt.timedelta(minutes=i)
        for d, value in weather[max(i, 0)].items():
            noisy = value + rng.gauss(0, NOISE[d])
            row(d, t, noisy if d == "dry_bulb_c" else max(noisy, 0.0))
        for z in present if i >= 0 else ():
            row(z, t, states[i][z] + rng.gauss(0, ZONE_NOISE))
    return header, rows, {"engine_start_s": round(started, 1), "made_s": round(time.perf_counter() - began, 1), "engine_missing": missing, "zones_recorded": len(present), "readings": len(rows)}


def trace_text(header: Mapping, rows: list[Mapping], title: str) -> str:
    return "\n".join(json.dumps(x, separators=(",", ":")) for x in ({**header, "title": title}, *rows)) + "\n"


def step_bytes(runs_db: Path, forecast_id: str) -> dict[str, Any]:
    db = sqlite3.connect(runs_db.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    try:
        n, size = db.execute("SELECT COUNT(*), SUM(LENGTH(doc)) FROM forecast_steps WHERE forecast_id = ?", (forecast_id,)).fetchone()
        trace = db.execute("SELECT LENGTH(body) + LENGTH(doc) FROM traces LIMIT 1").fetchone()[0]
    finally:
        db.close()
    return {"steps": n, "bytes_per_step": round(size / n), "stored_trace_bytes": trace}


def forecast_doc_bytes(runs_db: Path) -> int | None:
    """What one forecast takes besides its minutes: its stored description, which holds the graph of the building."""
    db = sqlite3.connect(runs_db.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    try:
        value = db.execute("SELECT AVG(LENGTH(doc)) FROM forecasts").fetchone()[0]
    finally:
        db.close()
    return None if value is None else round(value)


def live_run(meter: Meter, graph: Mapping, n: int, result: dict) -> None:
    """A run of the active model: its start, n steps of one minute, and the reads that go with it."""
    call = meter.call
    status, doc = call("POST /api/runs", "POST", "/api/runs", {"clock_mode": "external", "duration_s": 7200, "config": {"start_at": "07-15T12:00"}}, cold=True)
    if status != 202:
        return
    run, began = doc["run_id"], time.perf_counter()
    while doc.get("status") in ("created", "queued", "starting") and time.perf_counter() - began < 600:
        time.sleep(0.5)
        doc = call(None, "GET", f"/api/runs/{run}")[1]
    result["run"] = {"status": doc.get("status"), "error": doc.get("error_text"), "start_s": round(time.perf_counter() - began, 1)}
    if result["run"]["status"] != "ready":
        return
    for i in range(n):
        began = time.perf_counter()
        status, doc = call("POST /api/runs/{id}/advance", "POST", f"/api/runs/{run}/advance", {"steps": 1})
        if status != 202:
            break
        while call(None, "GET", f"/api/runs/{run}")[1].get("step_index", i + 1) <= i and time.perf_counter() - began < 60:
            time.sleep(0.01)
        meter.routes.setdefault("one run step, request to stored", {"cold": [], "warm": [], "bytes": 0, "status": {}, "refusal": None})["warm"].append((time.perf_counter() - began) * 1000)
    ids = [z["id"] for z in graph["zones"]] + [e["id"] for e in graph["equipment"]]
    for path in ("", "/points", "/values", "/airside", "/control"):
        for _ in range(n):
            call(f"GET /api/runs/{{id}}{path}", "GET", f"/api/runs/{run}{path}")
    for i in range(n):
        call("GET /api/runs/{id}/equipment/{equipment_id}", "GET", f"/api/runs/{run}/equipment/{urllib.parse.quote(ids[i * len(ids) // n], safe='')}")
    call("POST /api/runs/{id}/stop", "POST", f"/api/runs/{run}/stop")


def only_live(name: str, root: Path, out: Path, n: int, say: Any) -> dict[str, Any]:
    """Import, publish and the live run of one building, without the other measurements."""
    text = (root / "ExampleFiles" / BUILDINGS[name]).read_bytes().decode("utf-8", "replace")
    server = Server(out / name)
    meter = Meter(server)
    result: dict[str, Any] = {"file": BUILDINGS[name], "notes": [], "memory": {}, "disk": {}}
    server.start()
    try:
        status, doc = meter.call(None, "POST", "/api/model/imports", {"kind": "fresh", "title": name, "model": {"name": BUILDINGS[name], "text": text},
                                                                      "weather": {"name": WEATHER, "text": (root / "WeatherData" / WEATHER).read_bytes().decode("latin-1")}})
        status, doc = meter.call(None, "POST", f"/api/model/imports/{doc['id']}/candidate")
        status, doc = meter.call(None, "POST", f"/api/model/candidates/{doc['id']}/publish")
        if status != 200:
            result["notes"].append(f"publish refused: {doc}"[:600])
            return result
        graph = meter.call(None, "GET", "/api/model/graph")[1]
        say(f"{name}: published")
        server.peak = 0.0
        live_run(meter, graph, n, result)
        result["memory"]["live run (server started for it)"] = server.memory()
        result["disk"]["live run (server started for it)"] = folder_bytes(server.data)
    finally:
        result["routes"] = meter.table()
        server.stop()
        (out / f"{name}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    say(f"{name}: {result.get('run')}")
    return result


def measure(name: str, root: Path, out: Path, n: int, checks: int, cold_starts: int, say: Any) -> dict[str, Any]:
    from twin_server import forecast
    from twin_server.eplus_adapter import EnergyPlusAdapter

    raw = (root / "ExampleFiles" / BUILDINGS[name]).read_bytes()
    text = raw.decode("utf-8", "replace")
    epw = (root / "WeatherData" / WEATHER).read_bytes()
    server = Server(out / name)
    meter = Meter(server)
    call = meter.call
    result: dict[str, Any] = {"file": BUILDINGS[name], "weather": WEATHER, "idf_bytes": len(raw), "notes": [], "memory": {}, "disk": {}}
    result["server_start_s"] = round(server.start(), 1)
    cpu = soak.cpu_times()

    def phase(label: str) -> None:
        result["memory"][label] = server.memory()
        server.peak = 0.0
        result["disk"][label] = folder_bytes(server.data)
        result["routes"] = meter.table()
        (out / f"{name}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
        say(f"{name}: {label} done, server {result['memory'][label]['after_mb']} MB (peak {result['memory'][label]['peak_mb']}), stores {result['disk'][label] // 1000000} MB")

    def reads(routes: list[tuple[str, str]], times: int = n) -> None:
        for label, path in routes:
            for _ in range(times):
                call(label, "GET", path)

    try:
        phase("empty server")
        imports = []
        for i in range(n):
            status, doc = call("POST /api/model/imports", "POST", "/api/model/imports",
                               {"kind": "fresh", "title": f"{name} {i}", "model": {"name": BUILDINGS[name], "text": text}, "weather": {"name": WEATHER, "text": epw.decode("latin-1")}}, cold=i == 0)
            if status != 201:
                result["notes"].append(f"import refused: {doc}")
                return result
            imports.append(doc)
        first = imports[0]
        result["import"] = {k: first.get(k) for k in ("readiness", "errors", "warnings", "format", "changes")} | {"findings": [f"{f['severity']}: {f['message']}"[:200] for f in first["findings"][:8]]}
        result["disk"]["per_import"] = (folder_bytes(server.data) - result["disk"]["empty server"]) // n
        reads([("GET /api/model/imports", "/api/model/imports"), ("GET /api/model/imports/{id}", f"/api/model/imports/{first['id']}"),
               ("GET /api/model/imports/{id}/files/{name}", f"/api/model/imports/{first['id']}/files/{urllib.parse.quote(BUILDINGS[name])}")])
        candidates = []
        for i in range(n):
            status, doc = call("POST /api/model/imports/{id}/candidate", "POST", f"/api/model/imports/{first['id']}/candidate", cold=i == 0)
            if status == 201:
                candidates.append(doc["id"])
        if not candidates:
            return result
        chosen = candidates[0]
        reads([("GET /api/model/candidates", "/api/model/candidates"), ("GET /api/model/candidates/{id}/idf", f"/api/model/candidates/{chosen}/idf")])
        for spare in candidates[1:]:
            call("DELETE /api/model/candidates/{id}", "DELETE", f"/api/model/candidates/{spare}")
        for spare in imports[1:]:
            call("DELETE /api/model/imports/{id}", "DELETE", f"/api/model/imports/{spare['id']}")
        phase("import and candidate")
        for _ in range(n):
            call("POST /api/model/check (simulate false)", "POST", "/api/model/check", {"idf": text, "simulate": False})
        phase("static check")
        report = None
        for i in range(checks):
            status, report = call("POST /api/model/candidates/{id}/check", "POST", f"/api/model/candidates/{chosen}/check", cold=i == 0)
        if isinstance(report, dict) and "readiness" in report:
            result["check"] = {k: report[k] for k in ("readiness", "errors", "warnings")} | {
                "first_errors": [f["message"][:400] for f in report["findings"] if f["severity"] == "error"][:4],
                "cases": [{k: c[k] for k in ("name", "ok", "minutes", "error")} | {"missing_points": len(c["missing_points"])} for c in report["simulation"] or []]}
        phase("simulated check")
        status, published = call("POST /api/model/candidates/{id}/publish", "POST", f"/api/model/candidates/{chosen}/publish", cold=True)
        version = "active" if status == 200 else f"candidate:{chosen}"
        result["published"] = status == 200
        if status == 200:
            _, history = call("GET /api/model/history", "GET", "/api/model/history")
            mine = call(None, "GET", "/api/model/identity")[1]["version_id"]
            for _ in range(n):
                call("POST /api/model/revert (to the house)", "POST", "/api/model/revert", {"version_id": "baseline"})
                call("POST /api/model/revert (to this building, stored check)", "POST", "/api/model/revert", {"version_id": mine})
        phase("publish and revert")
        query = f"version={urllib.parse.quote(version)}"
        model_reads = [("GET /api/model/geometry", f"/api/model/geometry?{query}"), ("GET /api/model/graph", f"/api/model/graph?{query}"),
                       ("GET /api/model/identity", f"/api/model/identity?{query}"), ("GET /api/model/score", f"/api/model/score?{query}"),
                       ("GET /api/model/report", f"/api/model/report?{query}"), ("GET /api/model/export", f"/api/model/export?{query}"),
                       ("GET /api/model/history", "/api/model/history"), ("GET /api/model/idf", "/api/model/idf"), ("GET /api/model/compare", "/api/model/compare"),
                       ("GET /api/model/physics", f"/api/model/physics?{query}")]
        reads(model_reads)
        geometry = call(None, "GET", model_reads[0][1])[1]
        graph = call(None, "GET", model_reads[1][1])[1]
        identity = call(None, "GET", model_reads[2][1])[1]
        result["building"] = {"zones": len(graph["zones"]), "equipment": len(graph["equipment"]), "points": len(graph["points"]), "connections": len(graph["connections"]),
                              "geometry_keys": {k: len(v) for k, v in geometry.items() if isinstance(v, list)}, "drawing": identity.get("drawing")}
        phase("geometry and graph")

        adapter = EnergyPlusAdapter(root)
        zones = [p["name"] for z in graph["zones"] for p in graph["points"] if p["object"] == z["id"] and p["name"].endswith(".temp_c")]
        say(f"{name}: making the recording ({len(zones)} zone temperatures)")
        header, rows, result["recording"] = recording(adapter, text, epw, zones)
        traces = []
        for i in range(n):
            body = trace_text(header, rows, f"{name} synthetic {i}")
            result["recording"]["bytes"] = len(body)
            status, doc = call("POST /api/traces", "POST", "/api/traces", {"text": body, "name": f"{name} {i}"}, cold=i == 0)
            if status != 201:
                result["notes"].append(f"trace refused: {doc}")
                return result
            traces.append(doc["trace_id"])
        status, doc = call("POST /api/traces (two days in one recording)", "POST", "/api/traces", {"text": trace_text(header, rows * 2, "two days"), "name": "two days"}, cold=True)
        result["two_day_trace"] = {"status": status, "answer": json.dumps(doc)[:300]}
        trace = traces[0]
        _, bound = call(None, "GET", f"/api/traces/{trace}?{query}")
        result["recording"]["bound"] = {s: sum(b["status"] == s for b in bound["bindings"]) for s in {b["status"] for b in bound["bindings"]}}
        reads([("GET /api/traces", "/api/traces"), ("GET /api/traces/{id}", f"/api/traces/{trace}?{query}")])
        phase("traces")

        def body_for(hour: int, intervals: int = 120) -> dict:
            first_issue = DAY.replace(hour=hour, tzinfo=ZONE)
            return {"trace_id": trace, "version": version, "title": f"{name} from {hour:02d}:00", "first_issue_at": first_issue.isoformat(),
                    "lead_in_minutes": min(720, hour * 60), "intervals": intervals}

        def finished(hour: int, cold: bool) -> dict | None:
            began = time.perf_counter()
            status, doc = call("POST /api/forecasts", "POST", "/api/forecasts", body_for(hour), cold=cold)
            if status != 202:
                result["notes"].append(f"forecast refused: {doc}")
                return None
            while doc.get("state") in ("queued", "running"):
                time.sleep(1)
                status, doc = call("GET /api/forecasts/{id} (while it runs)", "GET", f"/api/forecasts/{doc['forecast_id']}")
                if status != 200:
                    result["notes"].append(f"forecast could not be read: {doc}")
                    return None
            doc["end_to_end_s"] = round(time.perf_counter() - began, 1)
            return doc

        done = [finished(h, h == 12) for h in (12, 9, 15)]
        main = done[0]
        if main:
            r = main["result"] or {}
            result["forecast"] = {"state": main["state"], "error": main["error"], "end_to_end_s": [d and d["end_to_end_s"] for d in done], "targets": len(main["targets"]),
                                  "intervals": main["config"]["intervals"], "lead_in": main["config"]["lead_in_minutes"],
                                  **{k: r.get(k) for k in ("steps", "issued", "withheld", "wall_s", "step_ms")}, "engine_missing": len(r.get("engine_missing", []))}
        phase("forecasts")
        if main and main["state"] == "done":
            fid = main["forecast_id"]
            result["storage"] = step_bytes(server.data / "runs.db", fid)
            targets, ids = main["targets"], [z["id"] for z in graph["zones"]] + [e["id"] for e in graph["equipment"]]
            fixed = [("GET /api/forecasts", "/api/forecasts"), ("GET /api/forecasts/{id}", f"/api/forecasts/{fid}"), ("GET /api/forecasts/{id}/graph", f"/api/forecasts/{fid}/graph"),
                     ("GET /api/forecasts/{id}/commands", f"/api/forecasts/{fid}/commands")]
            reads(fixed)
            for i in range(n):
                call("GET /api/forecasts/{id}/series", "GET", f"/api/forecasts/{fid}/series?point={urllib.parse.quote(targets[i % len(targets)])}")
                call("GET /api/forecasts/{id}/steps/{k}", "GET", f"/api/forecasts/{fid}/steps/{720 + i * 3}")
                call("GET /api/forecasts/{id}/equipment/{equipment_id}", "GET", f"/api/forecasts/{fid}/equipment/{urllib.parse.quote(ids[i * len(ids) // n], safe='')}")
            phase("series and drill-down")
            judged, reference = [f"/api/forecasts/{fid}/events", f"/api/forecasts/{fid}/diagnosis"], None
            if all(d and d["state"] == "done" for d in done[1:]):
                wanted = {"title": "two made periods", "forecast_ids": [d["forecast_id"] for d in done[1:]], "checked_by_note": "synthetic run of the model itself, no fault was added"}
                for i in range(n):
                    status, doc = call("POST /api/diagnosis/references", "POST", "/api/diagnosis/references", wanted, cold=i == 0)
                    if status != 201:
                        break
                    reference = doc["reference_id"]
            if reference:
                reads([("GET /api/diagnosis/references", "/api/diagnosis/references"), ("GET /api/diagnosis/references/{id}", f"/api/diagnosis/references/{reference}")])
                for label, path in (("GET /api/forecasts/{id}/events", judged[0]), ("GET /api/forecasts/{id}/diagnosis", judged[1])):
                    for i in range(n + 1):
                        status, doc = call(label, "GET", f"{path}?reference={reference}", cold=i == 0)
                    if status == 200 and "events" in doc:
                        result["events"] = {"count": len(doc["events"]), "more": bool(doc["next_cursor"])}
            phase("events and diagnosis")
        for i in range(n):
            status, doc = call("POST /api/forecasts (then cancelled)", "POST", "/api/forecasts", body_for(12))
            if status != 202:
                break
            call("DELETE /api/forecasts/{id}", "DELETE", f"/api/forecasts/{doc['forecast_id']}")
        result["forecast_doc_bytes"] = forecast_doc_bytes(server.data / "runs.db")
        phase("start and cancel")

        if result["published"]:
            live_run(meter, graph, n, result)
        phase("live run")

        cold = list(model_reads) + [("GET /api/traces/{id}", f"/api/traces/{trace}?{query}")]
        if main and main["state"] == "done":
            cold += fixed + [("GET /api/forecasts/{id}/series", f"/api/forecasts/{fid}/series?point={urllib.parse.quote(targets[0])}"),
                             ("GET /api/forecasts/{id}/equipment/{equipment_id}", f"/api/forecasts/{fid}/equipment/{urllib.parse.quote(ids[0], safe='')}")]
            if reference:
                cold += [("GET /api/forecasts/{id}/events", f"/api/forecasts/{fid}/events?reference={reference}"), ("GET /api/forecasts/{id}/diagnosis", f"/api/forecasts/{fid}/diagnosis?reference={reference}")]
        starts = []
        for _ in range(cold_starts):
            server.stop()
            starts.append(round(server.start(), 1))
            for label, path in cold:
                call(label, "GET", path, cold=True)
        result["restart_s"] = starts
        phase("cold reads after restarts")
        result["files_after"] = {p.name: p.stat().st_size for p in server.data.glob("*") if p.is_file()}
        log = soak.tail(server.work / "server.log")
        if "Traceback" in log:
            result["notes"].append("the server log has a traceback: " + log[-800:])
    finally:
        result["routes"] = meter.table()
        result["cpu_percent_whole_computer"] = soak.busy_percent(cpu, soak.cpu_times())
        server.stop()
        (out / f"{name}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    return result


def report(results: Mapping[str, Any], machine: str) -> str:
    out = ["# Large buildings through the service", "", "Written by `large_models.py`. **The recordings are synthetic**: each is one day of the model itself with small noise, so the forecast errors are not shown here and would say nothing.", "", machine, ""]
    for name, r in results.items():
        out += [f"## {name}: {r['file']}", ""]
        for key in ("idf_bytes", "weather", "import", "check", "published", "building", "recording", "two_day_trace", "forecast", "events", "run", "storage", "forecast_doc_bytes", "server_start_s", "restart_s", "cpu_percent_whole_computer", "notes"):
            if key in r:
                out.append(f"- {key}: {json.dumps(r[key])}")
        out += ["", "Times in ms. Cold is the first request after a server start (or the very first write); warm is every later one.", "",
                "| Route | warm n | p50 | p95 | p99 | largest | cold n | cold p50 | cold largest | answer bytes | status |", "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
        for route, e in r.get("routes", {}).items():
            w, c = e["warm"], e["cold"]
            get = lambda d, k: d.get(k, "-")
            out.append(f"| {route} | {w['n']} | {get(w, 'p50')} | {get(w, 'p95')} | {get(w, 'p99')} | {get(w, 'max')} | {c['n']} | {get(c, 'p50')} | {get(c, 'max')} | {e['bytes']} | {', '.join(f'{k} x{v}' for k, v in e['status'].items())} |")
        if refused := {k: e["refusal"] for k, e in r.get("routes", {}).items() if e["refusal"]}:
            out += ["", "Refused or failed, first message of each:", ""] + [f"- `{k}`: {v}" for k, v in refused.items()]
        out += ["", "| After | Server and engines, MB | Peak MB in that part | Processes | Handles | Stores on disk, MB |", "| --- | ---: | ---: | ---: | ---: | ---: |"]
        out += [f"| {label} | {m['after_mb']} | {m['peak_mb']} | {m['processes']} | {m['handles']} | {round(r['disk'][label] / 1e6, 1)} |" for label, m in r["memory"].items()]
        out += ["", f"Disk per import {r['disk'].get('per_import')} bytes, a forecast takes {r.get('forecast_doc_bytes')} bytes besides its minutes.", ""]
        f, s = r.get("forecast"), r.get("storage")
        if f and f.get("step_ms"):
            per = 1000 * f["wall_s"] / f["steps"]
            out += [f"**Time per predicted minute.** {f['wall_s']} s for {f['steps']} simulated minutes ({f['lead_in']} lead-in, {f['intervals']} predicted), engine start included: {per:.1f} ms a minute. "
                    f"One step alone: p50 {f['step_ms']['p50']}, p99 {f['step_ms']['p99']}, largest {f['step_ms']['max']} ms. "
                    f"A minute's work fits in a minute {60000 / max(f['step_ms']['max'], 0.001):.0f} times over at the largest step. From the request to the finished forecast: {f['end_to_end_s'][0]} s.", ""]
        if s:
            day = s["bytes_per_step"] * 1440 + s["stored_trace_bytes"]
            out += [f"**Disk per day, extrapolated.** Basis: one forecast that runs all day, {s['bytes_per_step']} compressed bytes a minute (measured over {s['steps']} stored minutes) times 1440, "
                    f"plus one stored day of recording ({s['stored_trace_bytes']} bytes): {day / 1e6:.1f} MB a day before database overhead. The limit of 2000 MB for traces and forecasts is then reached after about {2000e6 / day:.0f} days.", ""]
    return "\n".join(out) + "\n"


def machine() -> str:
    return f"Machine: {platform.system()} {platform.release()}, {os.cpu_count()} logical processors, Python {platform.python_version()}. Other work ran on it; the CPU share of the whole computer during each building is given."


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--buildings", default="office,hospital")
    ap.add_argument("--n", type=int, default=30, help="warm requests per route")
    ap.add_argument("--simulate-checks", type=int, default=3, help="checks with a simulation; each takes a minute or more")
    ap.add_argument("--cold-starts", type=int, default=5)
    ap.add_argument("--only-live", action="store_true", help="only import, publish and the live run")
    ap.add_argument("--write", type=Path)
    a = ap.parse_args()
    root = Path(os.environ.get("ENERGYPLUS_DIR", "/opt/energyplus"))
    out = soak.fresh(a.work)
    results = {}
    began = time.perf_counter()
    say = lambda text: print(f"[{time.perf_counter() - began:7.0f} s] {text}", flush=True)
    for name in a.buildings.split(","):
        try:
            results[name] = only_live(name, root, out, a.n, say) if a.only_live else measure(name, root, out, a.n, a.simulate_checks, a.cold_starts, say)
        except Exception:
            import traceback
            traceback.print_exc()
            if (out / f"{name}.json").is_file():
                results[name] = json.loads((out / f"{name}.json").read_text(encoding="utf-8"))
                results[name].setdefault("notes", []).append("the tool stopped here: " + traceback.format_exc()[-500:])
    text = report(results, machine())
    (a.write or out / "results.md").write_text(text, encoding="utf-8", newline="\n")
    say("written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
