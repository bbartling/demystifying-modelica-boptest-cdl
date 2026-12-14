"""Export hourly results from eplusout.sql for the Unity viewer.

Usage:  python export_results.py [eplusout.sql] [outdir]
Writes into UnityViewer/Assets/StreamingAssets/:
  results_meta.json        zone and surface names, hour count, month/day/hour per step, outdoor drybulb (C)
  results_zone_temps.bin   float32 little-endian, [zone][hour], Zone Mean Air Temperature (C)
  results_surf_temps.bin   float32, [surface][hour], Surface Inside Face Temperature (C)
  results_heat.bin         float32, [zone][hour], ideal-loads sensible heating (kW)
  results_cool.bin         float32, [zone][hour], ideal-loads sensible cooling (kW)
Prints a few facts used in the README and returns them.
"""
import json
import math
import pathlib
import sqlite3
import struct
import sys

from viewer_paths import ROOT, STREAMING

# Zone Air System rates are keyed by zone name, so they line up with the zones; the Zone Ideal Loads
# rates are keyed by the ideal-loads system name and only match when a system is named after its zone.
HEAT = ("Zone Air System Sensible Heating Rate", "Zone Ideal Loads Zone Sensible Heating Rate")
COOL = ("Zone Air System Sensible Cooling Rate", "Zone Ideal Loads Zone Sensible Cooling Rate")
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def series(con, variable):
    """{KEY: [(time_index, value), ...]} for an hourly run-period variable."""
    query = """
        SELECT d.KeyValue, t.TimeIndex, r.Value
        FROM ReportData r
        JOIN ReportDataDictionary d ON r.ReportDataDictionaryIndex = d.ReportDataDictionaryIndex
        JOIN Time t ON r.TimeIndex = t.TimeIndex
        JOIN EnvironmentPeriods e ON t.EnvironmentPeriodIndex = e.EnvironmentPeriodIndex
        WHERE d.Name = ? AND d.ReportingFrequency = 'Hourly' AND e.EnvironmentType = 3
        ORDER BY d.KeyValue, t.TimeIndex
    """
    out = {}
    for key, ti, value in con.execute(query, (variable,)):
        out.setdefault((key or "").upper(), []).append((ti, value))
    return out


def first_present(con, names):
    for name in names:
        s = series(con, name)
        if s:
            return name, s
    return None, {}


def export(sql, outdir):
    outdir = pathlib.Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(pathlib.Path(sql).resolve().as_uri() + "?mode=ro", uri=True)
    zone_t = series(con, "Zone Mean Air Temperature")
    if not zone_t:
        raise SystemExit(f"No hourly 'Zone Mean Air Temperature' in {sql}; run make_viewer_idf.py first")
    surf_t = series(con, "Surface Inside Face Temperature")
    zones, surfaces = sorted(zone_t), sorted(surf_t)
    steps = [ti for ti, _ in zone_t[zones[0]]]
    if not steps or len(set(steps)) != len(steps):
        raise SystemExit("Zone temperature results have no hourly samples or duplicate TimeIndex values")
    when = {ti: (m, d, h) for ti, m, d, h in con.execute("SELECT TimeIndex, Month, Day, Hour FROM Time")}
    outdoor = series(con, "Site Outdoor Air Drybulb Temperature")
    if not outdoor:
        raise SystemExit("No hourly Site Outdoor Air Drybulb Temperature in the run-period SQL data")
    outdoor_series = next(iter(outdoor.values()))
    outdoor_values = dict(outdoor_series)
    if (len(outdoor_series) != len(steps) or set(outdoor_values) != set(steps)
            or not all(math.isfinite(v) for _, v in outdoor_series)):
        raise SystemExit("Outdoor temperature TimeIndex values do not match zone results")
    outdoor = [round(outdoor_values[ti], 2) for ti in steps]

    def require_complete(label, data, keys):
        missing_keys = [key for key in keys if key not in data]
        incomplete = [key for key in keys if key in data and
                      (len(data[key]) != len(steps) or {ti for ti, _ in data[key]} != set(steps) or
                       not all(math.isfinite(v) for _, v in data[key]))]
        if missing_keys or incomplete:
            raise SystemExit(f"{label} results missing/incomplete for names {missing_keys + incomplete}")

    require_complete("Zone Mean Air Temperature", zone_t, zones)
    require_complete("Surface Inside Face Temperature", surf_t, surfaces)
    if any(ti not in when for ti in steps):
        raise SystemExit("Result TimeIndex is missing month/day/hour metadata")
    _, heat = first_present(con, HEAT)
    _, cool = first_present(con, COOL)
    # The unconditioned attic may lack HVAC outputs. The occupied zone may not.
    require_complete("Sensible heating", heat, ["ZONE ONE"])
    require_complete("Sensible cooling", cool, ["ZONE ONE"])

    def write(name, keys, data, scale=1.0):
        with open(outdir / name, "wb") as fh:
            for key in keys:
                values = dict(data.get(key, []))
                # Zero is a physical HVAC rate; it must not stand in for an
                # unreported value (for example the unconditioned attic).
                fh.write(struct.pack(f"<{len(steps)}f", *[values.get(ti, float("nan")) * scale for ti in steps]))

    write("results_zone_temps.bin", zones, zone_t)
    write("results_surf_temps.bin", surfaces, surf_t)
    write("results_heat.bin", zones, heat, 0.001)
    write("results_cool.bin", zones, cool, 0.001)
    meta = {"zones": zones, "surfaces": surfaces, "hours": len(steps),
            "month": [when[t][0] for t in steps], "day": [when[t][1] for t in steps], "hour": [when[t][2] for t in steps],
            "outdoor": outdoor}
    (outdir / "results_meta.json").write_text(json.dumps(meta, separators=(",", ":")), encoding="utf-8", newline="\n")

    def stamp(i):
        m, d, h = when[steps[i]]
        return f"{MONTHS[m - 1]} {d:02d} {h - 1:02d}:00-{h:02d}:00"

    def extreme(data, keys, months, pick):
        best = None
        for key in keys:
            for i, (ti, v) in enumerate(data[key]):
                if when[ti][0] in months and (best is None or pick(v, best[0])):
                    best = (v, key, i)
        return best

    facts = {"zones": len(zones), "surfaces": len(surfaces), "hours": len(steps)}
    cold = min(range(len(steps)), key=lambda i: outdoor[i] if when[steps[i]][0] == 1 else 1e9)
    hot = max(range(len(steps)), key=lambda i: outdoor[i] if (when[steps[i]][0] == 7 and when[steps[i]][2] == 16) else -1e9)
    facts["cold_hour"], facts["hot_hour"] = cold, hot
    print(f"Results: {len(zones)} zones, {len(surfaces)} surfaces, {len(steps)} hours -> {outdir}")
    for label, i in (("Coldest January hour", cold), ("Hottest July 15:00-16:00 hour", hot)):
        zs = ", ".join(f"{z} {zone_t[z][i][1]:.1f} C" for z in zones)
        ss = sorted(((surf_t[s][i][1], s) for s in surfaces))
        print(f"  {label}: index {i}, {stamp(i)}, outdoor {outdoor[i]:.1f} C; {zs}; "
              f"coldest surface {ss[0][1]} {ss[0][0]:.1f} C, warmest {ss[-1][1]} {ss[-1][0]:.1f} C")
    v, key, i = extreme(zone_t, zones, (1,), lambda a, b: a < b)
    print(f"  Coldest zone air in January: {key} {v:.2f} C at {stamp(i)}")
    v, key, i = extreme(zone_t, zones, (6, 7, 8), lambda a, b: a > b)
    print(f"  Warmest zone air in summer: {key} {v:.2f} C at {stamp(i)}")
    v, key, i = extreme(surf_t, surfaces, (1,), lambda a, b: a < b)
    print(f"  Coldest inside surface in January: {key} {v:.2f} C at {stamp(i)}")
    facts["meta"] = meta
    return facts


if __name__ == "__main__":
    sql = sys.argv[1] if len(sys.argv) > 1 else ROOT / "energyplus" / "output" / "eplusout.sql"
    outdir = sys.argv[2] if len(sys.argv) > 2 else STREAMING
    export(sql, outdir)
