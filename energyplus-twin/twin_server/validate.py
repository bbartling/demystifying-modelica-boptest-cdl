"""Checks of a model text that need no simulation. Every finding says what is wrong, where, and what to do about it.

Severity: error (EnergyPlus or this service can not use the model), warning (it runs, and an engineer should look), info.
A finding never changes the text. What only a simulation can show is in checks.py.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from . import idf
from .idf import Item, Model, Schema

# Objects that run other code or read other files. The text of a model may come from anyone.
CODE = ("pythonplugin:", "externalinterface")
# Position of the file name after the type; used when there is no schema to look for it.
FILES = {"schedule:file": 2, "schedule:file:shading": 0, "construction:windowdatafile": 1, "table:independentvariable": 7, "table:lookup": 7,
         "coil:dx:ashrae205:performance": 1, "chiller:electric:ashrae205": 1}
AUTO = ("autosize", "autocalculate")  # EnergyPlus reads the two words as one
SURFACES = ("BuildingSurface:Detailed", "Wall:Detailed", "RoofCeiling:Detailed", "Floor:Detailed", "Wall:Exterior", "Wall:Adiabatic", "Wall:Underground",
            "Wall:Interzone", "Roof", "Ceiling:Adiabatic", "Ceiling:Interzone", "Floor:GroundContact", "Floor:Adiabatic", "Floor:Interzone")
SUPPORTED = "26.1"  # used when the schema of the installation is not there
LIMIT = 200  # findings of one kind of problem in a report


class Report:
    def __init__(self):
        self.findings: list[dict[str, Any]] = []
        self.count: Counter = Counter()

    def add(self, severity: str, code: str, message: str, advice: str, item: Item | None = None, field: str | None = None) -> None:
        self.count[severity] += 1
        if sum(f["code"] == code for f in self.findings) < LIMIT:
            self.findings.append({"severity": severity, "code": code, "message": message, "recommendation": advice,
                                  "object": item.kind if item else None, "name": item.get(0) or None if item else None, "field": field,
                                  "line": item.line if item else None})

    def public(self) -> dict[str, Any]:
        order = {"error": 0, "warning": 1, "info": 2}
        return {"ok": not self.count["error"], "errors": self.count["error"], "warnings": self.count["warning"],
                "findings": sorted(self.findings, key=lambda f: (order[f["severity"]], f["line"] or 0))}


def check(text: str, root: Path | None, epw: Path | None = None) -> dict[str, Any]:
    """All checks. Without an installed EnergyPlus the schema checks are left out, and the answer says so."""
    report = Report()
    sch = idf.schema(root) if root else None
    try:
        model = Model(text, sch)
    except ValueError as exc:
        report.add("error", "syntax", str(exc), "End every object with a semicolon and separate fields with commas.")
        return {**report.public(), "schema": None, "summary": None}
    _structure(model, report)
    _safety(model, report)
    if not _version(model, sch.version if sch else SUPPORTED, report):
        pass  # other versions have other fields; more findings would mislead
    elif sch is None:
        report.add("info", "no-schema", "Energy+.schema.epJSON was not found, so fields, limits and references were not checked",
                   "Set ENERGYPLUS_DIR to a complete EnergyPlus folder.")
    else:
        known = _fields(model, sch, report)
        if known:
            _references(model, sch, report)
            _geometry(model, report)
            _hvac(model, report)
            if epw is not None:
                _weather(model, report, epw)
    return {**report.public(), "schema": {"energyplus": sch.version, "sha256": sch.sha256} if sch else None, "summary": summary(model),
            "fingerprint": idf.fingerprint(model.items)}


def summary(model: Model) -> dict[str, Any]:
    count = Counter(i.kind.casefold() for i in model.items)
    return {"objects": len(model.items), "types": len(count), "zones": count["zone"], "surfaces": sum(count[k.casefold()] for k in SURFACES),
            "windows_and_doors": count["fenestrationsurface:detailed"] + count["window"] + count["door"], "air_loops": count["airloophvac"],
            "plant_loops": count["plantloop"], "timesteps_per_hour": (model.one("Timestep") or Item("", [], [], 0, 0, 0)).get(0, "6")}


def _version(model: Model, wanted: str, report: Report) -> bool:
    found = model.one("Version")
    if found is None or ".".join(found.get(0).split(".")[:2]) == wanted:
        return True
    report.add("error", "version", f"the model is for EnergyPlus {found.get(0) or 'unknown'} and this service runs {wanted}",
               f"Convert it with IDFVersionUpdater of EnergyPlus {wanted} and check the results again.", found)
    return False


def _structure(model: Model, report: Report) -> None:
    for kind, advice in (("Version", "Add 'Version,26.1;'."), ("Building", "Add a Building object."), ("GlobalGeometryRules", "Add GlobalGeometryRules."),
                         ("RunPeriod", "")):
        found = list(model.all(kind))
        if not found and kind == "RunPeriod":
            report.add("info", "no-run-period", "there is no RunPeriod", "Nothing to do for live runs, which use a period of their own. A year of results needs one.")
        elif not found:
            report.add("error", "missing-object", f"there is no {kind} object", advice)
        elif len(found) > 1 and kind != "RunPeriod":
            report.add("error", "repeated-object", f"{kind} appears {len(found)} times", "Keep one.", found[1])
        elif len(found) > 1:
            report.add("info", "several-run-periods", f"{len(found)} RunPeriod objects; a run uses one period of its own", "Nothing to do.", found[1])
    templates = [i for i in model.items if i.kind.casefold().startswith("hvactemplate:")]
    if templates:
        report.add("error", "needs-expansion", f"{len(templates)} HVACTemplate objects; EnergyPlus reads them only after ExpandObjects",
                   "Run ExpandObjects of the same EnergyPlus version and import expanded.idf.", templates[0])
    if not list(model.all("Zone")):
        report.add("error", "missing-object", "there is no Zone object", "Add at least one zone with surfaces.")
    step = model.one("Timestep")
    if step is None:
        report.add("info", "default-timestep", "there is no Timestep, so EnergyPlus uses 6 per hour", "Live runs use 60 per hour.")
    elif step.get(0, "6") != "60":
        report.add("info", "timestep-changes", f"the model uses {step.get(0, '6')} timesteps per hour and live runs use 60",
                   "Check that the calibration also holds at 60 steps per hour.", step)


def require_safe(text: str) -> None:
    """The last check before a text reaches the engine, also for a model that was stored by an older version."""
    report = Report()
    _safety(Model(text), report)
    if report.findings:
        raise ValueError("; ".join(f["message"] for f in report.findings[:3]))


def _safety(model: Model, report: Report) -> None:
    for item in model.items:
        kind = item.kind.casefold()
        if kind.startswith(CODE):
            report.add("error", "runs-code", f"{item.kind} starts other code inside the simulation", "Remove it. This service never runs code that comes with a model.", item)
        places = {FILES[kind]} if kind in FILES else set()
        if model.sch and model.sch.name(kind):
            fields = model.sch.objects[model.sch.name(kind)]["legacy_idd"]["fields"]
            places |= {i for i, key in enumerate(fields) if key.endswith("file_name")}
        for index in sorted(places):
            if item.get(index):
                report.add("error", "reads-file", f"{item.kind} reads {item.get(index)[:80]!r}", "Put the values into the model, for example with Schedule:Compact.", item)


def _fields(model: Model, sch: Schema, report: Report) -> bool:
    names: dict[tuple[str, str], Item] = {}
    singles: Counter = Counter()
    for item in model.items:
        kind = sch.name(item.kind)
        if kind is None:
            report.add("error", "unknown-object", f"EnergyPlus {sch.version} has no object {item.kind}", "Check the spelling, or convert the model to this version.", item)
            continue
        spec, body = sch.objects[kind], sch.body(kind)
        singles[kind] += 1
        if spec.get("maxProperties") == 1 and singles[kind] == 2:
            report.add("error", "repeated-object", f"{kind} may appear once", "Keep one.", item)
        if "name" in spec and isinstance(spec["name"], dict):
            key = (kind, item.get(0).casefold())
            if item.get(0) and key in names:
                report.add("error", "duplicate-name", f"{kind} {item.get(0)!r} is already on line {names[key].line}", "Give every object of a type its own name.", item)
            names.setdefault(key, item)
            if not item.get(0) and spec["name"].get("is_required"):
                report.add("error", "missing-field", f"{kind} has no name", "Give it a name.", item, "Name")
        filled = set()
        for i, value in enumerate(item.fields):
            place = sch.field_at(kind, i)
            if place is None:
                report.add("error", "too-many-fields", f"{kind} has {len(item.fields)} fields and EnergyPlus reads {i}", "Remove the extra fields.", item)
                break
            key, fs, group = place
            if value != "":
                if group is None:
                    filled.add(key)
                problem = _value(value, fs)
                if problem:
                    report.add("error", "bad-value", f"{sch.label(kind, key)} of {kind} is {value!r}: {problem}", "Use a value that the field allows.", item, sch.label(kind, key))
        for key in body.get("required", ()):
            if key not in filled and key in spec["legacy_idd"]["fields"] and "default" not in body["properties"].get(key, {}):
                report.add("error", "missing-field", f"{kind} needs {sch.label(kind, key)}", "Fill in the field.", item, sch.label(kind, key))
    return True


def _value(text: str, spec: dict) -> str | None:
    """None when one of the allowed forms fits, else the reason."""
    reason = None
    for form in idf.variants(spec):
        kind = form.get("type")
        if kind in ("number", "integer"):
            n = idf.number(text)
            if n is None or not math.isfinite(n):
                reason = reason or "a number is needed"
            elif kind == "integer" and n != int(n):
                reason = "a whole number is needed"
            elif "minimum" in form and n < form["minimum"]:
                reason = f"the lowest value is {form['minimum']:g}"
            elif "exclusiveMinimum" in form and n <= form["exclusiveMinimum"]:
                reason = f"it must be above {form['exclusiveMinimum']:g}"
            elif "maximum" in form and n > form["maximum"]:
                reason = f"the highest value is {form['maximum']:g}"
            elif "exclusiveMaximum" in form and n >= form["exclusiveMaximum"]:
                reason = f"it must be below {form['exclusiveMaximum']:g}"
            else:
                return None
        elif "enum" in form:
            if any(str(c).casefold() == text.casefold() or (text.casefold() in AUTO and str(c).casefold() in AUTO) for c in form["enum"]):
                return None
            choices = [str(c) for c in form["enum"] if c != ""]
            reason = reason or "choose from " + ", ".join(choices[:12]) + (" and others" if len(choices) > 12 else "")
        else:
            return None
    return reason


def _references(model: Model, sch: Schema, report: Report) -> None:
    groups: dict[str, set[str]] = defaultdict(set)
    for item in model.items:
        kind = sch.name(item.kind)
        if kind is None:
            continue
        spec = sch.objects[kind]
        for i, value in enumerate(item.fields):
            if not value or (place := sch.field_at(kind, i)) is None:
                continue
            for group in place[1].get("reference", ()):
                groups[group].add(value.casefold())
        for group in (spec["name"].get("reference-class-name", ()) if isinstance(spec.get("name"), dict) else ()):
            groups[group].add(kind.casefold())
    # Some names that EnergyPlus accepts are missing from the lists of its own schema, and some it makes itself.
    named = {i.get(0).casefold() for i in model.items}
    for item in model.items:
        kind = sch.name(item.kind)
        if kind is None:
            continue
        for i, value in enumerate(item.fields):
            if not value or (place := sch.field_at(kind, i)) is None:
                continue
            key, fs, _ = place
            for form in idf.variants(fs):
                wanted = form.get("object_list")
                if not wanted:
                    continue
                if any(str(c).casefold() == value.casefold() for v in idf.variants(fs) for c in v.get("enum", ())) or (idf.is_numeric(fs) and idf.number(value) is not None):
                    break
                if not any(value.casefold() in groups[g] for g in wanted) and value.casefold() not in named and not value.casefold().endswith("-remainder"):
                    severity = "error" if key in sch.body(kind).get("required", ()) else "warning"
                    report.add(severity, "unknown-reference", f"{sch.label(kind, key)} of {kind} names {value!r}, which is not in the model",
                               "Add the object or correct the name.", item, sch.label(kind, key))
                break


def vertices(model: Model, item: Item) -> list[tuple[float, float, float]]:
    rows = next((v for v in model.row(item).values() if isinstance(v, list)), [])
    out = []
    for row in rows:
        numbers = [idf.number(v) for v in row.values()]
        if len(numbers) == 3 and None not in numbers:
            out.append(tuple(numbers))
    return out


def newell(points: list[tuple[float, float, float]]) -> tuple[float, float, float]:
    """Normal vector with the length of twice the area; right for every flat polygon, also a concave one."""
    x = y = z = 0.0
    for (ax, ay, az), (bx, by, bz) in zip(points, points[1:] + points[:1]):
        x, y, z = x + (ay - by) * (az + bz), y + (az - bz) * (ax + bx), z + (ax - bx) * (ay + by)
    return x, y, z


def _geometry(model: Model, report: Report) -> None:
    zones = {z.get(0).casefold(): z for z in model.all("Zone")}
    seen: Counter = Counter()
    surfaces = {s.get(0).casefold(): s for s in model.all("BuildingSurface:Detailed")}
    for item in model.all(*SURFACES):
        seen[model.row(item).get("zone_name", "").casefold()] += 1
    for item in surfaces.values():
        points = vertices(model, item)
        declared = idf.number(model.value(item, "number_of_vertices"))
        if len(points) < 3:
            report.add("error", "too-few-vertices", f"{item.get(0)!r} has {len(points)} vertices", "Give at least three.", item)
            continue
        if declared is not None and int(declared) != len(points):
            report.add("error", "vertex-count", f"{item.get(0)!r} declares {int(declared)} vertices and lists {len(points)}", "Correct the number.", item)
        normal = newell(points)
        size = math.sqrt(sum(c * c for c in normal))
        if size / 2 < 1e-3:
            report.add("error", "no-area", f"{item.get(0)!r} has no area", "Correct its vertices.", item)
            continue
        off = max(abs(sum((p[i] - points[0][i]) * normal[i] for i in range(3)) / size) for p in points)
        if off > 0.05:
            report.add("warning", "not-flat", f"{item.get(0)!r} is {off:.2f} m out of plane", "Split it or move the vertices into one plane.", item)
        boundary = model.value(item, "outside_boundary_condition").casefold()
        other = model.value(item, "outside_boundary_condition_object").casefold()
        if boundary == "surface" and other in surfaces and other != item.get(0).casefold():
            back = model.value(surfaces[other], "outside_boundary_condition_object").casefold()
            if back != item.get(0).casefold():
                report.add("warning", "unpaired-surface", f"{item.get(0)!r} faces {surfaces[other].get(0)!r}, which does not face it back", "Make both name each other.", item)
    for name, zone in zones.items():
        if not seen[name] and not any(model.row(s).get("zone_name", "").casefold() == name for s in model.all("Space")):
            report.add("warning", "zone-without-surfaces", f"the zone {zone.get(0)!r} has no surfaces", "Add its surfaces or remove it.", zone)


def _hvac(model: Model, report: Report) -> None:
    controlled = {i.get(1).casefold() for i in model.all("ZoneControl:Thermostat")}
    lists = {z.get(0).casefold(): [v.casefold() for v in z.fields[1:] if v] for z in model.all("ZoneList")}
    controlled |= {z for name in list(controlled) for z in lists.get(name, ())}
    connected = {i.get(0).casefold(): i for i in model.all("ZoneHVAC:EquipmentConnections")}
    for name, item in connected.items():
        if name not in controlled:
            report.add("warning", "equipment-without-thermostat", f"the zone {item.get(0)!r} has equipment and no thermostat", "Add ZoneControl:Thermostat.", item)
    if not connected:
        report.add("info", "no-equipment", "no zone has HVAC equipment, so only free-floating temperatures can be simulated", "Nothing to do for an envelope study.")
    for item in model.items:
        if item.kind.casefold().startswith("airterminal:"):
            row = model.row(item)
            if str(row.get("reheat_coil_object_type") or "").casefold() in ("coil:heating:electric", "coil:heating:fuel") and row.get("maximum_reheat_air_temperature", 35.0) in (None, ""):
                report.add("warning", "no-reheat-limit", f"{item.get(0)!r} has no Maximum Reheat Air Temperature, so EnergyPlus may heat a small air flow far beyond what a real coil allows",
                           "Enter the limit of the installed coil, often 32 to 40 °C. It also changes autosized air flows.", item, "Maximum Reheat Air Temperature")
        if item.kind.casefold().startswith("coil:"):
            row = model.row(item)
            nodes = [v.casefold() for k, v in row.items() if isinstance(v, str) and v and k in ("air_inlet_node_name", "air_outlet_node_name")]
            if len(nodes) == 2 and nodes[0] == nodes[1]:
                report.add("error", "same-node", f"air enters and leaves {item.get(0)!r} at one node", "Give inlet and outlet their own nodes.", item)


def read_epw(epw: Path) -> dict[str, Any]:
    """Header and size of a weather file, with the problems that would spoil a run."""
    lines = epw.read_text(encoding="utf-8", errors="replace").splitlines()
    head = lines[0].split(",") if lines else []
    if len(head) < 10 or head[0] != "LOCATION":
        raise ValueError(f"{epw.name} has no LOCATION header, so it is not an EPW file")
    data = [line.split(",") for line in lines[8:] if line.strip()]
    problems = []
    if len(data) % 24 or len(data) < 24 or any(len(r) < 32 for r in data):
        problems.append(f"{len(data)} complete hours were expected in whole days with at least 32 columns")
    leap = next((line.split(",")[1].strip() for line in lines[:8] if line.upper().startswith("HOLIDAYS/DAYLIGHT")), "No")
    dst = next((line.split(",")[2:4] for line in lines[:8] if line.upper().startswith("HOLIDAYS/DAYLIGHT")), ["0", "0"])
    missing = {name: sum(1 for r in data if len(r) > col and idf.number(r[col].strip()) in (flag, None)) for name, col, flag in
               (("dry_bulb", 6, 99.9), ("dew_point", 7, 99.9), ("humidity", 8, 999.0), ("pressure", 9, 999999.0), ("direct_normal", 14, 9999.0), ("diffuse_horizontal", 15, 9999.0), ("wind_speed", 21, 999.0))}
    years = sorted({r[0] for r in data})
    if not all(math.isfinite(float(v)) for v in head[6:10]):
        raise ValueError(f"{epw.name} has a LOCATION that is not a place")
    return {"city": head[1], "latitude": float(head[6]), "longitude": float(head[7]), "utc_offset_h": float(head[8]), "elevation_m": float(head[9]), "source": head[4],
            "hours": len(data), "records_per_hour": lines[7].split(",")[2].strip() if len(lines) > 7 else None, "leap_year": leap, "daylight_saving": [d.strip() for d in dst],
            "years": years, "typical_year": len(years) > 1, "missing": {k: v for k, v in missing.items() if v}, "problems": problems}


def _weather(model: Model, report: Report, epw: Path) -> None:
    try:
        facts = read_epw(epw)
    except (OSError, ValueError) as exc:
        report.add("error", "weather-file", str(exc), "Give an EPW file.")
        return
    for problem in facts["problems"]:
        report.add("error", "weather-file", f"{epw.name}: {problem}", "Repair or replace the weather file.")
    for name, count in facts["missing"].items():
        report.add("warning", "weather-gap", f"{epw.name} marks {count} hours of {name} as missing", "EnergyPlus fills them; do not compare those hours with measurements.")
    site = model.one("Site:Location")
    if site is None:
        return
    lat, lon, tz = (idf.number(model.value(site, k)) for k in ("latitude", "longitude", "time_zone"))
    if None not in (lat, lon):
        # Distance on the globe; a degree of longitude is short in the north.
        a, b, c = math.radians(lat), math.radians(facts["latitude"]), math.radians((lon or 0) - facts["longitude"])
        km = 6371 * math.acos(max(-1.0, min(1.0, math.sin(a) * math.sin(b) + math.cos(a) * math.cos(b) * math.cos(c))))
        if km > 100:
            report.add("warning", "weather-far", f"the weather station {facts['city']} is {km:.0f} km from the building", "Use weather of a nearer station.", site)
    if tz is not None and tz != facts["utc_offset_h"]:
        report.add("warning", "weather-timezone", f"the building uses UTC{tz:+g} and the weather file UTC{facts['utc_offset_h']:+g}", "EnergyPlus uses the weather file. Correct Site:Location.", site)
