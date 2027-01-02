"""What the two small pages show, ready to draw: the building, one simulated day, the inputs of the model, its weather, the bills, and the
building file that takes all of it to an edge device.

The EnergyPlus page reads it here. The edge page gets the building file once, draws it without this server and fills in what its own sensors say.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from . import flow, geometry, graph, idf, physics, profiles

FORMAT = "building-package/v2"
SEASONS = {"winter": (1, 15), "summer": (7, 15)}  # the day that is shown; the run starts a day earlier and lets the building settle
YEAR = 2026  # of every run, see model.MODEL_YEAR
NAMELESS = {"", "none", "building", "new building", "untitled", "not specified"}
STEP_MIN = 10
DAY_FORM = 2  # a kept day of an older form is simulated again
KEEP_DAYS = 24
SETPOINTS = ("heating_setpoint_c", "cooling_setpoint_c")


def title(name: str) -> str:
    """The name of the building as a person writes it: SmallOfficeBox becomes Small Office Box."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|[_\s]+", " ", name).strip() or "Building"


def seasons(m: idf.Model) -> dict[str, date]:
    """The cold and the warm day that the page shows. A model that was made for a part of the year is shown in that part only: outside of it
    its schedules and its control may mean nothing. Then it is the working day nearest to the middle of January and of July."""
    year = [date(YEAR, 1, 1) + timedelta(days=i) for i in range(365)]
    covered: set[date] = set()
    for i in m.all("RunPeriod"):
        try:
            begin, end = (date(YEAR, int(i.get(k)), min(int(i.get(k + 1)), 28) if int(i.get(k)) == 2 else int(i.get(k + 1))) for k in (1, 4))
        except ValueError:  # a period that says no dates leaves nothing out
            covered.update(year)
        else:
            covered.update(d for d in year if (begin <= d <= end if begin <= end else d >= begin or d <= end))
    fit = [d for d in year if d in covered and d - timedelta(days=1) in covered and d.weekday() < 5]
    away = lambda d, to: min((d - to).days % 365, (to - d).days % 365)
    return {name: min(fit, key=lambda d: away(d, date(YEAR, *day))) if fit else date(YEAR, *day) for name, day in SEASONS.items()}


# --- the building ------------------------------------------------------------------------------
def held(m: idf.Model) -> dict[str, tuple[float | None, float | None]]:
    """Setpoints that never change, by zone. A schedule with hours in it is seen in the simulated day instead."""
    constant = {i.get(0).casefold(): idf.number(i.get(2)) for i in m.all("Schedule:Constant")}
    for i in m.all("Schedule:Compact"):
        values = {v for f in i.fields[2:] if (v := idf.number(f)) is not None}
        if len(values) == 1:
            constant[i.get(0).casefold()] = values.pop()
    dual = {i.get(0).casefold(): (constant.get(i.get(1).casefold()), constant.get(i.get(2).casefold())) for i in m.all("ThermostatSetpoint:DualSetpoint")}
    return {i.get(1).casefold(): dual[name.casefold()] for i in m.all("ZoneControl:Thermostat") for name in i.fields[3:] if name.casefold() in dual}


def building(m: idf.Model, name: str, place: Mapping[str, Any], sha256: str) -> dict[str, Any]:
    """Shape, rooms, air and water of a model, without what the pages do not draw."""
    shape, pipes, parts, fixed = geometry.build(m), flow.build(m), graph.build(m), held(m)
    face = lambda s, *more: {k: s.get(k) for k in ("name", "type", "zone", "vertices", *more)}
    ids = {n["name"].casefold(): n["id"] for n in parts["zones"]}
    return {"name": name, "sha256": sha256, "place": {k: place.get(k) for k in ("latitude", "longitude")}, "north": shape.get("north_axis") or 0,
            "zones": [{**{k: z.get(k) for k in ("name", "floor", "floor_area_m2")}, "id": ids[z["name"].casefold()], "hold": fixed.get(z["name"].casefold())} for z in shape["zones"] if z["name"].casefold() in ids],
            "surfaces": [face(s, "boundary", "boundary_object") for s in shape["surfaces"]], "windows": [face(s, "parent") for s in shape["fenestration"]],
            "shading": [{"vertices": s["vertices"]} for s in shape["shading"]], "networks": [{"id": n["id"], "name": n["name"], "medium": n["medium"], "parts": [{k: p.get(k) for k in ("id", "name", "category", "object", "zones", "bypass", "also_in")} for p in n["parts"]],
                          "links": [{k: x.get(k) for k in ("from", "to", "by", "section", "points")} for x in n["links"]]} for n in pipes["networks"]],
            "alone": [{k: p.get(k) for k in ("id", "name", "category", "object", "zones", "whole")} for p in pipes["alone"]], "not_drawn": [{k: p[k] for k in ("name", "object")} for p in pipes["not_drawn"]]}


# --- the points of a real building -------------------------------------------------------------
DRAWN = {"cooling coil": "valve", "heating coil": "valve", "fan": "status", "pump": "status", "chiller": "status", "boiler": "status", "cooling tower": "status"}
WEATHER = (("outdoor_humidity", "%", "relative_humidity_pct"), ("sun_direct", "W/m2", "direct_w_m2"), ("sun_diffuse", "W/m2", "diffuse_w_m2"), ("wind_speed", "m/s", "wind_speed_m_s"), ("wind_direction", "deg", "wind_direction_deg"))
EDGE_STEP_MIN = 10  # of EnergyPlus beside a real building, when nothing else is asked for
UNITS = (("_kg_s", "kg/s"), ("_c", "degC"), ("_w", "W"))


def _point(name: str, unit: str | None, twin: str | None, kind: str = "observation", **more: Any) -> dict[str, Any]:
    return {"point": name, "kind": kind, "unit": unit, "twin": twin, **more}


def _asked(names: Iterable[str]) -> list[dict[str, Any]]:
    """Points that only EnergyPlus gives: they are asked for like a sensor, and nobody sends them."""
    return [_point(f"physics:{n}", next(u for end, u in UNITS if n.endswith(end)), n) for n in names]


def link_header(m: idf.Model, step_minutes: int = EDGE_STEP_MIN) -> dict[str, Any]:
    """What the edge device sends and what EnergyPlus answers, as the header of POST /api/live/start. step_minutes: of EnergyPlus beside the building."""
    weather = [_point("outdoor_temp", "degC", "weather.dry_bulb_c"), *(_point(p, u, f"weather.{t}", optional=True) for p, u, t in WEATHER)]
    if not profiles.house_missing(m):
        air = [_point("zone_temp", "degC", "zone_temp_c"), _point("supply_air_temp", "degC", "supply_air_temp_c")]
        orders = [_point(n, u, n, "command", expires_s=300) for n, u in (*((s, "degC") for s in SETPOINTS), ("unit_enable", None))]
        says = [_point(n, None, None, "feedback") for n in ("heat_relay", "cool_relay")]
        own = _asked(("compressor_heating_w", "backup_heating_w", "cooling_power_w", "fan_power_w", "building_power_w", "supply_air_flow_kg_s", *(f"{x}_in_c" for x in ("south_wall", "north_wall", "east_wall", "west_wall", "roof", "floor"))))
        points = [*air, *weather, *orders, *says, *own]
    else:
        g = graph.build(m)
        kind = {e["id"]: e["category"] for e in g["equipment"]}
        have = lambda ends, kinds: [p["name"] for p in g["points"] if p["name"].endswith(ends) and kind.get(p["object"]) in kinds]
        rooms = [z["id"].split(":", 1)[1] for z in g["zones"]]
        known = {p["name"] for p in g["points"]}
        drawn = [(c, i.split(":", 1)[1]) for i, c in kind.items() if c in DRAWN]
        points = [*weather, *(_point(r, "degC", f"{r}.temp_c") for r in rooms if f"{r}.temp_c" in known),
                  *(_point(n, "degC", n) for n in have((".outlet_temp_c", ".supply_temp_c"), ("cooling coil", "heating coil", "air loop", "plant loop", "air terminal"))),
                  *(_point(n, "1", n) for n in have((".damper_fraction",), ("air terminal",))),
                  *(_point(f"{DRAWN[c]}:{s}", "%" if DRAWN[c] == "valve" else None, None, "feedback") for c, s in drawn),
                  *_asked((*have((".outlet_flow_kg_s",), ("air terminal",)), *have((".total_cooling_w", ".cooling_w", ".heating_w", ".power_w", ".fuel_w"), DRAWN), "building.power_w", *have((".supply_flow_kg_s",), ("air loop", "plant loop"))))]
    return {"format": "twin-telemetry/v1", "origin": "recorded", "title": "Edge device", "tz": "UTC", "step_minutes": step_minutes, "points": points}


def sensors(header: Mapping[str, Any]) -> list[str]:
    """The points that somebody has to name on the device, under the names of its bindings. Outputs need a review of their own and are not here."""
    out = []
    for p in header["points"]:
        n = p["point"]
        if p["kind"] == "command" or n.startswith("physics:") or n in ("heat_relay", "cool_relay") or p.get("optional"):
            continue
        out.append(n if ":" in n or n in ("zone_temp", "outdoor_temp", "supply_air_temp") else f"damper:{n}" if n.endswith(".damper_fraction") else f"temp:{n}" if "." in n else f"room:{n}")
    return out


# --- what goes into the model ------------------------------------------------------------------
KEY_PHYSICS = ("conduction", "inside_convection", "outside_convection", "zone_air", "solar", "timestep")
FT2 = 10.7639  # in a square metre
CFM = 2118.88  # in a cubic metre a second
LOADS = (("Lights", "Lighting", 3, {"watts/area": (5, "W/ft²", 1 / FT2), "lightinglevel": (4, "W", 1), "watts/person": (6, "W per person", 1)}),
         ("ElectricEquipment", "Plug loads", 3, {"watts/area": (5, "W/ft²", 1 / FT2), "equipmentlevel": (4, "W", 1), "watts/person": (6, "W per person", 1)}),
         ("OtherEquipment", "Other equipment", 4, {"watts/area": (6, "W/ft²", 1 / FT2), "power/area": (6, "W/ft²", 1 / FT2), "equipmentlevel": (5, "W", 1), "watts/person": (7, "W per person", 1), "power/person": (7, "W per person", 1)}),
         ("People", "People", 3, {"people": (4, "people", 1), "people/area": (5, "people per 1,000 ft²", 1000 / FT2), "area/person": (6, "ft² per person", FT2)}),
         ("ZoneInfiltration:DesignFlowRate", "Air leakage", 3, {"flow/zone": (4, "cfm", CFM), "flow/area": (5, "cfm/ft²", CFM / FT2), "flow/exteriorarea": (6, "cfm/ft² outside", CFM / FT2), "flow/exteriorwallarea": (6, "cfm/ft² wall", CFM / FT2), "airchanges/hour": (7, "air changes an hour", 1)}))


def _span(values: list[float], unit: str) -> str:
    low, high = (f"{v:,.0f}" if v >= 100 else f"{v:.3g}" for v in (min(values), max(values)))
    return f"{low} {unit}" if low == high else f"{low} to {high} {unit}"


def energy(m: idf.Model, only: set[str] | None = None) -> list[dict[str, str]]:
    """The inputs that decide how much energy the model uses, each in one line. only: the names that one zone goes by."""
    rows = []
    for kind, label, at, ways in LOADS:
        found: dict[str, list[float]] = {}
        for i in m.all(kind):
            if only is not None and not _names(m, i) & only:
                continue
            way = ways.get(i.get(at).replace(" ", "").casefold())
            value = idf.number(i.get(way[0])) if way else None
            if value is not None:
                found.setdefault(way[1], []).append(value * way[2])
        rows += [{"name": label, "value": _span(v, unit)} for unit, v in found.items()]
    pairs = [p for z, p in held(m).items() if None not in p and (only is None or z in only)]
    fahrenheit = lambda c: round(c * 1.8 + 32)
    if pairs:
        rows += [{"name": name, "value": _span([float(fahrenheit(p[k])) for p in pairs], "°F")} for k, name in enumerate(("Heat to", "Cool to"))]
    return rows


def walls(m: idf.Model, zone: str | None = None) -> list[dict[str, Any]]:
    """Every construction that is used, from outside to inside, with its R-value where all layers have one. zone: only what is around that one."""
    layers: dict[str, dict[str, Any]] = {}
    for kind, thick, r in (("Material", 2, lambda i: idf.number(i.get(2)) / idf.number(i.get(3))), ("Material:NoMass", None, lambda i: idf.number(i.get(2))), ("Material:AirGap", None, lambda i: idf.number(i.get(1)))):
        for i in m.all(kind):
            try:
                value = r(i)
            except (TypeError, ZeroDivisionError):
                value = None
            layers[i.get(0).casefold()] = {"r": value, "mm": round(1000 * (idf.number(i.get(thick)) or 0), 1) if thick else None}
    used: dict[str, dict[str, Any]] = {}
    shape = geometry.build(m)
    for s in (*shape["surfaces"], *shape["fenestration"]):
        if zone is not None and (s["zone"] or "").casefold() != zone.casefold():
            continue
        row = used.setdefault((s.get("construction") or "").casefold(), {"kinds": set(), "area": 0.0})
        row["kinds"].add(s["type"].lower())
        row["area"] += (s.get("net_area_m2") or s.get("area_m2") or 0) * (s.get("multiplier") or 1)
    out = []
    for c in m.all("Construction"):
        mine = used.get(c.get(0).casefold())
        if mine:
            own = [(n, layers.get(n.casefold(), {"r": None, "mm": None})) for n in c.fields[1:] if n]
            whole = all(x["r"] is not None for _, x in own)
            out.append({"name": c.get(0), "kinds": sorted(mine["kinds"]), "area_m2": round(mine["area"], 1), "r_ip": round(5.678263 * sum(x["r"] for _, x in own), 1) if own and whole else None, "layers": [{"name": n, "mm": x["mm"]} for n, x in own]})
    return sorted(out, key=lambda x: -x["area_m2"])


# --- one zone ----------------------------------------------------------------------------------
BEYOND = {"outdoors": "outdoors", "ground": "the ground", "adiabatic": "the same conditions"}
SIDES = ("North", "East", "South", "West")


def _names(m: idf.Model, item: idf.Item) -> set[str]:
    """The zone, space or list that an object is for."""
    return {v.casefold() for k, v in m.row(item).items() if isinstance(v, str) and v and k in ("zone_name", "zone_or_zonelist_name", "zone_or_zonelist_or_space_or_spacelist_name", "zone_or_zonelist_or_space_or_spacelist_or_surface_name", "space_or_spacelist_name")}


def _called(m: idf.Model, name: str) -> set[str]:
    """Every name that means this zone: its own, its spaces, and the lists with one of them."""
    out = {name.casefold()} | {i.get(0).casefold() for i in m.all("Space") if i.get(1).casefold() == name.casefold()}
    return out | {i.get(0).casefold() for i in m.all("ZoneList", "SpaceList") if out & {f.casefold() for f in i.fields[1:] if f}}


def zone(m: idf.Model, ident: str) -> dict[str, Any]:
    """How one zone is set up, for the small window of the 3D view: size, loads, what is around it, its air and heat, and its objects as they stand in the IDF."""
    g, shape = graph.build(m), geometry.build(m)
    mine = next((z for z in g["zones"] if z["id"] == ident), None)
    if mine is None:
        raise ValueError("there is no such zone")
    low, names = mine["name"].casefold(), _called(m, mine["name"])
    own = next(z for z in shape["zones"] if z["name"].casefold() == low)
    surfaces, glass = [s for s in shape["surfaces"] if s["zone"].casefold() == low], [s for s in shape["fenestration"] if (s["zone"] or "").casefold() == low]
    pane = sum(s["area_m2"] * (s.get("multiplier") or 1) for s in glass if "door" not in s["type"].casefold() or "glass" in s["type"].casefold())
    outside = sum(s["area_m2"] for s in surfaces if s["type"].casefold() == "wall" and s["boundary"].casefold() == "outdoors")
    around: dict[tuple, dict[str, Any]] = {}
    of = {s["name"].casefold(): s["zone"] for s in shape["surfaces"]}
    north = shape.get("north_axis") or 0
    for s in surfaces:
        kind, edge = s["type"], s["boundary"].casefold()
        side = SIDES[round((s["azimuth"] + north) % 360 / 90) % 4] + " wall" if kind.casefold() == "wall" and s["azimuth"] is not None else kind.capitalize()
        other = of.get((s.get("boundary_object") or "").casefold()) if edge == "surface" else s.get("boundary_object") if edge == "zone" else None
        beyond = ("the same conditions" if other and other.casefold() == low else other) or BEYOND.get(edge, "other conditions")
        row = around.setdefault((side, beyond, s.get("construction") or ""), {"what": side, "to": beyond, "zone": bool(other) and beyond == other, "construction": s.get("construction"), "area_m2": 0.0, "glass_m2": 0.0})
        row["area_m2"] += s["area_m2"]
        row["glass_m2"] += sum(w["area_m2"] * (w.get("multiplier") or 1) for w in glass if (w.get("parent") or "").casefold() == s["name"].casefold())
    parts = {e["id"]: e for e in g["equipment"]}
    unit = [e for e in parts.values() if e["category"] not in ("air loop", "plant loop", "air distribution unit", "splitter", "mixer", "plenum") and e.get("serves") == [ident]]
    words = {*names, *(s["name"].casefold() for s in (*surfaces, *glass)), *(e["name"].casefold() for e in unit)}
    text = [m.text[i.start:i.end].strip() for i in m.items if i.get(0).casefold() in words and not i.kind.casefold().startswith(("zonelist", "spacelist", "construction", "material", "schedule")) or _names(m, i) & names]
    return {"id": ident, "name": mine["name"], "floor_area_m2": own.get("floor_area_m2"), "volume_m3": own.get("volume_m3"), "multiplier": own.get("multiplier") or 1, "window_share": round(pane / outside, 3) if outside else None,
            "energy": energy(m, names), "around": [{**r, "area_m2": round(r["area_m2"], 2), "glass_m2": round(r["glass_m2"], 2)} for r in sorted(around.values(), key=lambda r: (next((i for i, side in enumerate(SIDES) if r["what"].startswith(side)), 4), r["what"]))], "walls": walls(m, mine["name"]),
            "equipment": [{"name": e["name"], "category": e["category"], "object": e["type"]} for e in unit], "idf": "\n\n".join(text)}


def weather(data: bytes) -> dict[str, Any]:
    """A weather file a day at a time: lowest and highest temperature in °C, and sun on level ground in kWh/m²."""
    lines = data.decode("latin-1").splitlines()
    head, days = lines[0].split(","), {}
    for line in lines[8:]:
        f = line.split(",")
        if len(f) > 13:
            days.setdefault((int(f[1]), int(f[2])), []).append((float(f[6]), float(f[13]) if float(f[13]) < 9999 else 0.0))
    return {"place": ", ".join(x.strip() for x in head[1:4] if x.strip() and x != "-"), "source": head[4], "latitude": float(head[6]), "longitude": float(head[7]), "elevation_m": float(head[9]),
            "days": [{"month": mo, "day": d, "low": min(t for t, _ in v), "high": max(t for t, _ in v), "sun": round(sum(g for _, g in v) / 1000, 2)} for (mo, d), v in sorted(days.items())]}


def inputs(m: idf.Model, text: str, engine_version: str, epw: bytes, weather_file: str) -> dict[str, Any]:
    """Everything that the Model tab shows, to be read only. Changes go through the candidates of the model."""
    found = {s["id"]: s for section in physics.describe(text, engine_version)["sections"] for s in section["settings"]}
    shown = lambda s: {"name": s["name"], "value": " ".join(filter(None, (str(s["effective"]), s.get("units")))), "why": (s.get("choice_help") or {}).get(str(s["effective"])) or s["explanation"]}
    more = ("shadow_method", "radiant_exchange", "sky_temp", "terrain", "max_warmup", "temp_tol", "load_tol", "max_hvac_iter")
    pick = lambda names: [shown(found[n]) for n in names if n in found and found[n]["effective"] is not None]
    return {"energy": energy(m), "heat": pick(KEY_PHYSICS), "heat_more": pick(more), "walls": walls(m), "weather": {"file": weather_file, **weather(epw)}}


# --- the bills ---------------------------------------------------------------------------------
def bills(decision: Mapping[str, Any], reference: Mapping[str, Any], imported: Callable[[str], Mapping[str, Any]]) -> dict[str, Any]:
    """One Guideline 14 result for the active model, wherever it was made. state: pass, fail or none; none means that nobody compared this model with bills here."""
    evidence = decision.get("evidence") or {}
    if decision.get("applies") and evidence.get("kind") == "server":
        rows, score = reference["months"], reference["monthly"]
        return {"state": "pass" if score["pass"] else "fail", "made_up": reference["target"]["kind"] != "measured", "fuel": "electricity", "nmbe": score["nmbe_pct"], "cvrmse": score["cvrmse_pct"], "limits": score["limits"],
                "bills": [r["bill_kwh"] for r in rows], "model": [r["model_kwh"] for r in rows], "before": [r["baseline_kwh"] for r in rows]}
    found = evidence.get("verified")
    if decision.get("applies") and found and evidence.get("import_id"):
        last = (imported(evidence["import_id"]).get("calibration") or {}).get("verified") or {}
        same = last.get("checked_at") == found.get("checked_at") and last.get("fuel") == found.get("fuel") and last.get("measured_kwh")
        return {"state": "pass" if found["pass"] else "fail", "made_up": False, "fuel": found["fuel"], "nmbe": found["nmbe_pct"], "cvrmse": found["cvrmse_pct"], "limits": found.get("limits") or reference["monthly"]["limits"],
                "bills": last["measured_kwh"] if same else None, "model": last["modeled_kwh"] if same else None, "before": None}
    return {"state": "none", "limits": reference["monthly"]["limits"], "why": decision.get("reason")}


# --- a simulated day ---------------------------------------------------------------------------
class Days:
    """A winter and a summer day of the active model, simulated once and kept. A thermostat that is turned on the page gives one more day."""

    def __init__(self, folder: Path | None, start: Callable[[dict], str], run: Callable[[str], dict], samples: Callable[[str], list[dict]], stop: Callable[[str], Any], forget: Callable[[str], None]):
        self.folder, self.start, self.run, self.samples, self.stop, self.forget = folder, start, run, samples, stop, forget
        self.memory: dict[str, bytes] = {}
        self.jobs: dict[str, dict[str, Any]] = {}
        self.lock = threading.Lock()

    @staticmethod
    def key(day: str, sha256: str, weather_sha256: str | None, commands: Mapping[str, float]) -> str:
        return hashlib.sha256(json.dumps([DAY_FORM, STEP_MIN, day, sha256, weather_sha256, commands], sort_keys=True).encode()).hexdigest()[:24]

    def get(self, key: str) -> bytes | None:
        if key not in self.memory and self.folder and (path := self.folder / f"{key}.json.gz").is_file():
            self.memory[key] = path.read_bytes()
        return self.memory.get(key)

    def put(self, key: str, doc: Mapping[str, Any]) -> None:
        self.memory[key] = gzip.compress(json.dumps(doc, separators=(",", ":")).encode())
        for old in list(self.memory)[:-KEEP_DAYS]:
            del self.memory[old]
        if self.folder:
            self.folder.mkdir(parents=True, exist_ok=True)
            part = self.folder / f"{key}.part"
            part.write_bytes(self.memory[key])
            part.replace(self.folder / f"{key}.json.gz")
            for old in sorted(self.folder.glob("*.json.gz"), key=lambda p: p.stat().st_mtime)[:-KEEP_DAYS]:
                old.unlink(missing_ok=True)

    def ask(self, season: str, key: str, commands: dict[str, float], day: date | None = None) -> dict[str, Any]:
        """The state of this day: {"progress"} while it is made. Turned further, a day before it that nobody waits for any more is stopped."""
        with self.lock:
            job = self.jobs.get(key)
            if job and "error" in job:
                return self.jobs.pop(key)
            if job is None:
                if commands:
                    for other in self.jobs.values():
                        other["stop"] = other["stop"] or other["tried"]
                job = self.jobs[key] = {"progress": 0, "stop": False, "tried": bool(commands)}
                threading.Thread(target=self._make, args=(season, key, commands, job, day or date(YEAR, *SEASONS[season])), daemon=True, name="page-day").start()
            return {"progress": job["progress"]}

    def _make(self, season: str, key: str, commands: dict[str, float], job: dict[str, Any], day: date) -> None:
        run_id = None
        try:
            run_id = self.start({"clock_mode": "batch", "duration_s": 2 * 86400, "step_seconds": 60 * STEP_MIN, "config": {"start_at": (day - timedelta(days=1)).strftime("%m-%d")}, "inputs": commands})
            while (now := self.run(run_id))["status"] not in ("completed", "stopped", "failed") and not now.get("finished"):
                if job["stop"]:
                    self.stop(run_id)
                    raise InterruptedError("turned further")
                job["progress"] = round(now.get("progress_pct") or 0)
                time.sleep(0.3)
            if (now.get("progress_pct") or 0) < 100:
                raise RuntimeError(str(now.get("error") or f"the run ended as {now['status']}"))
            self.put(key, day_of(self.samples(run_id), now, season))
            with self.lock:
                self.jobs.pop(key, None)
        except Exception as exc:  # the page says it, and the next request tries again
            with self.lock:
                if isinstance(exc, InterruptedError):
                    self.jobs.pop(key, None)
                else:
                    job["error"] = f"{type(exc).__name__}: {exc}"[:300]
        finally:
            if run_id:
                self.forget(run_id)


def day_of(samples: list[dict], run: Mapping[str, Any], season: str) -> dict[str, Any]:
    """The second day of a run, a value every ten minutes from midnight to midnight."""
    rows = samples[-(1440 // STEP_MIN + 1):]
    if len(rows) < 1440 // STEP_MIN + 1:
        raise RuntimeError("the run left too few values")
    names = sorted({n for r in rows for n in r["values"]})
    tidy = lambda v: round(v, 2 if abs(v) >= 1 else 4) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    series = {n: [tidy(r["values"].get(n)) for r in rows] for n in names}
    for n, most in (run.get("largest_water_flow_kg_s") or {}).items():  # EnergyPlus has no valve: this is the share of the largest flow
        if n in series:
            series[n.removesuffix("water_flow_kg_s") + "valve_fraction"] = [None if x is None else round(min(1.0, max(0.0, x / most)), 3) for x in series[n]]
    return {"season": season, "date": rows[0]["ts"][:10], "step_min": STEP_MIN, "model_sha256": run["model_sha256"], "series": {n: s for n, s in series.items() if any(x is not None for x in s)}}


def commands(m: idf.Model, wanted: Mapping[str, Any]) -> dict[str, float]:
    """What a page asks for, {"room": [heat to, cool to]} in °C, as inputs of a run. Only thermostats, and only sensible numbers."""
    house = not profiles.house_missing(m)
    rooms = {z["id"].split(":", 1)[1] for z in graph.build(m)["zones"]}
    out = {}
    for room, pair in wanted.items():
        if room not in rooms:
            raise ValueError("there is no such room")
        if not (isinstance(pair, list) and len(pair) == 2 and all(type(x) in (int, float) and 10 <= x <= 35 for x in pair) and pair[1] - pair[0] >= 1):
            raise ValueError("heating must be at least 1 °C below cooling, both between 10 and 35 °C")
        out |= {name if house else f"{room}.{name}": round(value, 2) for name, value in zip(SETPOINTS, pair)}
    return out


def site_of(folder: Path) -> str:
    """A name that only this server has, made once and kept beside its data. Two shops with the same model have two servers, and their readings must not mix."""
    path = folder / "site_id.txt"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with open(path, "x", encoding="utf-8") as file:
            file.write(uuid.uuid4().hex[:8])
    except FileExistsError:
        pass
    return path.read_text(encoding="utf-8").strip()


def package(m: idf.Model, page: Mapping[str, Any], weather_sha256: str | None, result: Mapping[str, Any], step_minutes: int = EDGE_STEP_MIN, site: str = "") -> dict[str, Any]:
    """The building file: all that an edge device needs to draw this building and to talk about it, with or without this server."""
    rooms = "|".join(sorted(z["id"] for z in page["zones"]))  # with the rooms, because many models are called Building. Another calibration does not change it
    header = {**link_header(m, step_minutes), "building": f"{graph.slug(str(page['name'])) or 'building'}-{hashlib.sha256(rooms.encode()).hexdigest()[:8]}{site and '-' + site}"}
    return {"format": FORMAT, "id": graph.slug(str(page["name"])) or "building", "name": page["name"], "made": datetime.now(timezone.utc).isoformat(timespec="seconds"), "model_sha256": page["sha256"], "weather_sha256": weather_sha256,
            "calibration": {k: result.get(k) for k in ("state", "made_up", "fuel", "nmbe", "cvrmse")}, "points": sensors(header), "link": header, "model": dict(page)}
