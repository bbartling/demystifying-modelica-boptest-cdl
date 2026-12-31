"""A synthetic recording of any building of this folder, to look at the comparison with many zones.

  python energyplus-twin/examples/buildings/record.py office.idf office.jsonl --day 01-20 --minutes 120

EnergyPlus simulates a changed copy (more air leakage and more heat from equipment), so the model errs in known ways. Every zone gets a room
sensor except the last one. Some sensors are bad on purpose, in the order of the zones: the second is silent for a while, the third has values that
were filled in, the fourth is refused by its source for a while, the fifth jumps out of its range, the sixth reads one kelvin too high, the seventh
sends a correction late. Nothing here belongs to a real building, and the recording says so.
"""
from __future__ import annotations

import argparse
import datetime as dt
import random
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[2]), str(HERE.parents[1] / "forecast")]

import synthetic  # noqa: E402
from twin_server import forecast, telemetry  # noqa: E402

TROUBLE = ("none", "silent", "filled in", "refused", "out of range", "biased", "corrected late")


def record(adapter: Any, text: str, day: str = "01-20", lead_in: int = 120, minutes: int = 120, seed: int = 11, low: float = -6.0, high: float = 3.0) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    begin, first = synthetic.window(day, lead_in)
    count = round((first - begin).total_seconds() / 60) + minutes
    weather = synthetic.make_weather(seed, begin, count, low, high)
    states = synthetic.simulate(adapter, synthetic.other_building(text), adapter.weather(), begin, count, weather, lambda t: {}, faults={})
    zones = [p for p in forecast.point_table(text, adapter.root)["points"] if p["name"].endswith(".temp_c") and p["direction"] == "output"][:-1]
    names = {p["name"]: f"ROOM-{i:03}-T" for i, p in enumerate(zones, 1)}
    outdoor = {"OA-T": ("dry_bulb_c", "degC"), "OA-RH": ("relative_humidity_pct", "%"), "SUN-DIRECT": ("direct_w_m2", "W/m2"), "SUN-DIFFUSE": ("diffuse_w_m2", "W/m2"), "WIND": ("wind_speed_m_s", "m/s")}
    head = {"format": telemetry.FORMAT, "origin": "synthetic", "title": f"Made recording, {len(names)} rooms", "tz": synthetic.TZ, "source": "EnergyPlus with a changed copy of a building of examples/buildings",
            "points": [{"point": n, "kind": "observation", "twin": f"weather.{t}", "unit": u} for n, (t, u) in outdoor.items()] + [{"point": n, "kind": "observation", "twin": t, "unit": "degC", "range": [-10, 50]} for t, n in names.items()]}
    rng, rows, iso, half = random.Random(seed), [], lambda t: t.astimezone(dt.timezone.utc).isoformat(), lead_in + minutes // 3
    for i in range(-10, count + 1):
        t = begin + dt.timedelta(minutes=i)
        come = lambda late=0.0: iso(t + dt.timedelta(seconds=round(rng.uniform(1, 6), 1) + 60 * late))
        rows += [{"point": n, "event": iso(t), "receipt": come(), "value": weather[max(i, 0)][k]} for n, (k, _) in outdoor.items()]
        if i < 0:
            continue
        for at, (twin, name) in enumerate(names.items()):
            if states[i].get(twin) is None:
                continue
            trouble, during = TROUBLE[at] if at < len(TROUBLE) else "none", half <= i < half + minutes // 3
            row = {"point": name, "event": iso(t), "receipt": come(), "value": round(states[i][twin] + rng.gauss(0, 0.04) + (1.0 if trouble == "biased" else 0.0), 2)}
            if trouble == "silent" and during:
                continue
            if trouble == "filled in" and during:
                row["quality"] = "interpolated"
            if trouble == "refused" and during:
                row["quality"] = "bad"
            if trouble == "out of range" and during:
                row["value"] = 85.0
            rows.append(row)
            if trouble == "corrected late" and during and i % 5 == 0:
                rows.append({**row, "value": round(row["value"] - 0.5, 2), "revision": 1, "receipt": come(20)})
    return head, rows


if __name__ == "__main__":
    from twin_server.eplus_adapter import EnergyPlusAdapter
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("model", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--day", default="01-20")
    p.add_argument("--lead-in", type=int, default=120)
    p.add_argument("--minutes", type=int, default=120)
    a = p.parse_args()
    made = record(EnergyPlusAdapter(), a.model.read_text(encoding="utf-8"), a.day, a.lead_in, a.minutes)
    synthetic.write(a.out, *made)
    print(f"{len(made[1])} readings of {len(made[0]['points'])} points")
