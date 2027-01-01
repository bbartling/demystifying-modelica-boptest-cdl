"""Two small apps for one or more twin servers. Python standard library only.

Office (port 5200): dial the model in, compare it with a year of bills, link a building, keep it in tune. Site (port 5300): the building in 3D and its
system, with sensor readings beside the model once a building is linked.

    SIMPLE_BUILDINGS='[{"id": "house", "name": "House", "twin": "http://127.0.0.1:5010", "advanced": "http://127.0.0.1:5010/viewer/"}]' python serve.py [office port] [site port]

A day of the year is simulated once on the twin server, read every ten minutes and kept in SIMPLE_CACHE, so the page plays it at once. It starts runs on
the twin server and changes nothing else there: no model, no equipment. A thermostat that is turned on the page simulates the day once more with that
setpoint; the twin server keeps such a run like any other. "practice": true in SIMPLE_BUILDINGS allows a practice link, which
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
from functools import lru_cache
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


def text_of(building: str, path: str) -> str:
    with urllib.request.urlopen(BUILDINGS[building]["twin"] + path, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def weather(building: str) -> dict:
    """The weather file of the published model, a day at a time: lowest and highest temperature in °C, and sun on level ground in kWh/m²."""
    lines = text_of(building, "/api/model/weather").splitlines()
    head, days = lines[0].split(","), {}
    for line in lines[8:]:
        f = line.split(",")
        if len(f) > 13:
            days.setdefault((int(f[1]), int(f[2])), []).append((float(f[6]), float(f[13]) if float(f[13]) < 9999 else 0.0))
    return {"place": ", ".join(x for x in head[1:4] if x and x != "-"), "source": head[4], "latitude": float(head[6]), "longitude": float(head[7]), "elevation_m": float(head[9]),
            "days": [{"month": m, "day": d, "low": min(t for t, _ in v), "high": max(t for t, _ in v), "sun": round(sum(g for _, g in v) / 1000, 2)} for (m, d), v in sorted(days.items())]}


def held(idf: dict) -> dict[str, tuple]:
    """Setpoints that never change, by zone. A schedule with hours in it is seen in the simulated day instead."""
    constant = {f[0].upper(): number(f, 2) for f in idf.get("schedule:constant", [])}
    dual = {f[0].upper(): (constant.get(f[1].upper()), constant.get(f[2].upper())) for f in idf.get("thermostatsetpoint:dualsetpoint", []) if len(f) > 2}
    return {f[1].upper(): dual[name.upper()] for f in idf.get("zonecontrol:thermostat", []) for name in f[3:] if name.upper() in dual}


def anatomy(building: str) -> dict:
    """What every zone is made of, and how its heat is calculated: from the model text, the geometry and the resolved physics settings."""
    idf = objects(text_of(building, "/api/model/idf"))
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


@lru_cache(32)
def weather_sha(building: str, token: str) -> str:
    """The weather file of one publication. Its token changes with every publication, so the file is read once."""
    with urllib.request.urlopen(BUILDINGS[building]["twin"] + "/api/model/weather", timeout=60) as r:
        return hashlib.sha256(r.read()).hexdigest()


def inputs_of(building: str) -> tuple[str, str]:
    """What every result here belongs to: the published model and its weather file, by their SHA-256."""
    who = ask(building, "/api/model/identity")
    return who["sha256"], weather_sha(building, who["token"])


def package(building: str) -> dict:
    """All that the site needs to draw this building without the office: shape, system, two simulated days, and how well it was calibrated."""
    who = inputs_of(building)
    shape, days = model(building), {}
    for season in SEASONS:
        code, body, packed = day(building, season)
        if code != 200:
            raise Busy(f"The {season} day is still being simulated")
        days[season] = json.loads(gzip.decompress(body) if packed else body)
    shape.pop("advanced", None)
    c, points = calibration(building, who), [b["id"] for b in point_list(building)["bindings"]]
    if shape["sha256"] != who[0] or any((d["model_sha256"], d["weather_sha256"]) != who for d in days.values()) or inputs_of(building) != who:
        raise Busy("The model or its weather file changed meanwhile. Download it again")
    return {"format": PACKAGE, "id": building, "name": shape["name"], "made": datetime.now(timezone.utc).isoformat(timespec="seconds"), "model_sha256": who[0], "weather_sha256": who[1], "points": points,
            "calibration": {k: c.get(k) for k in ("nmbe", "cvrmse", "pass", "practice", "basis")}, "model": shape, "days": days}


class Busy(Exception):
    pass


def install(doc) -> str:
    """Take a package in on the site. Whatever is no whole package changes nothing."""
    try:
        ok = doc["format"] == PACKAGE and SAFE.fullmatch(doc["id"]) and isinstance(doc["name"], str) and doc["model"]["sha256"] == doc["model_sha256"] and doc["model"]["zones"] and doc["model"]["surfaces"] and all(doc["days"][s]["series"] and doc["days"][s].get("model_sha256", doc["model_sha256"]) == doc["model_sha256"] for s in SEASONS)
    except (KeyError, TypeError):
        ok = False
    if not ok:
        raise ValueError("This is no building package")
    keep(f"package-{doc['id']}.json", doc)
    return doc["id"]


def model(building: str) -> dict:
    """Shape, rooms and air and water of the published model, without what the page does not draw."""
    g, flow, graph, config = (ask(building, p) for p in ("/api/model/geometry", "/api/model/flow", "/api/model/graph", "/api/config"))
    fixed = held(objects(text_of(building, "/api/model/idf")))
    face = lambda s, *more: {k: s.get(k) for k in ("name", "type", "zone", "vertices", *more)}
    return {
        "id": building, "name": BUILDINGS[building]["name"], "advanced": BUILDINGS[building].get("advanced"), "sha256": g["sha256"],
        "place": {k: config["config"]["building"].get(k) for k in ("latitude", "longitude")}, "north": g.get("north_axis") or 0,
        "zones": [{**{k: z.get(k) for k in ("name", "floor", "floor_area_m2")}, "id": n["id"], "hold": fixed.get(z["name"].upper())} for z in g["zones"] for n in graph["zones"] if n["name"].upper() == z["name"].upper()],
        "surfaces": [face(s, "boundary", "boundary_object") for s in g["surfaces"]],
        "windows": [face(s, "parent") for s in g["fenestration"]],
        "shading": [{"vertices": s["vertices"]} for s in g["shading"]],
        "networks": [{k: n[k] for k in ("id", "name", "medium", "parts", "links")} for n in flow["networks"]],
        "alone": flow["alone"],
    }


def file_of(building: str, season: str, who: tuple[str, str], inputs: dict | None = None) -> Path:
    twin = hashlib.sha256(BUILDINGS[building]["twin"].encode()).hexdigest()[:8]
    tried = "try-" + hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:12] + "-" if inputs else ""
    return CACHE / f"{tried}{building}-{twin}-{season}-{who[0][:16]}-{who[1][:8]}.json.gz"


def simulate(building: str, season: str, who: tuple[str, str], job: dict, key: tuple, inputs: dict) -> None:
    try:
        run = ask(building, "/api/runs", {"clock_mode": "batch", "duration_s": 2 * 86400, "step_seconds": 60 * STEP_MIN, "config": {"start_at": SEASONS[season]}, "inputs": inputs})["run_id"]
        while True:
            now = ask(building, f"/api/runs/{run}")
            if job.get("stop"):
                ask(building, f"/api/runs/{run}/stop", {})
                return
            job["progress"] = round(0.9 * (now.get("progress_pct") or 0))
            if now.get("finished") or now["status"] in ("stopped", "failed"):
                break
            time.sleep(1)
        if (now.get("progress_pct") or 0) < 100:
            raise RuntimeError(str(now.get("error") or f"the run ended as {now['status']}"))
        if now["model_sha256"] != who[0] or inputs_of(building) != who:
            raise RuntimeError("the model or its weather file changed meanwhile")
        end = datetime.fromisoformat(now["model_time"]).replace(hour=0, minute=0)
        count = 1440 // STEP_MIN + 1

        def frame(i: int) -> dict:
            at = end - timedelta(days=1) + timedelta(minutes=i * STEP_MIN)
            span = "&".join(f"{k}={urllib.parse.quote((at + timedelta(minutes=m)).isoformat())}" for k, m in (("from", 0), ("to", 1)))  # a step is stamped with the minute after it
            return {v["point_name"]: v["value"] for v in ask(building, f"/api/runs/{run}/values?source=engine&limit=10000&{span}")}
        with ThreadPoolExecutor(4) as pool:
            frames = []
            for i, one in enumerate(pool.map(frame, range(count))):
                frames.append(one)
                job["progress"] = 90 + round(10 * i / count)
        names = sorted({n for f in frames for n in f})
        series = {n: [round(v, 2 if abs(v) >= 1 else 4) if isinstance(v := f.get(n), (int, float)) else None for f in frames] for n in names}
        if not any(any(x is not None for x in v) for v in series.values()):
            raise RuntimeError("the run left no values")
        out = {"format": FORMAT, "season": season, "date": (end - timedelta(days=1)).date().isoformat(), "step_min": STEP_MIN, "model_sha256": who[0], "weather_sha256": who[1],
               "series": {n: s for n, s in series.items() if any(x is not None for x in s)}}
        CACHE.mkdir(parents=True, exist_ok=True)
        path = file_of(building, season, who, inputs)
        part = path.with_suffix(".part")
        part.write_bytes(gzip.compress(json.dumps(out, separators=(",", ":")).encode()))
        part.replace(path)
        for old in sorted(CACHE.glob("try-*.json.gz"), key=lambda p: p.stat().st_mtime)[:-20]:
            old.unlink(missing_ok=True)
    except Exception as exc:  # the page says it, and the next request tries again
        job["error"] = f"{type(exc).__name__}: {exc}"[:300]
        return
    finally:
        with lock:
            if jobs.get(key) is job and not job.get("error"):
                jobs.pop(key)


def setpoints(building: str, wanted) -> dict:
    """What a page asks for, {"room": [heat to, cool to]} in °C, as inputs of a run. Only thermostats, and only sensible numbers."""
    names = {p["name"]: p for p in ask(building, "/api/model/graph")["points"] if p.get("writable")}
    single, out = not (isinstance(wanted, dict) and len(wanted) > 1) and len([n for n in names if n.endswith("heating_setpoint_c")]) == 1, {}
    if not isinstance(wanted, dict) or not 1 <= len(wanted) <= 200:
        raise ValueError("No thermostat was turned")
    for room, pair in wanted.items():
        if not (isinstance(pair, list) and len(pair) == 2 and all(type(x) in (int, float) and 10 <= x <= 35 for x in pair) and pair[1] - pair[0] >= 1):
            raise ValueError("Heating must be at least 1 °C below cooling, both between 10 and 35 °C")
        for name, value in zip(("heating_setpoint_c", "cooling_setpoint_c"), pair):
            if f"{room}.{name}" not in names:
                raise ValueError("This room has no thermostat")
            out[name if single else f"{room}.{name}"] = round(value, 2)  # the points of a house with one room have no prefix in a run
    return out


def day(building: str, season: str, inputs: dict | None = None, only: str = "") -> tuple[int, bytes, bool]:
    who, inputs = inputs_of(building), inputs or {}
    if only and only != who[0]:
        raise ValueError("The office has a newer model. Load its package first")
    path, key = file_of(building, season, who, inputs), (building, season, *who, json.dumps(inputs, sort_keys=True))
    if path.is_file():
        return 200, path.read_bytes(), True
    with lock:
        job = jobs.get(key)
        if job and job.get("error"):
            jobs.pop(key)
            return 502, json.dumps({"error": job["error"]}).encode(), False
        if not job:
            if inputs:  # the thermostat was turned further: what it said before is of no use any more
                for (b, *_, tried), other in list(jobs.items()):
                    if b == building and tried != "{}":
                        other["stop"] = True
            job = jobs[key] = {"progress": 0}
            threading.Thread(target=simulate, args=(building, season, who, job, key, inputs), daemon=True).start()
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


def year(building: str, who: tuple[str, str]) -> dict:
    """Twelve months of the published model. The server simulates them once; the id of that work is kept."""
    name = f"{building}-year-{who[0][:16]}-{who[1][:8]}.json"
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
    if (work["model_sha256"], work["weather_sha256"]) != who:  # published between the question and the start
        (CACHE / name).unlink(missing_ok=True)
        return {"working": True}
    doc = {"id": doc["id"], "model": rows[0]["monthly_kwh"]["electricity"]}
    keep(name, doc)
    return doc


def calibration(building: str, who: tuple[str, str]) -> dict:
    """basis: what a pass stands on. Twelve sums of electricity say nothing about gas, single rooms or minutes."""
    mine = stored(f"{building}-bills.json")
    if not mine:
        known = ask(building, "/api/calibration/guideline14")
        applies = (known.get("score_of_active") or {}).get("applies") and (known.get("monthly") or {}).get("scored")
        if applies:
            m = known["monthly"]
            return {"bills": [x["bill_kwh"] for x in known["months"]], "model": [x["model_kwh"] for x in known["months"]], "before": [x["baseline_kwh"] for x in known["months"]],
                    "nmbe": m["nmbe_pct"], "cvrmse": m["cvrmse_pct"], "pass": m["pass"], "practice": known["target"]["kind"] != "measured", "basis": "Monthly electricity only" if known["target"]["kind"] == "measured" else "Practice bills"}
    y = year(building, who)
    if not y.get("model"):
        return {"bills": mine, **y}
    return {"bills": mine, "model": y["model"], "practice": False, "basis": "Monthly electricity only", **(score(mine, y["model"]) if mine else {})}


def live(building: str) -> dict:
    s = ask(building, "/api/live?score_minutes=180")
    practice = s["on"] and s.get("origin") == "synthetic"  # the server knows what was started, whoever asks
    state = "off" if not s["on"] else "silent" if not s["connected"] else "warming" if s["state"] in ("starting", "waiting", "warming") else "live"
    return {"state": state, "practice": practice, "can_practice": bool(BUILDINGS[building].get("practice")), "text": s["text"], "age_s": s["clocks"]["last_reading_age_s"], "source": "practice" if practice else "sensor", "control": control(building) if practice else None, "raw": s}


def rooms_now(building: str) -> dict:
    """Of every room with a sensor: the newest minute that has both a reading and EnergyPlus alone, side by side.
    held: the twin server withheld its prediction for that minute, for example because the outdoor temperature is too old. Then the two are no comparison."""
    try:
        doc = ask(building, "/api/live/zones?minutes=15")
    except urllib.error.HTTPError as exc:
        if exc.code == 409:  # not linked
            return {"session": None, "rooms": [], "points": []}
        raise
    out, held = [], bool(doc["minutes"]) and doc["minutes"][-1]["status"] == "withheld"  # the newest decision counts for all, also for a room whose reading is late
    for z in doc["zones"]:
        both = [i for i, (a, b) in enumerate(zip(z.get("measured") or [], z.get("simulated") or [])) if a is not None and b is not None]
        fine = [i for i in both if z["state"][i] == "ok"]
        if both:  # an old reading is repeated each minute by the server; its own time is what counts
            i = (fine or both)[-1]
            at = datetime.fromisoformat(doc["minutes"][i]["target"]) - timedelta(seconds=0 if fine else z["age_s"][i] or 0)
            out.append({"point": z["point"], "twin": z["twin"], "at": at.isoformat(), "sensor": z["measured"][i], "model": z["simulated"][i], "good": bool(fine), "held": held or doc["minutes"][i]["status"] == "withheld"})
    newest = ask(building, "/api/live/latest")
    if newest["session"] != doc["session"]:  # somebody started another link between the two answers
        return {"session": None, "rooms": [], "points": []}
    return {"session": doc["session"], "rooms": out, "points": [p for p in newest["points"] if p["value"] is not None or p["simulated"] is not None]}


@lru_cache(8)
def off_setpoint(path: Path, changed: float) -> dict[str, int]:
    """Rooms that miss their own setpoint by more than 2 °C on average between 9:00 and 17:00: the system of the model does not reach them."""
    s, out = json.loads(gzip.decompress(path.read_bytes()))["series"], {"rooms": 0, "cold": 0, "warm": 0}
    for name in (n[:-7] for n in s if n.endswith(".temp_c")):
        hours = [(t, lo, hi) for t, lo, hi in zip(*(s.get(name + x, [])[54:103] for x in (".temp_c", ".heating_setpoint_sensed_c", ".cooling_setpoint_sensed_c"))) if None not in (t, lo, hi)]
        if hours:
            out["rooms"] += 1
            out["cold"] += sum(lo - t for t, lo, _ in hours) / len(hours) > 2
            out["warm"] += sum(t - hi for t, _, hi in hours) / len(hours) > 2
    return out


def comfort(building: str, who: tuple[str, str]) -> list[dict]:
    """Of the days that were simulated already. An empty list: nothing is known to be wrong."""
    out = []
    for season in SEASONS:
        path = file_of(building, season, who)
        if path.is_file():
            got = off_setpoint(path, path.stat().st_mtime)
            out += [{"season": season, "what": what, "count": got[what], "rooms": got["rooms"]} for what in ("cold", "warm") if got[what]]
    return out


def project(building: str) -> dict:
    who, graph = inputs_of(building), ask(building, "/api/model/graph")
    return {"id": building, "name": BUILDINGS[building]["name"], "advanced": BUILDINGS[building].get("advanced"), "site": BUILDINGS[building].get("site"), "rooms": len(graph["zones"]), "comfort": comfort(building, who),
            "calibration": calibration(building, who), "live": live(building)}


# --- a practice link: made readings, never a real building ------------------------------------------
DRAWN = {"cooling coil": "valve", "heating coil": "valve", "fan": "status", "pump": "status", "chiller": "status", "boiler": "status", "cooling tower": "status"}


def physics(*names: str) -> list[dict]:
    """Points that only EnergyPlus gives: they are asked for like a sensor, and nobody sends them."""
    return [{"point": f"physics:{n}", "kind": "observation", "unit": u, "twin": n} for n in names for u in [next(x for end, x in (("_c", "degC"), ("_kg_s", "kg/s"), ("_w", "W")) if n.endswith(end))]]


def equipment_points(graph: dict) -> list[dict]:
    """What a bigger system can report: temperatures and dampers to compare with the model, and valves (%) and running states (0 or 1), which are only shown."""
    kind = {e["id"]: e["category"] for e in graph["equipment"]}
    own = lambda ends, kinds: [p["name"] for p in graph["points"] if p["name"].endswith(ends) and kind.get(p["object"]) in kinds]
    temps = own((".outlet_temp_c", ".supply_temp_c"), ("cooling coil", "heating coil", "air loop", "plant loop", "air terminal"))
    says = [f"{DRAWN[c]}:{i.split(':', 1)[1]}" for i, c in kind.items() if c in DRAWN]
    return [*({"point": n, "kind": "observation", "unit": "degC", "twin": n} for n in temps), *({"point": n, "kind": "observation", "unit": "1", "twin": n} for n in own(".damper_fraction", ("air terminal",))),
            *({"point": n, "kind": "feedback", "unit": "%" if n.startswith("valve:") else None, "twin": None} for n in says),
            *physics(*own((".outlet_flow_kg_s",), ("air terminal",)), *own((".total_cooling_w", ".heating_w", ".power_w"), DRAWN), *own((".supply_flow_kg_s",), ("air loop", "plant loop")))]


HOUSE_MORE = [{"point": "supply_air_temp", "kind": "observation", "unit": "degC", "twin": "supply_air_temp_c"}, *({"point": n, "kind": "feedback", "unit": None, "twin": None} for n in ("heat_relay", "cool_relay")),
              *physics("compressor_heating_w", "backup_heating_w", "cooling_power_w", "fan_power_w", "supply_air_flow_kg_s", *(f"{x}_in_c" for x in ("south_wall", "north_wall", "east_wall", "west_wall", "roof", "floor")))]


# What EnergyPlus needs of the weather beside the temperature. Optional: when nobody sends one, EnergyPlus gets a constant, and the pages say that it is assumed.
WEATHER_MORE = [{"point": p, "kind": "observation", "unit": u, "twin": f"weather.{t}", "optional": True} for p, u, t in (
    ("outdoor_humidity", "%", "relative_humidity_pct"), ("sun_direct", "W/m2", "direct_w_m2"), ("sun_diffuse", "W/m2", "diffuse_w_m2"), ("wind_speed", "m/s", "wind_speed_m_s"), ("wind_direction", "deg", "wind_direction_deg"))]


def practice_weather(when: datetime, hours: float) -> list[dict]:
    """Made weather beside the temperature: a clear winter day with a light wind."""
    here = when.astimezone(timezone(timedelta(hours=hours)))
    sun = max(0.0, math.sin(math.pi * (here.hour + here.minute / 60 - 8) / 8)) if 8 <= here.hour < 16 else 0.0
    made = {"outdoor_humidity": 60, "sun_direct": 500 * sun, "sun_diffuse": 80 * sun, "wind_speed": 3, "wind_direction": 270}
    return [{"point": p, "value": round(float(v), 1), "event": when.isoformat()} for p, v in made.items()]


def practice_header(building: str, series: dict) -> tuple[dict, dict[str, str]]:
    """The points of a link, and which of them are the outdoor air and the air of a room."""
    if "zone_temp_c" in series:
        commands = [{"point": n, "kind": "command", "unit": u, "twin": n, "expires_s": 300} for n, u in (("heating_setpoint_c", "degC"), ("cooling_setpoint_c", "degC"), ("unit_enable", None))]
        air = [{"point": p, "kind": "observation", "unit": "degC", "twin": t} for p, t in (("zone_temp", "zone_temp_c"), ("outdoor_temp", "weather.dry_bulb_c"))]
        return {"format": "twin-telemetry/v1", "origin": "synthetic", "title": "Practice readings", "tz": "UTC", "points": [*air, *WEATHER_MORE, *commands, *HOUSE_MORE]}, {"zone_temp": "zone_temp_c", "outdoor_temp": "outdoor_temp_c"}
    graph = ask(building, "/api/model/graph")
    rooms = [n["id"].split(":", 1)[1] for n in graph["zones"]]
    points = {r: f"{r}.temp_c" for r in rooms if f"{r}.temp_c" in series}
    rows = [("outdoor_temp", "weather.dry_bulb_c"), *points.items()]
    return {"format": "twin-telemetry/v1", "origin": "synthetic", "title": "Practice readings", "tz": "UTC",
            "points": [{"point": p, "kind": "observation", "unit": "degC", "twin": t} for p, t in rows] + WEATHER_MORE + equipment_points(graph)}, {"outdoor_temp": "site.outdoor_temp_c", **points}


def practice_readings(series: dict, when: datetime, points: dict[str, str], hours: float = -6, model_now: dict[str, float] | None = None) -> list[dict]:
    """What the running model says now, or before that the simulated winter day at this time, with the noise of a sensor. Each room is a little off, one in twelve far off."""
    here = when.astimezone(timezone(timedelta(hours=hours)))  # the standard time of the building
    at = (here.hour * 60 + here.minute) / STEP_MIN
    i, f = int(at), at % 1

    def off(point: str) -> float:
        if point in ("outdoor_temp", "zone_temp"):
            return 0.3 if point == "zone_temp" else 0.0
        own = random.Random(point)
        return own.choice((-1, 1)) * (own.uniform(1.4, 2.2) if own.random() < 1 / 12 else own.uniform(0, 0.6))
    return [{"point": p, "value": round((model_now or {}).get(p, series[n][i] * (1 - f) + series[n][i + 1] * f) + off(p) + random.gauss(0, 0.05), 2), "event": when.isoformat()} for p, n in points.items() if series[n][i] is not None and series[n][i + 1] is not None]


MADE_SETPOINTS = (21.0, 24.0)


def practice_equipment(series: dict, when: datetime, hours: float, latest: dict[str, dict], hold: dict) -> list[dict]:
    """The made equipment. In the house a made thermostat reads the made sensor, switches its relays, and EnergyPlus gets what the relays do, as from a real controller."""
    here = when.astimezone(timezone(timedelta(hours=hours)))
    i, rows = int((here.hour * 60 + here.minute) / STEP_MIN), {}
    if "heat_relay" in latest:
        room = latest["zone_temp"]["value"]
        if room is None:
            return []
        low, high = hold.get("setpoints") or MADE_SETPOINTS  # with the band and the margin of the CDL thermostat, controller/thermostat_core.js
        hold["heat"] = room < low - 0.5 or (bool(hold.get("heat")) and room <= low + 0.5)
        hold["cool"] = room > high + 0.5 or (bool(hold.get("cool")) and room >= high - 0.5)
        heat, cool = hold["heat"], hold["cool"]
        rows = {"heat_relay": heat, "cool_relay": cool, "heating_setpoint_c": low + (2 if heat else -2), "cooling_setpoint_c": high + (-2 if cool else 2), "unit_enable": heat or cool}
    most = {n: max((x for x in v if x is not None), default=0) for n, v in series.items() if n.endswith(("_w", "flow_kg_s"))}
    for name, p in latest.items():
        what, _, part = name.partition(":")
        if p["kind"] == "observation" and what != "physics" and ("." in name or name == "supply_air_temp"):
            if when.minute % 5 and name.endswith((".damper_fraction", ".outlet_temp_c")) and p["age_s"] is not None:
                continue  # many boxes: every five minutes is enough
            value = p["simulated"] if p["simulated"] is not None else (series.get(p["twin"]) or [None] * (i + 1))[i]
            if value is not None:
                rows[name] = round(value, 2) if p["unit"] == "1" else round(value + random.Random(name).uniform(-0.6, 0.6) + random.gauss(0, 0.05), 2)
        elif part:
            busy = next((n for n in (f"{part}.{x}" for x in ("total_cooling_w", "heating_w", "power_w", "cooling_w", "flow_kg_s")) if n in series), None)
            if busy and series[busy][i] is not None:
                share = series[busy][i] / most[busy] if most[busy] > 1e-6 else 0
                rows[name] = round(100 * share) if what == "valve" else share > 0.01
    return [{"point": n, "value": float(v), "event": when.isoformat()} for n, v in rows.items()]


turned: dict[str, threading.Event] = {}


def control(building: str) -> dict | None:
    """The made thermostat of the practice link, in the form in which the edge service tells its own."""
    try:
        if not stored(f"{building}-practice.json") or "zone_temp_c" not in winter(building):
            return None
    except ValueError:  # its day is still being simulated
        return None
    own = (stored(f"{building}-hold.json") or {}).get("setpoints")
    low, high = own or MADE_SETPOINTS
    return {"heat_c": low, "cool_c": high, "held": bool(own), "writes": "practice"}


def turn(building: str, wanted) -> None:
    if control(building) is None:
        raise ValueError("There is no thermostat to turn here")
    pair = wanted if isinstance(wanted, list) else []
    if wanted is not None and not (len(pair) == 2 and all(type(x) in (int, float) and math.isfinite(x) for x in pair) and 12 <= pair[0] <= pair[1] - 1.1 and pair[1] <= 32):
        raise ValueError("Two setpoints are needed, heating first and at least 1.1 °C (2 °F) apart")
    keep(f"{building}-hold.json", {"setpoints": wanted})
    if building in turned:
        turned[building].set()


def practise(building: str) -> None:
    """One reading a minute for as long as the practice link is on. It has a session of its own on the twin server, which takes no other readings then,
    and it never touches a link that somebody else started: another session ends the practice."""
    flag, data, hold, mine = f"{building}-practice.json", None, {}, None

    def begin(replaces: str) -> str:
        got = ask(building, "/api/live/start", {"by": "practice link", "header": header, "exclusive": True, "replaces": replaces})
        if not got["session"] or got["origin"] != "synthetic":
            raise ValueError("the twin server named a session that is not the practice link")
        session = got["session"]
        with lock:
            if stored(flag):
                keep(flag, {**stored(flag), "session": session})
        return session
    wake = turned[building] = threading.Event()
    while stored(flag):
        try:
            if data is None:
                code, body, _ = day(building, "winter")
                if code != 200:
                    time.sleep(3)
                    continue
                data = json.loads(gzip.decompress(body))["series"]
                header, points = practice_header(building, data)
                hours = ask(building, "/api/config")["config"]["building"].get("time_zone_hours") or 0
                there, known = ask(building, "/api/live"), (stored(flag) or {}).get("session")
                if known and there["session"] == known and there["origin"] == "synthetic":
                    mine = known
                    if {p["point"] for p in there["points"]} == {p["point"] for p in header["points"]}:
                        continue  # this page was restarted, the link was not
                now = datetime.now(timezone.utc)
                past = [{**r, "receipt": r["event"]} for m in range(800, 0, -1) for r in (*practice_readings(data, now - timedelta(minutes=m), points, hours), *practice_weather(now - timedelta(minutes=m), hours))]
                mine = begin(mine or "")
                for i in range(0, len(past), 800):
                    ask(building, "/api/live/readings", {"readings": past[i:i + 800], "session": mine})
                mine = begin(mine)  # again: walls and floor are warmed with the made half day that is there now
            hold["setpoints"] = (stored(f"{building}-hold.json") or {}).get("setpoints")
            now, latest = datetime.now(timezone.utc), {p["point"]: p for p in ask(building, "/api/live/latest")["points"]}
            model = {n: p["simulated"] for n, p in latest.items() if p["simulated"] is not None}
            ask(building, "/api/live/readings", {"readings": practice_readings(data, now, points, hours, model) + practice_weather(now, hours) + practice_equipment(data, now, hours, latest, hold), "session": mine})
        except Exception as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code == 409:  # it was stopped, or somebody linked a building
                (CACHE / flag).unlink(missing_ok=True)
                mine = None
            print(f"practice link of {building}: {exc} {exc.read().decode(errors='replace')[:300] if isinstance(exc, urllib.error.HTTPError) else ''}", flush=True)
        for _ in range(60):
            if not stored(flag):
                break
            if wake.wait(1):  # somebody turned the thermostat
                wake.clear()
                break
    if mine:
        try:
            ask(building, "/api/live/stop", {"by": "practice link", "session": mine})
        except urllib.error.HTTPError as exc:
            if exc.code != 409:
                raise


def winter(building: str) -> dict:
    code, body, _ = day(building, "winter")
    if code != 200:
        raise ValueError("The winter day is still being simulated. Try again in a minute")
    return json.loads(gzip.decompress(body))["series"]


def point_list(building: str) -> dict:
    """The sensors that a link can bring, only to be read, to be filled in with the points of the building: "real_point" is a name, an object such as ai.3, or a UUID."""
    header, points = practice_header(building, winter(building))
    names = [p["point"] for p in header["points"] if p["kind"] != "command" and not p["point"].startswith("physics:") and p["point"] not in ("heat_relay", "cool_relay") and not p.get("optional")]  # outputs need a review of their own
    return {"building": building, "bindings": [{"id": n if ":" in n or "." not in n and n not in points or n in ("zone_temp", "outdoor_temp") else f"room:{n}" if n in points else f"damper:{n}" if n.endswith(".damper_fraction") else f"temp:{n}", "real_point": "", "real_unit": ""} for n in names]}


class Conflict(ValueError):
    """What was on the screen is not what runs now."""


def unlink(building: str, session: str | None) -> None:
    """End the link that was on the screen, and no other one: whoever looked at a link that was replaced meanwhile ends nothing."""
    if not session:
        raise ValueError("The link to end has to be named. Load the page again")
    try:
        ask(building, "/api/live/stop", {"by": "office", "session": session})
    except urllib.error.HTTPError as exc:
        raise Conflict("Another link runs now, and it was not ended. Look again") if exc.code == 409 else exc


def link(building: str, on: bool, session: str | None = None) -> None:
    """Follow a real building: outdoor air and every room. What is not sent is simply not compared. An outdoor sensor counts for 15 minutes, and a reading
    of a weather service, which says so itself, for an hour."""
    if stored(f"{building}-practice.json"):
        raise ValueError("The practice link is on. Unlink it first")
    if not on:
        return unlink(building, session)
    header, _ = practice_header(building, winter(building))
    try:
        ask(building, "/api/live/start", {"by": "office", "replaces": "", "header": {**header, "origin": "recorded", "title": "Live readings"}})
    except urllib.error.HTTPError as exc:
        raise ValueError("A building is linked already") if exc.code == 409 else exc


def practice(building: str, on: bool, session: str | None = None) -> None:
    flag = CACHE / f"{building}-practice.json"
    with lock:
        if on and not flag.exists():
            if ask(building, "/api/live")["on"]:
                raise ValueError("a building is linked already")
            keep(flag.name, {"since": datetime.now(timezone.utc).isoformat()})
            threading.Thread(target=practise, args=(building,), daemon=True).start()
        elif not on and flag.exists():
            if (mine := (stored(flag.name) or {}).get("session")) and mine != session:
                raise Conflict("Another link runs now, and it was not ended. Look again")
            flag.unlink(missing_ok=True)
        elif not on:  # nobody keeps it up any more
            unlink(building, session)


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
                self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 1_000_000))  # else the refusal may be lost with the connection
                return self.send(403, b'{"error":"only from this page"}')
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 64_000_000 if self.server.site else 20000)) or b"null")
            if parts == ["data", "package"] and self.server.site:
                return self.send(200, json.dumps({"id": install(body)}).encode())
            if len(parts) == 4 and parts[0] == "data" and parts[2] == "try" and parts[3] in SEASONS and parts[1] in BUILDINGS and self.server.site:
                doc = stored(f"package-{parts[1]}.json")
                if doc:
                    code, out, packed = day(parts[1], parts[3], setpoints(parts[1], body), doc["model_sha256"])
                    return self.send(code, out, packed=packed)
            if len(parts) == 3 and parts[0] == "data" and parts[2] == "hold" and parts[1] in BUILDINGS and self.server.site:
                turn(parts[1], body)
                return self.send(200, b"{}")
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
                on, session = (bool(body.get("on")), body.get("session")) if isinstance(body, dict) else (bool(body), None)
                if parts[2] == "link":
                    link(parts[1], on, session)
                    return self.send(200, b"{}")
                if parts[2] == "practice" and BUILDINGS[parts[1]].get("practice"):
                    practice(parts[1], on, session)
                    return self.send(200, b"{}")
            self.send(404, b'{"error":"not here"}')
        except Conflict as exc:
            self.send(409, json.dumps({"error": str(exc)}).encode())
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
            return self.send(200, json.dumps({**doc["model"], "calibration": doc["calibration"], "can_try": parts[0] in BUILDINGS}).encode())
        if len(parts) == 3 and parts[1] == "day" and parts[2] in SEASONS:
            return self.send(200, json.dumps(doc["days"][parts[2]]).encode())
        if parts[0] in BUILDINGS and parts[1:] == ["live"]:
            now = live(parts[0])
            runs = now["raw"].get("model") or {}
            other = now["state"] != "off" and (runs.get("sha256") != doc["model_sha256"] or doc.get("weather_sha256", runs.get("weather_sha256")) != runs.get("weather_sha256"))
            return self.send(200, json.dumps({**now, "state": "other"} if other else now).encode())
        if parts[0] in BUILDINGS and parts[1:] == ["now"]:
            return self.send(200, json.dumps(rooms_now(parts[0])).encode())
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
                if len(parts) == 3 and parts[1] in BUILDINGS and parts[2] in ("weather", "physics", "now"):
                    return self.send(200, json.dumps({"weather": weather, "physics": lambda b: ask(b, "/api/model/physics"), "now": rooms_now}[parts[2]](parts[1])).encode())
                if len(parts) == 3 and parts[1] in BUILDINGS and parts[2] == "points":
                    return self.send(200, json.dumps(point_list(parts[1]), indent=1).encode(), save=f"{parts[1]}-points.json")
                if len(parts) == 3 and parts[1] in BUILDINGS and parts[2] == "idf":
                    return self.send(200, text_of(parts[1], "/api/model/idf").encode(), "text/plain; charset=utf-8")
                if len(parts) == 3 and parts[1] in BUILDINGS and parts[2] == "package":
                    try:
                        return self.send(200, json.dumps(package(parts[1]), separators=(",", ":")).encode(), save=f"{parts[1]}.building")
                    except Busy as exc:
                        return self.send(409, json.dumps({"error": str(exc)}).encode())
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
        if page == "index.html":
            threading.Thread(target=server.serve_forever, daemon=True).start()
    server.serve_forever()  # in the main thread: once that ends, Python starts no more workers
