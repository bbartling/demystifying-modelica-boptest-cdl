"""Two small apps for one or more twin servers. Python standard library only.

Office (port 5200): dial the model in, compare it with a year of bills, link a building, keep it in tune. Site (port 5300): the building in 3D and its
system, with sensor readings beside the model once a building is linked.

    SIMPLE_BUILDINGS='[{"id": "house", "name": "House", "twin": "http://127.0.0.1:5010", "advanced": "http://127.0.0.1:5010/viewer/"}]' python serve.py [office port] [site port]

A day of the year is simulated once on the twin server, read every ten minutes and kept in SIMPLE_CACHE, so the page plays it at once. It starts runs on
the twin server and changes nothing else there: no model, no setpoint, no equipment. "practice": true in SIMPLE_BUILDINGS allows a practice link, which
sends made readings to the twin server. They are called practice wherever they are shown. Bills typed in here stay in SIMPLE_CACHE.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import math
import mimetypes
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIST = Path(os.environ.get("SIMPLE_DIST") or HERE.parent / "dist-simple")
CACHE = Path(os.environ.get("SIMPLE_CACHE") or HERE / ".cache")
BUILDINGS = {b["id"]: b for b in json.loads(os.environ.get("SIMPLE_BUILDINGS") or '[{"id": "house", "name": "House", "twin": "http://127.0.0.1:5010"}]')}
SEASONS = {"winter": "01-14", "summer": "07-14"}  # a day earlier: the first day lets the building settle and is not shown
STEP_MIN = 10
FORMAT = "simple-day/v1"
jobs: dict[tuple[str, str], dict] = {}
lock = threading.Lock()


def ask(building: str, path: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BUILDINGS[building]["twin"] + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def objects(text: str) -> dict[str, list[list[str]]]:
    """The objects of an IDF by class, each a list of its fields, the name first."""
    out: dict[str, list[list[str]]] = {}
    for item in re.sub(r"!.*", "", text).split(";"):
        kind, *fields = [f.strip() for f in item.split(",")]
        out.setdefault(kind.lower(), []).append(fields)
    return out


def number(fields: list[str], i: int) -> float | None:
    try:
        return float(fields[i])
    except (IndexError, ValueError):
        return None


def anatomy(building: str) -> dict:
    """What every zone is made of, and how its heat is calculated: from the model text, the geometry and the resolved physics settings."""
    with urllib.request.urlopen(BUILDINGS[building]["twin"] + "/api/model/idf", timeout=60) as r:
        idf = objects(r.read().decode("utf-8", "replace"))
    g, physics = ask(building, "/api/model/geometry"), ask(building, "/api/model/physics")
    layers: dict[str, dict] = {}
    for kind, thick, value in (("material", 2, lambda f: number(f, 2) / number(f, 3)), ("material:nomass", None, lambda f: number(f, 2)), ("material:airgap", None, lambda f: number(f, 1)),
                               ("material:infraredtransparent", None, None), ("windowmaterial:glazing", 3, None), ("windowmaterial:gas", 2, None), ("windowmaterial:blind", None, None),
                               ("windowmaterial:shade", None, None), ("windowmaterial:simpleglazingsystem", None, None)):
        for f in idf.get(kind, []):
            try:
                r_si = value(f) if value else None
            except (TypeError, ZeroDivisionError):
                r_si = None
            layers[f[0].upper()] = {"name": f[0], "mm": round(1000 * number(f, thick), 1) if thick and number(f, thick) else None, "r": r_si, "glass": kind.startswith("windowmaterial"),
                                    **({"u": number(f, 1), "shgc": number(f, 2)} if kind.endswith("simpleglazingsystem") else {})}
    made = {}
    for name, *names in idf.get("construction", []):
        own = [layers.get(n.upper(), {"name": n, "mm": None, "r": None, "glass": False}) for n in names if n]
        made[name.upper()] = {"name": name, "layers": own, "r": round(sum(x["r"] for x in own), 3) if own and all(x["r"] is not None for x in own) else None}
    zones: dict[str, dict] = {}
    for z in g["zones"]:
        zones[z["name"].upper()] = {"name": z["name"], "volume_m3": z.get("volume_m3"), "floor_m2": z.get("floor_area_m2"), "outside_m2": 0.0, "window_m2": 0.0, "windows": 0, "parts": {}, "own": {}}

    def put(zone: str, kind: str, construction: str, area: float) -> None:
        part = zones[zone]["parts"].setdefault((kind, construction.upper()), {"kind": kind, "construction": construction, "area_m2": 0.0, "count": 0})
        part["area_m2"], part["count"] = round(part["area_m2"] + area, 2), part["count"] + 1
    walls = {}
    for s in g["surfaces"]:
        zone, outside, kind = s["zone"].upper(), str(s.get("boundary")).lower() == "outdoors", s["type"].lower()
        if zone not in zones:
            continue
        name = {"wall": "Outside wall" if outside else "Inside wall", "roof": "Roof", "ceiling": "Ceiling", "floor": "Floor"}.get(kind, s["type"])
        name = "Ceiling" if name == "Roof" and not outside else name
        put(zone, name, s.get("construction") or "", s.get("net_area_m2") or s.get("area_m2") or 0)
        if outside and kind == "wall":
            walls[s["name"].upper()] = zone
            zones[zone]["outside_m2"] += s.get("area_m2") or 0
    for w in g["fenestration"]:
        zone, many = w["zone"].upper(), w.get("multiplier") or 1
        if zone not in zones:
            continue
        door = w["type"].lower() == "door"
        put(zone, "Door" if door else "Window", w.get("construction") or "", (w.get("area_m2") or 0) * many)
        if not door:
            zones[zone]["windows"] += int(many)
            if w["parent"].upper() in walls:  # skylights are windows, but no part of a wall
                zones[zone]["window_m2"] += (w.get("area_m2") or 0) * many
    for f in idf.get("zone", []):
        own = zones.get(f[0].upper(), {}).get("own")
        if own is not None:
            own.update({k: v for k, v in (("inside_convection", f[10] if len(f) > 10 else ""), ("outside_convection", f[11] if len(f) > 11 else "")) if v})
    settings = {x["id"]: x for s in physics["sections"] for x in s["settings"]}
    pick = lambda name: str((settings.get(name) or {}).get("effective") or (settings.get(name) or {}).get("value") or "")
    out = []
    for z in zones.values():
        z["parts"] = sorted(z["parts"].values(), key=lambda p: ["Outside wall", "Window", "Door", "Roof", "Floor", "Ceiling", "Inside wall"].index(p["kind"]) if p["kind"] in ("Outside wall", "Window", "Door", "Roof", "Floor", "Ceiling", "Inside wall") else 9)
        z["glazing"] = round(z["window_m2"] / z["outside_m2"], 3) if z["outside_m2"] else None
        out.append(z)
    return {"zones": out, "constructions": made, "whole": {k: pick(k) for k in ("conduction", "inside_convection", "outside_convection", "zone_air", "solar", "timestep")}, "exceptions": len(physics.get("overrides") or [])}


# --- the building package: from the office to the site ----------------------------------------------
PACKAGE = "building-package/v1"
SAFE = re.compile(r"[a-z0-9-]{1,40}")


def package(building: str) -> dict:
    """All that the site needs to draw this building without the office: shape, system, two simulated days, and how well it was calibrated."""
    shape, days = model(building), {}
    for season in SEASONS:
        code, body, packed = day(building, season)
        if code != 200:
            raise Busy(season)
        days[season] = json.loads(gzip.decompress(body) if packed else body)
    shape.pop("advanced", None)
    c = calibration(building, shape["sha256"])
    return {"format": PACKAGE, "id": building, "name": shape["name"], "made": datetime.now(timezone.utc).isoformat(timespec="seconds"), "model_sha256": shape["sha256"],
            "calibration": {k: c.get(k) for k in ("nmbe", "cvrmse", "pass", "practice")}, "model": shape, "days": days}


class Busy(Exception):
    pass


def install(doc) -> str:
    """Take a package in on the site. Whatever is no whole package changes nothing."""
    try:
        ok = doc["format"] == PACKAGE and SAFE.fullmatch(doc["id"]) and isinstance(doc["name"], str) and doc["model"]["sha256"] == doc["model_sha256"] and doc["model"]["zones"] and doc["model"]["surfaces"] and all(doc["days"][s]["series"] for s in SEASONS)
    except (KeyError, TypeError):
        ok = False
    if not ok:
        raise ValueError("This is no building package")
    keep(f"package-{doc['id']}.json", doc)
    return doc["id"]


def model(building: str) -> dict:
    """Shape, rooms and air and water of the published model, without what the page does not draw."""
    g, flow, graph, config = (ask(building, p) for p in ("/api/model/geometry", "/api/model/flow", "/api/model/graph", "/api/config"))
    face = lambda s, *more: {k: s.get(k) for k in ("name", "type", "zone", "vertices", *more)}
    return {
        "id": building, "name": BUILDINGS[building]["name"], "advanced": BUILDINGS[building].get("advanced"), "sha256": g["sha256"],
        "place": {k: config["config"]["building"].get(k) for k in ("latitude", "longitude")}, "north": g.get("north_axis") or 0,
        "zones": [{**{k: z.get(k) for k in ("name", "floor", "floor_area_m2")}, "id": n["id"]} for z in g["zones"] for n in graph["zones"] if n["name"].upper() == z["name"].upper()],
        "surfaces": [face(s, "boundary", "boundary_object") for s in g["surfaces"]],
        "windows": [face(s, "parent") for s in g["fenestration"]],
        "shading": [{"vertices": s["vertices"]} for s in g["shading"]],
        "networks": [{k: n[k] for k in ("id", "name", "medium", "parts", "links")} for n in flow["networks"]],
        "alone": flow["alone"],
    }


def file_of(building: str, season: str, sha: str) -> Path:
    twin = hashlib.sha256(BUILDINGS[building]["twin"].encode()).hexdigest()[:8]
    return CACHE / f"{building}-{twin}-{season}-{sha[:16]}.json.gz"


def simulate(building: str, season: str, sha: str, job: dict) -> None:
    try:
        run = ask(building, "/api/runs", {"clock_mode": "batch", "duration_s": 2 * 86400, "step_seconds": 60, "config": {"start_at": SEASONS[season]}})["run_id"]
        while True:
            now = ask(building, f"/api/runs/{run}")
            job["progress"] = round(0.9 * (now.get("progress_pct") or 0))
            if now.get("finished") or now["status"] in ("stopped", "failed"):
                break
            time.sleep(1)
        if (now.get("progress_pct") or 0) < 100:
            raise RuntimeError(str(now.get("error") or f"the run ended as {now['status']}"))
        end = datetime.fromisoformat(now["model_time"]).replace(hour=0, minute=0)
        count = 1440 // STEP_MIN + 1

        def frame(i: int) -> dict:
            at = urllib.parse.quote((end - timedelta(days=1) + timedelta(minutes=i * STEP_MIN)).isoformat())
            return {v["point_name"]: v["value"] for v in ask(building, f"/api/runs/{run}/values?source=engine&limit=10000&from={at}&to={at}")}
        with ThreadPoolExecutor(4) as pool:
            frames = []
            for i, one in enumerate(pool.map(frame, range(count))):
                frames.append(one)
                job["progress"] = 90 + round(10 * i / count)
        names = sorted({n for f in frames for n in f})
        series = {n: [round(v, 2 if abs(v) >= 1 else 4) if isinstance(v := f.get(n), (int, float)) else None for f in frames] for n in names}
        out = {"format": FORMAT, "season": season, "date": (end - timedelta(days=1)).date().isoformat(), "step_min": STEP_MIN,
               "series": {n: s for n, s in series.items() if any(x is not None for x in s)}}
        CACHE.mkdir(parents=True, exist_ok=True)
        path = file_of(building, season, sha)
        part = path.with_suffix(".part")
        part.write_bytes(gzip.compress(json.dumps(out, separators=(",", ":")).encode()))
        part.replace(path)
        with lock:
            jobs.pop((building, season), None)
    except Exception as exc:  # the page says it, and the next request tries again
        job["error"] = f"{type(exc).__name__}: {exc}"[:300]


def day(building: str, season: str) -> tuple[int, bytes, bool]:
    sha = ask(building, "/api/model/identity")["sha256"]
    path = file_of(building, season, sha)
    if path.is_file():
        return 200, path.read_bytes(), True
    with lock:
        job = jobs.get((building, season))
        if job and job.get("error"):
            jobs.pop((building, season))
            return 502, json.dumps({"error": job["error"]}).encode(), False
        if not job:
            job = jobs[(building, season)] = {"progress": 0}
            threading.Thread(target=simulate, args=(building, season, sha, job), daemon=True).start()
    return 202, json.dumps({"progress": job["progress"]}).encode(), False


# --- the office: a year, the bills, the link -------------------------------------------------------
def stored(name: str):
    try:
        return json.loads((CACHE / name).read_text("utf-8"))
    except FileNotFoundError:
        return None


def keep(name: str, doc) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    part = CACHE / f"{name}.part"
    part.write_text(json.dumps(doc), "utf-8")
    part.replace(CACHE / name)


def score(bills: list[float], model_kwh: list[float]) -> dict:
    """NMBE and CV(RMSE) of twelve months as in ASHRAE Guideline 14, p = 1. Positive NMBE: the model is too low."""
    n, mean = len(bills), sum(bills) / len(bills)
    nmbe = 100 * sum(b - m for b, m in zip(bills, model_kwh)) / ((n - 1) * mean)
    cv = 100 * math.sqrt(sum((b - m) ** 2 for b, m in zip(bills, model_kwh)) / (n - 1)) / mean
    return {"nmbe": round(nmbe, 2), "cvrmse": round(cv, 2), "pass": abs(nmbe) <= 5 and cv <= 15}


def year(building: str, sha: str) -> dict:
    """Twelve months of the published model. The server simulates them once; the id of that work is kept."""
    name = f"{building}-year-{sha[:16]}.json"
    with lock:
        doc = stored(name)
        if doc and doc.get("model"):
            return doc
        if not doc:
            doc = {"id": ask(building, "/api/annual", {})["id"]}
            keep(name, doc)
    try:
        work = ask(building, f"/api/experiments/{doc['id']}")
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        work = {"state": "failed", "error": "the server no longer has this year"}
    if work["state"] in ("failed", "stopped", "cancelled"):
        (CACHE / name).unlink(missing_ok=True)
        return {"error": work.get("error") or "the year was not finished"}
    rows = (work.get("result") or {}).get("runs")
    if work["state"] not in ("finished", "done", "completed") or not rows:
        return {"working": True}
    doc = {"id": doc["id"], "model": rows[0]["monthly_kwh"]["electricity"]}
    keep(name, doc)
    return doc


def calibration(building: str, sha: str) -> dict:
    mine = stored(f"{building}-bills.json")
    if not mine:
        known = ask(building, "/api/calibration/guideline14")
        applies = (known.get("score_of_active") or {}).get("applies") and (known.get("monthly") or {}).get("scored")
        if applies:
            m = known["monthly"]
            return {"bills": [x["bill_kwh"] for x in known["months"]], "model": [x["model_kwh"] for x in known["months"]], "before": [x["baseline_kwh"] for x in known["months"]],
                    "nmbe": m["nmbe_pct"], "cvrmse": m["cvrmse_pct"], "pass": m["pass"], "practice": known["target"]["kind"] != "measured"}
    y = year(building, sha)
    if not y.get("model"):
        return {"bills": mine, **y}
    return {"bills": mine, "model": y["model"], "practice": False, **(score(mine, y["model"]) if mine else {})}


def live(building: str) -> dict:
    s = ask(building, "/api/live")
    practice = bool(stored(f"{building}-practice.json"))
    state = "off" if not s["on"] else "silent" if not s["connected"] else "warming" if s["state"] in ("starting", "waiting", "warming") else "live"
    return {"state": state, "practice": practice, "can_practice": bool(BUILDINGS[building].get("practice")), "text": s["text"], "age_s": s["clocks"]["last_reading_age_s"], "raw": s}


def project(building: str) -> dict:
    who, config, graph = (ask(building, p) for p in ("/api/model/identity", "/api/config", "/api/model/graph"))
    return {"id": building, "name": BUILDINGS[building]["name"], "advanced": BUILDINGS[building].get("advanced"), "site": BUILDINGS[building].get("site"), "rooms": len(graph["zones"]),
            "calibration": calibration(building, who["sha256"]), "live": live(building)}


# --- a practice link: made readings, never a real building ------------------------------------------
def practice_readings(series: dict, when: datetime) -> list[dict]:
    """The simulated winter day at this time of day, with the noise of a sensor and a room that is a little warmer than the model thinks."""
    here = when.astimezone(timezone(timedelta(hours=-6)))  # the standard time of the house in Chicago
    at = (here.hour * 60 + here.minute) / STEP_MIN
    i, f = int(at), at % 1
    value = lambda name: series[name][i] * (1 - f) + series[name][i + 1] * f
    return [{"point": p, "value": round(value(name) + off + random.gauss(0, 0.05), 2), "event": when.isoformat()} for p, name, off in (("zone_temp", "zone_temp_c", 0.3), ("outdoor_temp", "outdoor_temp_c", 0.0))]


def practise(building: str) -> None:
    """One reading a minute for as long as the practice link is on."""
    flag, data = f"{building}-practice.json", None
    while stored(flag):
        try:
            if data is None:
                code, body, _ = day(building, "winter")
                if code != 200:
                    time.sleep(3)
                    continue
                data = json.loads(gzip.decompress(body))["series"]
                if ask(building, "/api/live")["on"]:
                    continue  # this page was restarted, the link was not
                now = datetime.now(timezone.utc)
                past = [{**r, "receipt": r["event"]} for m in range(800, 0, -1) for r in practice_readings(data, now - timedelta(minutes=m))]
                ask(building, "/api/live/start", {"by": "practice link"})
                for i in range(0, len(past), 800):
                    ask(building, "/api/live/readings", {"readings": past[i:i + 800]})
                ask(building, "/api/live/start", {"by": "practice link"})  # again: walls and floor are warmed with the made half day that is there now
            ask(building, "/api/live/readings", {"readings": practice_readings(data, datetime.now(timezone.utc))})
        except Exception as exc:
            print(f"practice link of {building}: {exc} {exc.read().decode(errors='replace')[:300] if isinstance(exc, urllib.error.HTTPError) else ''}", flush=True)
        for _ in range(60):
            if not stored(flag):
                break
            time.sleep(1)
    ask(building, "/api/live/stop", {})


def practice(building: str, on: bool) -> None:
    flag = CACHE / f"{building}-practice.json"
    with lock:
        if on and not flag.exists():
            if ask(building, "/api/live")["on"]:
                raise ValueError("a building is linked already")
            keep(flag.name, {"since": datetime.now(timezone.utc).isoformat()})
            threading.Thread(target=practise, args=(building,), daemon=True).start()
        elif not on:
            flag.unlink(missing_ok=True)


class Page(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:
        pass

    def send(self, code: int, body: bytes, kind: str = "application/json", packed: bool = False, save: str = "") -> None:
        if not packed and len(body) > 2000 and "gzip" in self.headers.get("Accept-Encoding", ""):
            body, packed = gzip.compress(body, 5), True
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        if save:
            self.send_header("Content-Disposition", f'attachment; filename="{save}"')
        if packed:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        parts = [p for p in self.path.split("/") if p]
        try:
            origin = self.headers.get("Origin")
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json" or (origin and urllib.parse.urlsplit(origin).netloc != self.headers.get("Host")):
                return self.send(403, b'{"error":"only from this page"}')
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 64_000_000 if self.server.site else 20000)) or b"null")
            if parts == ["data", "package"] and self.server.site:
                return self.send(200, json.dumps({"id": install(body)}).encode())
            if len(parts) == 3 and parts[0] == "data" and parts[1] in BUILDINGS and not self.server.site:
                if parts[2] == "bills":
                    good = isinstance(body, list) and len(body) == 12 and all(type(x) in (int, float) and math.isfinite(x) and x >= 0 for x in body) and sum(body) > 0
                    if body is None:
                        (CACHE / f"{parts[1]}-bills.json").unlink(missing_ok=True)
                    elif not good:
                        return self.send(422, b'{"error":"Twelve numbers are needed, January to December"}')
                    else:
                        keep(f"{parts[1]}-bills.json", body)
                    return self.send(200, b"{}")
                if parts[2] == "practice" and BUILDINGS[parts[1]].get("practice"):
                    practice(parts[1], bool(body))
                    return self.send(200, b"{}")
            self.send(404, b'{"error":"not here"}')
        except ValueError as exc:
            self.send(422, json.dumps({"error": str(exc)[:300]}).encode())
        except Exception as exc:
            self.send(502, json.dumps({"error": str(exc)[:300]}).encode())

    def on_site(self, parts: list[str]) -> None:
        """The site draws what was loaded here. It asks the office only for readings."""
        if parts == ["buildings"]:
            docs = [json.loads(p.read_text("utf-8")) for p in sorted(CACHE.glob("package-*.json"))]
            return self.send(200, json.dumps([{"id": d["id"], "name": d["name"]} for d in docs]).encode())
        doc = stored(f"package-{parts[0]}.json") if parts and SAFE.fullmatch(parts[0]) else None
        if not doc:
            return self.send(404, b'{"error":"This building is not loaded here"}')
        if parts[1:] == ["model"]:
            return self.send(200, json.dumps({**doc["model"], "calibration": doc["calibration"]}).encode())
        if len(parts) == 3 and parts[1] == "day" and parts[2] in SEASONS:
            return self.send(200, json.dumps(doc["days"][parts[2]]).encode())
        if parts[0] in BUILDINGS and parts[1:] == ["live"]:
            now = live(parts[0])
            other = now["state"] != "off" and (now["raw"].get("model") or {}).get("sha256") != doc["model_sha256"]
            return self.send(200, json.dumps({**now, "state": "other"} if other else now).encode())
        if parts[0] in BUILDINGS and len(parts) == 3 and parts[1] == "trend":
            return self.send(200, json.dumps(ask(parts[0], "/api/live/trend?minutes=180&point=" + urllib.parse.quote(parts[2]))).encode())
        self.send(404, b'{"error":"not here"}')

    def do_GET(self) -> None:
        parts = [urllib.parse.unquote(p) for p in urllib.parse.urlsplit(self.path).path.split("/") if p]
        try:
            if parts[:1] == ["data"]:
                if self.server.site:
                    return self.on_site(parts[1:])
                if len(parts) == 3 and parts[1] in BUILDINGS and parts[2] == "anatomy":
                    return self.send(200, json.dumps(anatomy(parts[1])).encode())
                if len(parts) == 3 and parts[1] in BUILDINGS and parts[2] == "package":
                    try:
                        return self.send(200, json.dumps(package(parts[1]), separators=(",", ":")).encode(), save=f"{parts[1]}.building")
                    except Busy as exc:
                        return self.send(409, json.dumps({"error": f"The {exc} day is still being simulated"}).encode())
                if parts == ["data", "buildings"]:
                    return self.send(200, json.dumps([{k: b.get(k) for k in ("id", "name")} for b in BUILDINGS.values()]).encode())
                if len(parts) == 3 and parts[1] in BUILDINGS and parts[2] == "model":
                    return self.send(200, json.dumps(model(parts[1])).encode())
                if len(parts) == 3 and parts[1] in BUILDINGS and parts[2] in ("project", "live"):
                    return self.send(200, json.dumps({"project": project, "live": live}[parts[2]](parts[1])).encode())
                if len(parts) == 4 and parts[1] in BUILDINGS and parts[2] == "trend":
                    return self.send(200, json.dumps(ask(parts[1], "/api/live/trend?minutes=180&point=" + urllib.parse.quote(parts[3]))).encode())
                if len(parts) == 4 and parts[1] in BUILDINGS and parts[2] == "day" and parts[3] in SEASONS:
                    code, body, packed = day(parts[1], parts[3])
                    return self.send(code, body, packed=packed)
                return self.send(404, b'{"error":"not here"}')
            path = (DIST / "/".join(parts or [self.server.first_page])).resolve()
            if not path.is_relative_to(DIST.resolve()) or not path.is_file():
                return self.send(404, b"not here", "text/plain")
            self.send(200, path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        except BrokenPipeError:
            pass
        except Exception as exc:
            self.send(502, json.dumps({"error": f"{type(exc).__name__}: {exc}"[:300]}).encode())


if __name__ == "__main__":
    mimetypes.add_type("text/javascript", ".js")
    office, site = (int(sys.argv[i]) if len(sys.argv) > i else p for i, p in ((1, 5200), (2, 5300)))
    for name in BUILDINGS:
        if stored(f"{name}-practice.json"):
            threading.Thread(target=practise, args=(name,), daemon=True).start()
    for port, page in ((site, "index.html"), (office, "office.html")):
        server = ThreadingHTTPServer((os.environ.get("SIMPLE_HOST", "127.0.0.1"), port), Page)
        server.first_page, server.site = page, page == "index.html"
        print(f"http://127.0.0.1:{port} {page}", flush=True)
        threading.Thread(target=server.serve_forever).start()
