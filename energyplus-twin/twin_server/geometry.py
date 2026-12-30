"""The shape of a building as data: zones, surfaces, windows and shading with world vertices in metres, read from the model text.

World coordinates follow EnergyPlus: x east, y north, z up. A vertex order is counterclockwise seen from outside, so the normal of a
surface points out of its zone. What can not be drawn is listed with the reason and is never guessed.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from typing import Any

from . import enclosure, graph, idf
from .idf import Item, Model
from .validate import newell, vertices

FORMAT = "twin-geometry/v1"
MAX_SURFACES = 12000  # surfaces, windows and shading together
MAX_UNSUPPORTED = 200
TOLERANCE = 0.0127  # m, the distance below which EnergyPlus takes two vertices for one
LEVEL = 0.5  # m, floors closer than this are one storey
DETAILED = {"buildingsurface:detailed": None, "wall:detailed": "Wall", "roofceiling:detailed": "Roof", "floor:detailed": "Floor"}
# type -> (surface type, outside boundary condition). Interzone ones take theirs from the object they name.
SIMPLE = {"wall:exterior": ("Wall", "Outdoors"), "wall:adiabatic": ("Wall", "Adiabatic"), "wall:underground": ("Wall", "Ground"), "wall:interzone": ("Wall", None),
          "roof": ("Roof", "Outdoors"), "ceiling:adiabatic": ("Ceiling", "Adiabatic"), "ceiling:interzone": ("Ceiling", None),
          "floor:groundcontact": ("Floor", "Ground"), "floor:adiabatic": ("Floor", "Adiabatic"), "floor:interzone": ("Floor", None)}
OPENINGS = {"window": "Window", "door": "Door", "glazeddoor": "GlazedDoor", "window:interzone": "Window", "door:interzone": "Door", "glazeddoor:interzone": "GlazedDoor"}
SHADING = ("shading:site", "shading:building", "shading:site:detailed", "shading:building:detailed", "shading:zone:detailed")
ON_WINDOWS = ("shading:overhang", "shading:overhang:projection", "shading:fin", "shading:fin:projection")
NOT_DRAWN = {"geometrytransform": "it moves the vertices of the whole building and is not applied here, so the drawing has the shape before it",
             "internalmass": "it has an area and no shape", "shadingproperty:reflectance": None}

Vector = tuple[float, float, float]


def _sub(a: Vector, b: Vector) -> Vector:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _dot(a: Vector, b: Vector) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vector, b: Vector) -> Vector:
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def _unit(a: Vector) -> Vector:
    size = math.sqrt(_dot(a, a))
    return (a[0] / size, a[1] / size, a[2] / size) if size else (0.0, 0.0, 0.0)


def _along(origin: Vector, *steps: tuple[float, Vector]) -> Vector:
    return tuple(origin[i] + sum(k * v[i] for k, v in steps) for i in range(3))  # type: ignore[return-value]


def _turn(x: float, y: float, degrees: float) -> tuple[float, float]:
    """Turned clockwise seen from above, the sense of a north axis."""
    c, s = math.cos(math.radians(-degrees)), math.sin(math.radians(-degrees))
    return x * c - y * s, x * s + y * c


def facing(points: list[Vector]) -> tuple[float, float | None, float]:
    """(area in m2, azimuth clockwise from north or None for a horizontal one, tilt from facing up)."""
    n = newell(points)
    size = math.sqrt(_dot(n, n))
    if size < 1e-9:
        return 0.0, None, 0.0
    tilt = math.degrees(math.acos(max(-1.0, min(1.0, n[2] / size))))
    azimuth = None if math.hypot(n[0], n[1]) < size * 0.01 else round(math.degrees(math.atan2(n[0], n[1])) % 360, 2) % 360
    return size / 2, azimuth, round(tilt, 2)


class _Refused(ValueError):
    pass


class _Reader:
    def __init__(self, model: Model):
        self.model = model
        self.unsupported: list[dict[str, str]] = []
        self.left_out = 0
        rules = model.one("GlobalGeometryRules")
        word = lambda i, default: (rules.get(i, default) if rules else default).casefold()
        self.start = word(0, "UpperLeftCorner")
        self.clockwise = word(1, "Counterclockwise") == "clockwise"
        self.world = word(2, "Relative") in ("world", "worldcoordinatesystem", "absolute")
        self.world_rect = word(4, "Relative") in ("world", "worldcoordinatesystem", "absolute")
        building = model.one("Building")
        self.building = building.get(0) if building else None
        self.solar = model.value(building, "solar_distribution", "FullExterior").casefold() if building else ""
        self.north = self.number(building, "north_axis", 0.0) if building else 0.0
        extra = model.one("Compliance:Building")
        self.rotation = self.number(extra, "building_rotation_for_appendix_g", 0.0) if extra else 0.0
        lists = {i.get(0).casefold(): [f.casefold() for f in i.fields[1:] if f] for i in model.all("ZoneList")}
        groups: dict[str, float] = {}
        for item in model.all("ZoneGroup"):
            for zone in lists.get(item.get(1).casefold(), ()):
                groups[zone] = self.number(item, "zone_list_multiplier", 1.0)
        self.zones: dict[str, dict[str, Any]] = {}
        for item in model.all("Zone"):
            get = lambda key, default, item=item: self.number(item, key, default)
            self.zones[item.get(0).casefold()] = {
                "name": item.get(0), "origin": [get("x_origin", 0.0), get("y_origin", 0.0), get("z_origin", 0.0)], "relative_north": get("direction_of_relative_north", 0.0),
                "multiplier": get("multiplier", 1.0) or 1.0, "list_multiplier": groups.get(item.get(0).casefold(), 1.0),
                "volume": get("volume", 0.0), "floor_area": get("floor_area", 0.0), "height": get("ceiling_height", 0.0)}
        self.spaces = {i.get(0).casefold(): (i.get(0), i.get(1).casefold()) for i in model.all("Space")}
        self.surfaces: dict[str, dict[str, Any]] = {}
        self.openings: dict[str, dict[str, Any]] = {}
        self.shading: list[dict[str, Any]] = []

    def number(self, item: Item, key: str, default: float) -> float:
        value = idf.number(self.model.value(item, key))
        return default if value is None else value

    def required(self, item: Item, key: str, default: float | None = None) -> float:
        text = self.model.value(item, key)
        value = idf.number(text) if text else default
        if value is None or not math.isfinite(value):
            raise _Refused(f"{self.model.sch.label(item.kind, key)} is not a number")
        return value

    def refuse(self, item: Item, why: str) -> None:
        if len(self.unsupported) < MAX_UNSUPPORTED:
            self.unsupported.append({"object": item.kind, "name": item.get(0), "why": why})
        else:
            self.left_out += 1

    # --- coordinates ---------------------------------------------------------------------------
    def place(self, point: Vector, zone: dict[str, Any] | None, world: bool, building: bool = True) -> Vector:
        """A vertex as written to world coordinates."""
        x, y, z = point
        if not world:
            if zone is not None:
                x, y = _turn(x, y, zone["relative_north"])
                x, y, z = x + zone["origin"][0], y + zone["origin"][1], z + zone["origin"][2]
            if building:
                x, y = _turn(x, y, self.north + self.rotation)
        elif building and self.rotation:
            x, y = _turn(x, y, self.rotation)
        return x, y, z

    def written(self, item: Item) -> list[Vector]:
        """Vertices as written, counterclockwise from the starting corner of the rules."""
        if item.kind.casefold() == "fenestrationsurface:detailed":
            points = []
            for n in range(1, 5):
                xyz = [self.model.value(item, f"vertex_{n}_{a}_coordinate") for a in "xyz"]
                if not any(xyz):
                    break
                if None in (numbers := [idf.number(v) for v in xyz]):
                    raise _Refused(f"vertex {n} is not three numbers")
                points.append(tuple(numbers))
        else:
            points = vertices(self.model, item)
            declared = idf.number(self.model.value(item, "number_of_vertices"))
            if declared is not None and 3 <= declared < len(points):
                points = points[:int(declared)]
        if len(points) < 3:
            raise _Refused("it has fewer than three complete vertices")
        if not all(math.isfinite(v) for p in points for v in p):
            raise _Refused("a vertex is not a finite number")
        return [points[0], *points[:0:-1]] if self.clockwise else points

    def corner(self, count: int) -> int:
        """Which of the counterclockwise vertices EnergyPlus takes as the lower left one."""
        return {"upperleftcorner": 1, "lowerleftcorner": 0, "lowerrightcorner": count - 1, "upperrightcorner": count - 2}.get(self.start, 1) % count

    def rectangle(self, item: Item, zone: dict[str, Any] | None, world: bool, height_key: str, tilt_default: float, building: bool = True) -> list[Vector]:
        """Vertices of a surface given by azimuth, tilt, lower left corner, length and height; from the upper left corner."""
        azimuth, tilt = self.required(item, "azimuth_angle"), self.required(item, "tilt_angle", tilt_default)
        corner = tuple(self.required(item, f"starting_{a}_coordinate", 0.0) for a in "xyz")
        length, height = self.required(item, "length"), self.required(item, height_key)
        if length <= 0 or height <= 0:
            raise _Refused("length and height must be more than zero")
        if not world:
            azimuth += (self.north if building else 0.0) + (zone["relative_north"] if zone else 0.0)
        azimuth += self.rotation if building else 0.0
        a, t = math.radians(azimuth), math.radians(tilt)
        origin = self.place(corner, zone, world, building)  # type: ignore[arg-type]
        right = (-math.cos(a), math.sin(a), 0.0)
        up = (-math.cos(t) * math.sin(a), -math.cos(t) * math.cos(a), math.sin(t))
        return [_along(origin, (height, up)), origin, _along(origin, (length, right)), _along(origin, (length, right), (height, up))]

    # --- objects -------------------------------------------------------------------------------
    def zone_of(self, item: Item) -> tuple[dict[str, Any], str | None]:
        name, space = self.model.value(item, "zone_name").casefold(), None
        if item.kind.casefold() in SIMPLE or item.kind.casefold() in DETAILED:
            given = self.model.value(item, "space_name").casefold()
            if given in self.spaces:
                space = self.spaces[given][0]
                name = name or self.spaces[given][1]
        if name not in self.zones and name in self.spaces:
            space, name = self.spaces[name][0], self.spaces[name][1]
        if name not in self.zones:
            raise _Refused("its zone does not exist")
        return self.zones[name], space

    def add_surface(self, item: Item) -> None:
        kind = item.kind.casefold()
        zone, space = self.zone_of(item)
        if kind in SIMPLE:
            type_, boundary = SIMPLE[kind]
            other = self.model.value(item, "outside_boundary_condition_object") if kind.endswith("interzone") else ""
            if boundary is None:
                boundary = "Zone" if other.casefold() in self.zones else "Surface"
            sun = "SunExposed" if boundary == "Outdoors" else "NoSun"
            points = self.rectangle(item, zone, self.world_rect, "height" if kind.startswith("wall") else "width", 90.0 if type_ == "Wall" else 180.0 if type_ == "Floor" else 0.0)
            lower_left, over = 1, None
        else:
            type_ = DETAILED[kind] or self.model.value(item, "surface_type").title()
            boundary = self.model.value(item, "outside_boundary_condition")
            other = self.model.value(item, "outside_boundary_condition_object")
            sun = self.model.value(item, "sun_exposure", "SunExposed")
            points = [self.place(p, zone, self.world) for p in self.written(item)]
            lower_left, over = self.corner(len(points)), None
            _, _, tilt = facing(points)
            if (type_ == "Floor" and tilt < 5) or (type_ in ("Roof", "Ceiling") and tilt > 175):
                points, lower_left = points[::-1], len(points) - 1 - lower_left  # EnergyPlus turns these over and says so in its error file
                over = True
        if item.get(0).casefold() in self.surfaces:
            raise _Refused("another surface has the same name")
        self.surfaces[item.get(0).casefold()] = {
            "name": item.get(0), "type": type_, "zone": zone["name"], "space": space, "construction": self.model.value(item, "construction_name"),
            "boundary": boundary, "boundary_object": other or None, "sun": sun, "points": points, "lower_left": lower_left, "object": item.kind, "turned_over": over}

    def frame(self, host: dict[str, Any]) -> tuple[Vector, Vector, Vector]:
        """(lower left corner, unit vector to the right, unit vector up) of a surface seen from outside."""
        p, i = host["points"], host["lower_left"]
        origin, right = p[i], _unit(_sub(p[(i + 1) % len(p)], p[i]))
        up = _sub(p[i - 1], origin)
        return origin, right, _unit(_along(up, (-_dot(up, right), right)))

    def add_opening(self, item: Item) -> None:
        kind = item.kind.casefold()
        host = self.surfaces.get(self.model.value(item, "building_surface_name").casefold())
        if host is None:
            raise _Refused("its base surface does not exist or is not drawn")
        zone = self.zones[host["zone"].casefold()]
        if kind in OPENINGS:
            type_ = OPENINGS[kind]
            x, z = self.required(item, "starting_x_coordinate"), self.required(item, "starting_z_coordinate")
            length, height = self.required(item, "length"), self.required(item, "height")
            if length <= 0 or height <= 0:
                raise _Refused("length and height must be more than zero")
            origin, right, up = self.frame(host)
            points = [_along(origin, (x + a, right), (z + b, up)) for a, b in ((0, height), (0, 0), (length, 0), (length, height))]
            lower_left = 1
        else:
            type_ = self.model.value(item, "surface_type").title().replace("Glazeddoor", "GlazedDoor")
            points = [self.place(p, zone, self.world) for p in self.written(item)]
            lower_left = self.corner(len(points))
        other = self.model.value(item, "outside_boundary_condition_object") if kind not in ("window", "door", "glazeddoor") else ""
        if item.get(0).casefold() in self.openings:
            raise _Refused("another opening has the same name")
        self.openings[item.get(0).casefold()] = {
            "name": item.get(0), "type": type_, "parent": host["name"], "zone": host["zone"], "construction": self.model.value(item, "construction_name"),
            "boundary_object": other or None, "multiplier": self.number(item, "multiplier", 1.0) or 1.0, "points": points, "lower_left": lower_left}

    def shade(self, item: Item, points: list[Vector], name: str | None = None, **more: Any) -> None:
        self.shading.append({"name": name or item.get(0), "type": item.kind, "points": points, **more})

    def add_shading(self, item: Item) -> None:
        kind = item.kind.casefold()
        if kind in ("shading:site", "shading:building"):
            own = kind == "shading:building"
            self.shade(item, self.rectangle(item, None, self.world_rect, "height", 90.0, building=own))
            return
        zone, base = None, None
        if kind == "shading:zone:detailed":
            base = self.surfaces.get(self.model.value(item, "base_surface_name").casefold())
            if base is None:
                raise _Refused("its base surface does not exist or is not drawn")
            zone = self.zones[base["zone"].casefold()]
        own = kind != "shading:site:detailed"
        points = [self.place(p, zone, self.world if own else True, building=own) for p in self.written(item)]
        self.shade(item, points, parent=base["name"] if base else None)

    def add_window_shading(self, item: Item) -> None:
        kind = item.kind.casefold()
        window = self.openings.get(self.model.value(item, "window_or_door_name").casefold())
        if window is None:
            raise _Refused("its window or door does not exist or is not drawn")
        origin, right, up = self.frame(window)
        out = _unit(newell(window["points"]))
        width = max(_dot(_sub(p, origin), right) for p in window["points"])
        height = max(_dot(_sub(p, origin), up) for p in window["points"])
        flat = lambda x, z, depth=0.0: _along(origin, (x, right), (z, up), (depth, out))
        if kind.startswith("shading:overhang"):
            z = height + self.required(item, "height_above_window_or_door", 0.0)
            tilt = math.radians(self.required(item, "tilt_angle_from_window_door", 90.0))
            left = -self.required(item, "left_extension_from_window_door_width", 0.0)
            right_end = width + self.required(item, "right_extension_from_window_door_width", 0.0)
            depth = self.required(item, "depth", 0.0) if kind == "shading:overhang" else height * self.required(item, "depth_as_fraction_of_window_door_height", 0.0)
            if depth > 0:
                edge = (depth * math.cos(tilt), depth * math.sin(tilt))
                self.shade(item, [flat(left, z), flat(left, z + edge[0], edge[1]), flat(right_end, z + edge[0], edge[1]), flat(right_end, z)], parent=window["parent"])
            return
        for side, sign, edge_x in (("left", -1.0, 0.0), ("right", 1.0, width)):
            x = edge_x + sign * self.required(item, f"{side}_extension_from_window_door", 0.0)
            top = height + self.required(item, f"{side}_distance_above_top_of_window", 0.0)
            bottom = -self.required(item, f"{side}_distance_below_bottom_of_window", 0.0)
            tilt = math.radians(self.required(item, f"{side}_tilt_angle_from_window_door", 90.0))
            depth = (self.required(item, f"{side}_depth", 0.0) if kind == "shading:fin"
                     else width * self.required(item, f"{side}_depth_as_fraction_of_window_door_width", 0.0))
            if depth > 0:
                x2 = x + depth * math.cos(tilt)
                d = depth * math.sin(tilt)
                self.shade(item, [flat(x, top), flat(x, bottom), flat(x2, bottom, d), flat(x2, top, d)], f"{item.get(0)} {side}", parent=window["parent"])

    def read(self) -> None:
        order = (lambda k: k in DETAILED or k in SIMPLE, self.add_surface), (lambda k: k in OPENINGS or k == "fenestrationsurface:detailed", self.add_opening), \
                (lambda k: k in SHADING, self.add_shading), (lambda k: k in ON_WINDOWS, self.add_window_shading)
        for wanted, add in order:
            for item in self.model.items:
                if wanted(item.kind.casefold()):
                    try:
                        add(item)
                    except _Refused as exc:
                        self.refuse(item, str(exc))
        for item in self.model.items:
            if why := NOT_DRAWN.get(item.kind.casefold()):
                self.refuse(item, why)


# --- zones -------------------------------------------------------------------------------------
def _enclosure(zone: dict[str, Any], faces: list[dict[str, Any]], floor_m2: float, solar: str) -> dict[str, Any]:
    """What the surfaces say about the volume and floor of a zone, beside what was entered, and what a person should look at."""
    seen = enclosure.look([(s["name"], s["points"]) for s in faces], TOLERANCE)
    found = seen.pop("volume_m3")
    over = [s["name"] for s in faces if s.get("turned_over")]
    seen["problems"] += [{"surface": name, "kind": "turned", "edges": None, "of": None, "nearest_corner_m": None, "why": "it is upside down in the text. EnergyPlus turns a floor or roof over by itself and warns, and so does this drawing"} for name in over]
    if over and seen["status"] == "closed":
        seen.update(status="turned", why=f"{len(over)} floor or roof surfaces are upside down in the text")
    is_convex = enclosure.convex([s["points"] for s in faces]) if seen["status"] == "closed" or over and found else None
    advice = []
    if seen["status"] in ("open", "turned"):
        advice.append("Correct the listed surfaces in the source of the model. Nothing is repaired here. While a zone is open, EnergyPlus takes a volume that you enter, or estimates one and warns.")
    if is_convex is False and solar.startswith("fullinterior"):
        advice.append("The zone is not convex, and the solar distribution of this model follows the sun into the room, which EnergyPlus supports for convex zones only. Use FullExterior, or split the zone. See Building, Solar Distribution, in the Input Output Reference of EnergyPlus 26.1.")
    return {**seen, "volume": enclosure.difference(zone["volume"], found), "floor": enclosure.difference(zone["floor_area"], floor_m2), "convex": is_convex,
            "method": "edges of the surfaces paired within the tolerance, volume by the divergence theorem", "confidence": {"closed": "high", "turned": "medium, after turning the listed surfaces in thought"}.get(seen["status"], "none"), "advice": advice}


def _zones(reader: _Reader) -> list[dict[str, Any]]:
    own: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for surface in reader.surfaces.values():
        own[surface["zone"].casefold()].append(surface)
    mirrored: dict[str, list[dict[str, Any]]] = defaultdict(list)  # a surface facing a zone is also a surface of that zone
    for surface in reader.surfaces.values():
        if surface["boundary"].casefold() == "zone" and surface["boundary_object"]:
            mirrored[surface["boundary_object"].casefold()].append({**surface, "points": surface["points"][::-1],
                                                                    "type": {"Floor": "Ceiling", "Ceiling": "Floor", "Roof": "Floor"}.get(surface["type"], surface["type"])})
    floors = {}
    for key, zone in reader.zones.items():
        heights = [p[2] for s in own[key] + mirrored[key] if s["type"] == "Floor" for p in s["points"]] or [p[2] for s in own[key] for p in s["points"]]
        floors[key] = min(heights) if heights else zone["origin"][2]
    levels: list[float] = []
    for height in sorted(floors.values()):
        if not levels or height - levels[-1] > LEVEL:
            levels.append(height)
    holes: dict[str, float] = defaultdict(float)  # EnergyPlus does not count an opening in a floor as floor
    for o in reader.openings.values():
        holes[o["parent"].casefold()] += facing(o["points"])[0] * o["multiplier"]
    out = []
    for key, zone in reader.zones.items():
        all_ = own[key] + mirrored[key]
        drawn = sum(facing(s["points"])[0] - holes.get(s["name"].casefold(), 0.0) for s in all_ if s["type"] == "Floor")
        area = zone["floor_area"] if zone["floor_area"] > 0 else drawn
        shape = _enclosure(zone, all_, drawn, reader.solar)
        volume, source = (zone["volume"], "model") if zone["volume"] > 0 else (area * zone["height"], "ceiling height") if zone["height"] > 0 and area > 0 else (shape["volume"]["calculated"], "surfaces")
        out.append({"name": zone["name"], "origin": zone["origin"], "relative_north": zone["relative_north"], "multiplier": zone["multiplier"],
                    "list_multiplier": zone["list_multiplier"], "floor": max(i for i, z in enumerate(levels) if z <= floors[key] + 1e-9), "floor_height_m": round(floors[key], 3),
                    "floor_area_m2": round(area, 2) or None, "volume_m3": None if volume is None else round(volume, 2),
                    "volume_source": None if volume is None else source, "enclosure": shape, "terminals": [], "air_loops": []})
    return out


def _links(model: Model, zones: list[dict[str, Any]]) -> list[str]:
    """Which terminals and air loops serve each zone, as graph.build finds them."""
    try:
        found = graph.build(model)
    except (ValueError, KeyError, IndexError, AttributeError) as exc:
        return [f"the HVAC links could not be read: {exc}"]
    by_id = {z["id"]: z["name"].casefold() for z in found["zones"]}
    at = {z["name"].casefold(): z for z in zones}
    for thing in found["equipment"]:
        place = {"air terminal": "terminals", "air loop": "air_loops"}.get(thing["category"])
        for ident in thing.get("serves", ()) if place else ():
            if (zone := at.get(by_id.get(ident, ""))) is not None:
                zone[place].append({"name": thing["name"], "type": thing["type"]})
    return []


def _public(row: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in row.items() if k not in ("points", "lower_left", "object") and v not in (None, "")}
    out["vertices"] = [round(v, 4) + 0.0 for p in row["points"] for v in p]
    return out


def build(model: Model) -> dict[str, Any]:
    if model.sch is None:
        raise ValueError("the geometry needs Energy+.schema.epJSON of the installed EnergyPlus")
    stated = model.one("Version")
    if stated is not None and ".".join(stated.get(0).split(".")[:2]) != model.sch.version:
        raise ValueError(f"the model is of EnergyPlus {stated.get(0) or 'unknown'} and this service reads {model.sch.version}. Its vertices would be read from the wrong fields. Convert it first")
    reader = _Reader(model)
    reader.read()
    zones = _zones(reader)
    totals = {"surfaces": len(reader.surfaces), "fenestration": len(reader.openings), "shading": len(reader.shading)}
    openings: dict[str, float] = defaultdict(float)
    for row in reader.openings.values():
        area, azimuth, tilt = facing(row["points"])
        row.update(area_m2=round(area, 3), azimuth=azimuth, tilt=tilt)
        openings[row["parent"].casefold()] += area * row["multiplier"]
    for key, row in reader.surfaces.items():
        area, azimuth, tilt = facing(row["points"])
        row.update(area_m2=round(area, 3), net_area_m2=round(area - openings.get(key, 0.0), 3), azimuth=azimuth, tilt=tilt)
        if row["boundary"].casefold() == "surface":
            other = reader.surfaces.get((row["boundary_object"] or "").casefold())
            if other is not None and other is not row:  # one way is enough for EnergyPlus, so it is enough here
                row["pair"] = other["name"]
            back = (other or {}).get("boundary_object") or ""
            row["pairing"] = "missing" if other is None else "itself" if other is row else "one_way" if back.casefold() != key else "size_differs" if abs(facing(other["points"])[0] - area) > 0.01 * area else "paired"
    for row in reader.shading:
        row["area_m2"] = round(facing(row["points"])[0], 3)
    notes = _links(model, zones)
    left, groups = MAX_SURFACES, {}
    for name, rows in (("surfaces", list(reader.surfaces.values())), ("fenestration", list(reader.openings.values())), ("shading", reader.shading)):
        groups[name] = [_public(r) for r in rows[:left]]
        left -= len(groups[name])
    shape = [[{k: v for k, v in z.items() if k not in ("terminals", "air_loops", "enclosure")} for z in zones], *groups.values()]
    return {"format": FORMAT, "building": reader.building, "north_axis": reader.north,
            "rules": {"starting_corner": reader.start, "entry": "clockwise" if reader.clockwise else "counterclockwise",
                      "coordinates": "world" if reader.world else "relative", "rectangles": "world" if reader.world_rect else "relative"},
            "geometry_id": hashlib.sha256(json.dumps(shape, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16],
            "zones": zones, **groups, "unsupported": reader.unsupported, "unsupported_left_out": reader.left_out,
            "truncated": any(len(groups[k]) < totals[k] for k in totals), "totals": totals, "notes": notes}
