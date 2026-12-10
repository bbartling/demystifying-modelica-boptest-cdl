"""Export EnergyPlus IDF geometry to JSON for the Unity viewer.

Usage:  python export_geometry.py [model.idf] [out.json]
Defaults: energyplus/house_viewer.idf -> UnityViewer/Assets/StreamingAssets/geometry.json

A small plain-Python IDF reader (no eppy or OpenStudio bindings needed). It reads
Zone, BuildingSurface:Detailed, FenestrationSurface:Detailed and Shading:*:Detailed,
applies zone origins and zone relative north when GlobalGeometryRules says Relative,
then the Building north axis, so the JSON is in world coordinates (x east, y north,
z up, metres). Unity converts to its Y-up frame when it builds the meshes.
"""
import json
import math
import re
import sys
from pathlib import Path

from lesson05_paths import ROOT, STREAMING


def parse_idf(path):
    text = re.sub(r"!.*", "", Path(path).read_text(encoding="utf-8", errors="replace"))
    objects = []
    for raw in text.split(";"):
        fields = [f.strip() for f in raw.strip().split(",")]
        if fields and fields[0]:
            objects.append((fields[0].upper(), fields[1:]))
    return objects


def number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def vertices(fields, count_index):
    """Vertices start after the 'Number of Vertices' field; it may be blank (autocalculate)."""
    values = [float(v) for v in fields[count_index + 1:] if v != ""]
    n = int(number(fields[count_index], len(values) // 3)) or len(values) // 3
    return [values[3 * i:3 * i + 3] for i in range(min(n, len(values) // 3))]


def rotate(x, y, degrees):
    a = math.radians(degrees)
    return x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)


def export(idf, out):
    objects = parse_idf(idf)
    north, relative = 0.0, True
    for kind, f in objects:
        if kind == "BUILDING":
            north = number(f[1] if len(f) > 1 else 0)
        elif kind == "GLOBALGEOMETRYRULES":
            relative = len(f) < 3 or f[2].upper() != "WORLD"

    zones, order = {}, []
    for kind, f in objects:
        if kind == "ZONE":
            zones[f[0].upper()] = {"name": f[0], "relNorth": number(f[1]), "origin": [number(f[2]), number(f[3]), number(f[4])],
                                   "surfaces": []}
            order.append(f[0].upper())

    def world(zone_key, v):
        x, y, z = v
        if relative and zone_key in zones:
            zone = zones[zone_key]
            x, y = rotate(x, y, -zone["relNorth"])
            x, y, z = x + zone["origin"][0], y + zone["origin"][1], z + zone["origin"][2]
        x, y = rotate(x, y, -north)  # EnergyPlus turns building coordinates by -north to true north
        return [round(x, 4), round(y, 4), round(z, 4)]

    surface_zone, counts = {}, {}
    for kind, f in objects:
        if kind == "BUILDINGSURFACE:DETAILED":
            # name, type, construction, zone, space, boundary, boundary object, sun, wind, view factor, n vertices, ...
            name, stype, zone_key = f[0], f[1].capitalize(), f[3].upper()
            surface_zone[name.upper()] = zone_key
            if zone_key in zones:
                flat = [c for v in vertices(f, 10) for c in world(zone_key, v)]
                zones[zone_key]["surfaces"].append({"name": name, "type": stype, "boundary": f[5], "host": "", "v": flat})
                counts[stype] = counts.get(stype, 0) + 1
    for kind, f in objects:
        if kind == "FENESTRATIONSURFACE:DETAILED":
            # name, type, construction, host surface, boundary object, view factor, frame, multiplier, n vertices, ...
            name, ftype, host = f[0], f[1].capitalize(), f[3]
            zone_key = surface_zone.get(host.upper())
            if zone_key:
                stype = "Door" if ftype == "Door" else "Window"  # GlassDoor is drawn as glass
                flat = [c for v in vertices(f, 8) for c in world(zone_key, v)]
                zones[zone_key]["surfaces"].append({"name": name, "type": stype, "boundary": "", "host": host, "v": flat})
                counts[stype] = counts.get(stype, 0) + 1
    shading = []
    for kind, f in objects:
        if kind in ("SHADING:BUILDING:DETAILED", "SHADING:SITE:DETAILED"):
            flat = []
            for x, y, z in vertices(f, 2):
                if kind == "SHADING:BUILDING:DETAILED":
                    x, y = rotate(x, y, -north)
                flat += [round(x, 4), round(y, 4), round(z, 4)]
            shading.append({"name": f[0], "type": "Shading", "boundary": "", "host": "", "v": flat})

    data = {"source": Path(idf).name, "northAxis": north,
            "zones": [{"name": zones[k]["name"], "surfaces": zones[k]["surfaces"]} for k in order],
            "shading": shading}
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8", newline="\n")
    total = sum(counts.values())
    print(f"Geometry: {len(order)} zones, {total} surfaces {dict(sorted(counts.items()))}, "
          f"{len(shading)} shading, north axis {north:g} deg -> {out}")
    return data


if __name__ == "__main__":
    idf = sys.argv[1] if len(sys.argv) > 1 else ROOT / "energyplus" / "house_viewer.idf"
    out = sys.argv[2] if len(sys.argv) > 2 else STREAMING / "geometry.json"
    export(idf, out)
