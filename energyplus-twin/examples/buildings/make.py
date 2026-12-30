#!/usr/bin/env python3
"""Made-up buildings for tests and demonstrations. No real building was looked at for any of them.

    python make.py workshop out.idf [--version 9.5]     two zones, ideal loads, one zone turned by 30 degrees; runs from version 9.5 on
    python make.py office out.idf [--floors 4]          16 zones on each floor, two air loops, one chilled water plant; needs the installed EnergyPlus
    python make.py stress out.idf [--floors 20]         for limits: 320 zones and 1,923 surfaces with 20 floors, without equipment for air or water

The same seed gives the same bytes. Names and the order of the objects are random, so that no reader can depend on them.
"""
from __future__ import annotations

import argparse
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))
from twin_server import idf  # noqa: E402

WORDS = "Amber Birch Cedar Delta Ember Fjord Grove Hazel Indigo Juniper Kelp Larch Maple Nettle Ochre Pine Quartz Reed Sorrel Tansy Umber Vetch Willow Yarrow".split()
ROOM = (6.0, 5.0, 3.5)  # m
OVERHANG = {"depth": 1.2, "above": 0.3}


class Names:
    def __init__(self, rng: random.Random):
        self.rng, self.used = rng, set()

    def new(self, what: str) -> str:
        while True:
            name = f"{self.rng.choice(WORDS)} {what} {self.rng.randrange(100, 1000)}"
            if name not in self.used:
                self.used.add(name)
                return name


def turned(point, origin, north):
    """World point as coordinates of a zone with this origin, turned clockwise by `north` degrees."""
    a, x, y = math.radians(north), point[0] - origin[0], point[1] - origin[1]
    return round(x * math.cos(a) - y * math.sin(a), 6) + 0.0, round(x * math.sin(a) + y * math.cos(a), 6) + 0.0, round(point[2] - origin[2], 6) + 0.0


def box(x0, y0, z0, x1, y1, z1):
    """Six faces, counterclockwise from outside, from the upper left corner."""
    return {"south": [(x0, y0, z1), (x0, y0, z0), (x1, y0, z0), (x1, y0, z1)], "east": [(x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)],
            "north": [(x1, y1, z1), (x1, y1, z0), (x0, y1, z0), (x0, y1, z1)], "west": [(x0, y1, z1), (x0, y1, z0), (x0, y0, z0), (x0, y0, z1)],
            "floor": [(x0, y1, z0), (x1, y1, z0), (x1, y0, z0), (x0, y0, z0)], "top": [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]}


def common(days: str = "Chicago") -> list[tuple]:
    return [
        ("SimulationControl", "Yes", "Yes", "Yes", "No", "Yes"), ("Timestep", "6"),
        ("Site:Location", days, 41.98, -87.92, -6, 201), ("RunPeriod", "Year", 1, 1, "", 12, 31, "", "Sunday", "No", "No", "No", "Yes", "Yes"),
        ("SizingPeriod:DesignDay", "Winter", 1, 21, "WinterDesignDay", -20, 0, "DefaultMultipliers", "", "Wetbulb", -20, "", "", "", "", 99063, 4.9, 270, "No", "No", "No", "ASHRAEClearSky", "", "", "", "", 0),
        ("SizingPeriod:DesignDay", "Summer", 7, 21, "SummerDesignDay", 33.3, 10.5, "DefaultMultipliers", "", "Wetbulb", 23.7, "", "", "", "", 99063, 5.2, 230, "No", "No", "No", "ASHRAEClearSky", "", "", "", "", 1),
        ("Material", "Board", "Smooth", 0.019, 0.16, 800, 1090), ("Material", "Block", "MediumRough", 0.2, 0.5, 1600, 840), ("Material", "Insulation", "Rough", 0.1, 0.04, 40, 1200),
        ("Material", "Slab", "Rough", 0.15, 1.7, 2300, 900), ("WindowMaterial:SimpleGlazingSystem", "Pane", 2.2, 0.4), ("Material", "Leaf", "Smooth", 0.05, 0.15, 600, 1600),
        ("Construction", "Outer", "Block", "Insulation", "Board"), ("Construction", "Partition", "Board", "Block", "Board"), ("Construction", "Deck", "Slab"),
        ("Construction", "Roof", "Block", "Insulation", "Slab"), ("Construction", "Window", "Pane"), ("Construction", "Door", "Leaf"),
        ("ScheduleTypeLimits", "Any", "", "", "Continuous"), ("Schedule:Constant", "Always", "Any", 1), ("Schedule:Constant", "Met", "Any", 120),
        ("Schedule:Compact", "Office hours", "Any", "Through: 12/31", "For: Weekdays", "Until: 7:00", 0.1, "Until: 18:00", 1, "Until: 24:00", 0.1, "For: AllOtherDays", "Until: 24:00", 0.05),
        ("Schedule:Compact", "Heat to", "Any", "Through: 12/31", "For: AllDays", "Until: 6:00", 17, "Until: 19:00", 21, "Until: 24:00", 17),
        ("Schedule:Compact", "Cool to", "Any", "Through: 12/31", "For: AllDays", "Until: 6:00", 28, "Until: 19:00", 24, "Until: 24:00", 28),
        ("Site:GroundTemperature:BuildingSurface", *[18] * 12)]


def write(items: list[tuple], version: str, rng: random.Random, note: str) -> str:
    """Text of the objects, mixed, in the layout of the version. Only objects that did not change otherwise since 9.5 are used here."""
    items = list(items)
    rng.shuffle(items)
    rows = [("Version", version), *items]
    spaces = tuple(map(int, version.split("."))) >= (9, 6)
    out = [f"! {note}", ""]
    for kind, *fields in rows:
        if kind == "BuildingSurface:Detailed" and not spaces:
            del fields[4]  # the field Space Name came with version 9.6
        out.append(idf.render(kind, ["" if f is None else f for f in fields]))
    return "\n".join(s.rstrip("\n") for s in out) + "\n"


def surface(name, kind, construction, zone, space, boundary, other, points, sun=None):
    sun = boundary == "Outdoors" if sun is None else sun
    return ("BuildingSurface:Detailed", name, kind, construction, zone, space, boundary, other, "SunExposed" if sun else "NoSun", "WindExposed" if sun else "NoWind", "", len(points), *[c for p in points for c in p])


def opening(name, kind, construction, wall, points):
    return ("FenestrationSurface:Detailed", name, kind, construction, wall, "", "", "", 1, len(points), *[c for p in points for c in p])


def inset(face, left, right, low, high):
    """A rectangle in a wall: distances from its left and right edge, and heights over its foot."""
    top_left, foot_left, foot_right, _ = face
    width = math.dist(foot_left, foot_right)
    along = [(b - a) / width for a, b in zip(foot_left, foot_right)]
    at = lambda s, h: tuple(round(foot_left[i] + along[i] * s + (h if i == 2 else 0), 6) for i in range(3))
    return [at(left, high), at(left, low), at(width - right, low), at(width - right, high)]


def workshop(seed: int = 1, version: str = "26.1") -> str:
    rng = random.Random(seed)
    new = Names(rng).new
    items = [*common(), ("Building", new("Workshop"), 20, "Suburbs", 0.04, 0.4, "FullExterior", 25, 6), ("GlobalGeometryRules", "UpperLeftCorner", "Counterclockwise", "Relative", "Relative", "Relative")]
    items.append(("Shading:Building:Detailed", new("Tree"), "", 4, 2.0, -6.0, 5.0, 2.0, -6.0, 0.0, 6.0, -6.0, 0.0, 6.0, -6.0, 5.0))
    for origin, north, (w, d, h), gain in (((0, 0, 0), 0, (12, 8, 4), 1500), ((20, 2, 0), 30, (6, 5, 3), 200)):
        zone = new("Room")
        items.append(("Zone", zone, north, *origin, 1, 1, "autocalculate", "autocalculate"))
        for side, points in box(0, 0, 0, w, d, h).items():
            kind = {"floor": "Floor", "top": "Roof"}.get(side, "Wall")
            wall = new(kind)
            items.append(surface(wall, kind, {"Floor": "Deck", "Roof": "Roof", "Wall": "Outer"}[kind], zone, "", "Ground" if kind == "Floor" else "Outdoors", "", points))
            if side == "south":
                items.append(opening(window := new("Window"), "Window", "Window", wall, inset(points, 1.0, 1.0, 1.0, h - 1.0)))
                items.append(("Shading:Overhang", new("Canopy"), window, 0.2, 90, 0, 0, 0.8))
            if side == "west":
                items.append(opening(new("Door"), "Door", "Door", wall, inset(points, 1.5, d - 2.5, 0.0, 2.1)))
        items += [("OtherEquipment", new("Machine"), "None", zone, "Office hours", "EquipmentLevel", gain, "", "", 0, 0.5, 0), ("ZoneInfiltration:DesignFlowRate", new("Leak"), zone, "Always", "AirChanges/Hour", "", "", "", 0.3)]
        thermostat, ideal, inlet, air, gone = new("Thermostat"), new("Ideal"), new("Inlet"), new("Air node"), new("Return")
        items += [("ZoneControl:Thermostat", new("Control"), zone, "Dual", "ThermostatSetpoint:DualSetpoint", thermostat), ("ThermostatSetpoint:DualSetpoint", thermostat, "Heat to", "Cool to"),
                  ("ZoneHVAC:EquipmentConnections", zone, equipment := new("List"), inlet, "", air, gone), ("ZoneHVAC:EquipmentList", equipment, "SequentialLoad", "ZoneHVAC:IdealLoadsAirSystem", ideal, 1, 1),
                  ("ZoneHVAC:IdealLoadsAirSystem", ideal, "Always", inlet)]
    items += [("Schedule:Constant", "Dual", "Any", 4), ("Output:Variable", "*", "Zone Air Temperature", "Hourly"), ("Output:Meter", "Electricity:Facility", "Monthly")]
    return write(items, version, rng, f"Made by examples/buildings/make.py: workshop, seed {seed}. Not a real building.")


def rooms(rng: random.Random, new, columns: int, floors: int) -> tuple[list[tuple], list[dict]]:
    """Shell and openings of an office. The same rooms in every floor; origins and turns of the zones differ and their place does not."""
    grid = {(i, j, k): {"zone": new("Room"), "at": (i, j, k), "names": {s: new("Face") for s in ("south", "east", "north", "west", "floor", "top")}} for k in range(floors) for j in range(2) for i in range(columns)}
    step = {"south": (0, -1, 0), "east": (1, 0, 0), "north": (0, 1, 0), "west": (-1, 0, 0), "floor": (0, 0, -1), "top": (0, 0, 1)}
    back = {"south": "north", "north": "south", "east": "west", "west": "east", "floor": "top", "top": "floor"}
    doubled = floors - 2 if floors > 2 else None  # one storey stands for two; its floor and ceiling are adiabatic
    items: list[tuple] = []
    for (i, j, k), room in grid.items():
        x, y, z = i * ROOM[0], j * ROOM[1], k * ROOM[2]
        north = rng.choice((0, 0, 90, 180, 37))
        origin = (x, y, z) if north == 0 else (x + rng.choice((0, 3)), y, z)
        room["multiplier"] = 2 if k == doubled else 1
        items.append(("Zone", room["zone"], north, *origin, 1, room["multiplier"], "autocalculate", "autocalculate"))
        halves = k == 0 and (i + j) % 5 == 0  # two spaces with a floor each
        names = [new("Space"), new("Space")] if halves else []
        items += [("Space", s, room["zone"], "autocalculate", "autocalculate", "autocalculate", "Office") for s in names]
        for side, points in box(x, y, z, x + ROOM[0], y + ROOM[1], z + ROOM[2]).items():
            other = grid.get(tuple(a + b for a, b in zip((i, j, k), step[side])))
            kind = "Floor" if side == "floor" else "Wall" if side != "top" else "Ceiling" if other else "Roof"
            level = side in ("floor", "top") and other and doubled in (k, other["at"][2])
            name = room["names"][side]
            boundary, facing = ("Adiabatic", "") if level else ("Surface", other["names"][back[side]]) if other else ("Ground", "") if side == "floor" else ("Outdoors", "")
            construction = {"Floor": "Deck", "Ceiling": "Deck", "Roof": "Roof"}.get(kind) or ("Partition" if other else "Outer")
            local = lambda ring: [turned(p, origin, north) for p in ring]
            space = names[0] if names else ""
            if side == "floor" and halves:
                middle = x + ROOM[0] / 2
                for n, (a, b) in enumerate(((x, middle), (middle, x + ROOM[0]))):
                    items.append(surface(name if n == 0 else new("Face"), kind, construction, room["zone"], names[n], boundary, facing, local(box(a, y, z, b, y + ROOM[1], z + ROOM[2])["floor"])))
                continue
            items.append(surface(name, kind, construction, room["zone"], space, boundary, facing, local(points)))
            if side in ("south", "north") and not other:
                window = new("Window")
                items.append(opening(window, "Window", "Window", name, local(inset(points, 0.8, 0.8, 0.9, 2.6))))
                if side == "south" and i % 2:  # only a part of the windows has shade
                    items.append(("Shading:Overhang", new("Canopy"), window, OVERHANG["above"], 90, 0, 0, OVERHANG["depth"]))
        room["load"] = rng.choice((8, 12, 20))
    return items, list(grid.values())


def office(root: Path, seed: int = 1, floors: int = 4, columns: int = 8) -> str:
    """Two air loops, a shared chilled water plant, a boiler for one loop and part of the terminals. The EnergyPlus program ExpandObjects writes the HVAC in full."""
    if floors < 2:
        raise ValueError("the office has an air loop for every second floor, so it needs two floors")
    rng = random.Random(seed)
    new = Names(rng).new
    sch = idf.schema(root)
    if sch is None:
        raise SystemExit(f"FAIL: no complete EnergyPlus in {root}")
    items, grid = rooms(rng, new, columns, floors)
    items += [*common(), ("Building", new("Office"), 15, "City", 0.04, 0.4, "FullExterior", 25, 6), ("GlobalGeometryRules", "UpperLeftCorner", "Counterclockwise", "Relative", "Relative", "Relative")]
    extra: dict[str, dict] = {}
    add = lambda kind, name, **fields: extra.setdefault(kind, {}).update({name: fields})
    loops = [new("Air system"), new("Air system")]
    add("HVACTemplate:Thermostat", "Rooms", heating_setpoint_schedule_name="Heat to", cooling_setpoint_schedule_name="Cool to")
    for n, loop in enumerate(loops):
        add("HVACTemplate:System:VAV", loop, system_availability_schedule_name="Always" if n else "Office hours", cooling_coil_type="ChilledWater", heating_coil_type="None" if n else "HotWater",
            economizer_type="NoEconomizer" if n else "DifferentialDryBulb", cooling_coil_design_setpoint=12.8)
    for room in grid:
        zone, loop = room["zone"], loops[room["at"][2] % 2]
        room["reheat"] = "None" if rng.random() < 0.25 else "HotWater" if rng.random() < 0.6 else "Electric"
        add("HVACTemplate:Zone:VAV", f"T {zone}", zone_name=zone, template_vav_system_name=loop, template_thermostat_name="Rooms", reheat_coil_type=room["reheat"], constant_minimum_air_flow_fraction=0.3, maximum_reheat_air_temperature=35,
            outdoor_air_method="Flow/Area", outdoor_air_flow_rate_per_zone_floor_area=0.0004)
        items.append(("ElectricEquipment", new("Plug load"), zone, "Office hours", "Watts/Area", "", room["load"], "", 0, 0.3, 0, "Plugs"))
    add("HVACTemplate:Plant:ChilledWaterLoop", "Cold water", chilled_water_design_setpoint=7.0, condenser_water_design_setpoint=29.0)
    add("HVACTemplate:Plant:Chiller", new("Chiller"), chiller_type="ElectricReciprocatingChiller", nominal_cop=4.5, condenser_type="WaterCooled", priority="1")
    add("HVACTemplate:Plant:Tower", new("Tower"), tower_type="SingleSpeed", priority="1")
    add("HVACTemplate:Plant:HotWaterLoop", "Hot water", hot_water_pump_configuration="VariableFlow")  # a constant pump without load heats a large loop past boiling
    add("HVACTemplate:Plant:Boiler", new("Boiler"), boiler_type="HotWaterBoiler", efficiency=0.85, fuel_type="NaturalGas", priority="1")
    items += [("Output:Variable", "*", "Zone Air Temperature", "Hourly"), ("Output:Meter", "Electricity:Facility", "Monthly"), ("Output:Meter", "NaturalGas:Facility", "Monthly")]
    text = write(items, sch.version, rng, "") + "\n".join(i.rstrip() for i in idf.from_epjson(extra, sch).splitlines()) + "\n"
    done = idf.parse(expand(text, root))
    first = [i for i in done if i.kind.casefold() == "version"]
    rest = [(i.kind, *i.fields) for i in done if i.kind.casefold() != "version" and not i.kind.casefold().startswith("hvactemplate:")]
    rng.shuffle(rest)
    return f"! Made by examples/buildings/make.py: office, seed {seed}, {floors} floors. Not a real building.\n\n" + "\n".join(idf.render(k, f).rstrip("\n") for k, *f in [(first[0].kind, *first[0].fields), *rest]) + "\n"


def expand(text: str, root: Path) -> str:
    tool = root / ("ExpandObjects.exe" if os.name == "nt" else "ExpandObjects")
    with tempfile.TemporaryDirectory(prefix="made-building-") as tmp:
        (Path(tmp) / "in.idf").write_text(text, encoding="utf-8", newline="\n")
        shutil.copyfile(root / "Energy+.idd", Path(tmp) / "Energy+.idd")
        subprocess.run([str(tool)], cwd=tmp, check=True, stdout=subprocess.DEVNULL, timeout=120)
        errors = Path(tmp) / "expandedidf.err"
        if errors.is_file() and "Severe" in (said := errors.read_text(encoding="utf-8", errors="replace")):
            raise SystemExit(f"FAIL: ExpandObjects: {said[:600]}")
        return (Path(tmp) / "expanded.idf").read_text(encoding="utf-8", errors="replace")


def stress(seed: int = 1, floors: int = 20, columns: int = 8, version: str = "26.1") -> str:
    rng = random.Random(seed)
    new = Names(rng).new
    items, _ = rooms(rng, new, columns, floors)
    items += [*common(), ("Building", new("Tower"), 0, "City", 0.04, 0.4, "FullExterior", 25, 6), ("GlobalGeometryRules", "UpperLeftCorner", "Counterclockwise", "Relative", "Relative", "Relative")]
    return write(items, version, rng, f"Made by examples/buildings/make.py: stress, seed {seed}, {floors} floors.")


BREAKS = ("missing_wall", "moved_corner", "turned_roof", "inside_out", "split_wall", "wrong_volume", "floor_on_itself", "lost_neighbour", "wrong_version")


def panels(text: str, surfaces: int) -> str:
    """The workshop with exactly this many surfaces: plain walls are cut into panels side by side. Each zone still closes, and it still runs."""
    items = idf.parse(text)
    walls = [i for i in items if i.kind == "BuildingSurface:Detailed"]
    plain = [i for i in walls if i.get(1) == "Wall" and not any(o.kind == "FenestrationSurface:Detailed" and o.get(3) == i.get(0) for o in items)]
    extra = surfaces - len(walls)
    if extra < 0:
        raise ValueError(f"the workshop has {len(walls)} surfaces already")
    parts = {id(w): 1 + extra // len(plain) + (n < extra % len(plain)) for n, w in enumerate(plain)}
    rows = []
    for i in items:
        count = parts.get(id(i), 1)
        if count == 1:
            rows.append((i.kind, i.fields))
            continue
        a, b, c, d = ([float(v) for v in i.fields[11 + 3 * n:14 + 3 * n]] for n in range(4))
        at = lambda p, q, k: [repr(round(x + (y - x) * k / count, 6)) for x, y in zip(p, q)]
        for k in range(count):
            ring = [at(a, d, k), at(b, c, k), at(b, c, k + 1), at(a, d, k + 1)]
            rows.append((i.kind, [f"{i.get(0)} panel {k + 1}", *i.fields[1:11], *[v for p in ring for v in p]]))
    return f"! Made by examples/buildings/make.py: workshop with {surfaces} surfaces.\n\n" + "\n".join(idf.render(k, f).rstrip("\n") for k, f in rows) + "\n"


def broken(text: str, how: str) -> tuple[str, str]:
    """The workshop with one fault, and the name of the surface or zone it is in. `split_wall` is no fault: a wall in two parts still closes."""
    items = idf.parse(text)
    walls = [i for i in items if i.kind == "BuildingSurface:Detailed"]
    plain = next(i for i in walls if i.get(1) == "Wall" and not any(o.kind == "FenestrationSurface:Detailed" and o.get(3) == i.get(0) for o in items))
    roof, floor = (next(i for i in walls if i.get(1) == k and i.get(3) == plain.get(3)) for k in ("Roof", "Floor"))
    ring = lambda i: [i.fields[11 + 3 * n:14 + 3 * n] for n in range(int(i.get(10)))]
    lay = lambda i, points: [*i.fields[:10], str(len(points)), *[c for p in points for c in p]]
    new: dict[int, list] = {}
    more: list[list] = []
    where = plain.get(0)
    if how == "missing_wall":
        new[id(plain)], where = [], plain.get(3)
    elif how == "moved_corner":
        points = ring(plain)
        points[0] = [points[0][0], points[0][1], str(float(points[0][2]) - 0.05)]
        new[id(plain)] = lay(plain, points)
    elif how == "turned_roof":
        new[id(roof)], where = lay(roof, ring(roof)[::-1]), roof.get(0)
    elif how == "inside_out":
        new, where = {id(i): lay(i, ring(i)[::-1]) for i in walls if i.get(3) == plain.get(3)}, plain.get(3)
    elif how == "split_wall":
        (a, b, c, d) = ring(plain)
        half = lambda p, q: [str((float(x) + float(y)) / 2) for x, y in zip(p, q)]
        new[id(plain)] = lay(plain, [a, b, half(b, c), half(a, d)])
        more.append(["Other half", *lay(plain, [half(a, d), half(b, c), c, d])[1:]])
    elif how == "wrong_volume":
        zone = next(i for i in items if i.kind == "Zone" and i.get(0) == plain.get(3))
        new[id(zone)], where = [*zone.fields[:8], "500"], zone.get(0)
    elif how == "floor_on_itself":
        new[id(floor)], where = [*floor.fields[:5], "Surface", floor.get(0), "NoSun", "NoWind", *floor.fields[9:]], floor.get(0)
    elif how == "lost_neighbour":
        new[id(plain)] = [*plain.fields[:5], "Surface", "Nowhere", "NoSun", "NoWind", *plain.fields[9:]]
    elif how == "wrong_version":
        new[id(next(i for i in items if i.kind == "Version"))], where = ["9.5"], ""
    else:
        raise ValueError(how)
    rows = [(i.kind, new.get(id(i), i.fields)) for i in items] + [("BuildingSurface:Detailed", m) for m in more]
    return f"! Made by examples/buildings/make.py: workshop with a fault ({how}).\n\n" + "\n".join(idf.render(k, f).rstrip("\n") for k, f in rows if f) + "\n", where


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("workshop", "office", "stress"))
    ap.add_argument("out", type=Path)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--floors", type=int)
    ap.add_argument("--version", default="26.1")
    ap.add_argument("--energyplus", type=Path, default=os.environ.get("ENERGYPLUS_DIR"))
    args = ap.parse_args()
    if args.what == "office":
        if not args.energyplus:
            raise SystemExit("FAIL: set ENERGYPLUS_DIR to the installed EnergyPlus")
        text = office(Path(args.energyplus), args.seed, args.floors or 4)
    else:
        text = workshop(args.seed, args.version) if args.what == "workshop" else stress(args.seed, args.floors or 20, version=args.version)
    args.out.write_text(text, encoding="utf-8", newline="\n")
    print(f"PASS: wrote {args.out} ({len(idf.parse(text))} objects)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
