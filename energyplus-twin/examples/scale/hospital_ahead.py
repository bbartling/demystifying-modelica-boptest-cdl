"""Looks 4 hours ahead for the large hospital: how long they take, what the learned correction costs, and whether they beat the last reading.

    python examples/scale/hospital_ahead.py --out FILE [--looks 6] [--workers 3]

The hospital is an example of the EnergyPlus installation and is read from there. The measured building is the same model whose rooms hold
4 times the heat, with noise on every sensor, so the model is wrong as it would be in practice. All of it is synthetic.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

LAB = Path(__file__).resolve().parents[2]
for _folder in (LAB, LAB / "examples" / "forecast", Path(__file__).resolve().parent):
    if str(_folder) not in sys.path:
        sys.path.append(str(_folder))

import large_models  # noqa: E402
from twin_server import blend, forecast, horizon, telemetry  # noqa: E402

LEAD_IN, AHEAD = 720, 240


def parts():
    from twin_server.eplus_adapter import EnergyPlusAdapter
    adapter = EnergyPlusAdapter()
    examples = Path(adapter.root)
    text = (examples / "ExampleFiles" / large_models.BUILDINGS["hospital"]).read_text(encoding="latin-1")
    return adapter, text, (examples / "WeatherData" / large_models.WEATHER).read_bytes()


def look(job: tuple) -> dict:
    header, rows, minute = job
    adapter, text, epw = parts()
    start = (large_models.DAY + dt.timedelta(minutes=1)).replace(tzinfo=large_models.ZONE)
    issue = (start + dt.timedelta(minutes=minute)).astimezone(dt.timezone.utc)
    began = time.perf_counter()
    run = horizon.Ahead(adapter, text, epw, telemetry.MemorySource(header, rows), issue, AHEAD, lead_in=min(LEAD_IN, minute - 1), weather="persistence")
    prepared, at = time.perf_counter() - began, []
    kept = []
    run.run(lambda k, r, c, ms: (at.append(time.perf_counter()), kept.append(r) if k >= run.lead_in else None))
    gaps = sorted(b - a for a, b in zip(at, at[1:]))
    out = {"minute": minute, "lead_in": run.lead_in, "prepare_s": round(prepared, 1), "engine_start_s": round(at[0] - began - prepared, 1), "all_s": round(time.perf_counter() - began, 1),
           "ms_per_minute": {"p50": round(gaps[len(gaps) // 2] * 1000, 1), "p95": round(gaps[int(0.95 * len(gaps))] * 1000, 1), "max": round(gaps[-1] * 1000, 1)}, "said": {}}
    for name in run.plan["targets"]:
        rows_ = [r["predictions"][name] for r in kept]
        out["said"][name] = {"last": rows_[0]["last"], "value": [rows_[h - 1]["value"] for h in horizon.HORIZONS], "simulated": [rows_[h - 1]["simulated"] for h in horizon.HORIZONS]}
    return out


def correction_cost(points: int = 100, minutes: int = 2880) -> dict:
    """The correction alone, for more sensors than the hospital has."""
    blends, simulated = [blend.Blend() for _ in range(points)], [math.sin(i / 200) + 0.1 * math.sin(i / 7) for i in range(minutes + 1)]
    began = time.perf_counter()
    longest = 0.0
    for m in range(minutes):
        t = time.perf_counter()
        for b in blends:
            b.put(m, simulated[m] * 0.4 + 20)
            b.predict(simulated, m + 1)
        longest = max(longest, time.perf_counter() - t)
    return {"sensors": points, "minutes": minutes, "ms_per_minute": round((time.perf_counter() - began) / minutes * 1000, 2), "longest_ms": round(longest * 1000, 1)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--looks", type=int, default=6)
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    report = {"evidence": "synthetic; the measured hospital is the model with 4 times the heat capacity of the room", "correction": correction_cost()}
    print(json.dumps(report["correction"]), flush=True)
    adapter, text, epw = parts()
    began = time.perf_counter()
    zones = [p["name"] for p in forecast.point_table(text, adapter.root)["points"] if p["name"].endswith(".temp_c")]
    report["point_table_s"] = round(time.perf_counter() - began, 1)
    other = text + "\nZoneCapacitanceMultiplier:ResearchSpecial, More Heat In The Rooms, , 4, 1, 1, 1;\n"
    header, rows, report["recording"] = large_models.recording(adapter, other, epw, zones)
    print(json.dumps(report["recording"]), flush=True)
    seen: dict[str, dict[int, float]] = {}
    start = (large_models.DAY + dt.timedelta(minutes=1)).replace(tzinfo=large_models.ZONE)
    for r in rows:
        seen.setdefault(r["point"], {})[round((dt.datetime.fromisoformat(r["event"]) - start) / dt.timedelta(minutes=1))] = r["value"]
    last = 1438 - AHEAD - 1
    minutes = [round(last - i * (last - 480) / max(1, args.looks - 1)) for i in range(args.looks)]
    with ProcessPoolExecutor(args.workers) as pool:
        looks = list(pool.map(look, [(header, rows, m) for m in minutes]))
    score = {}
    for i, h in enumerate(horizon.HORIZONS):
        errors = {"twin": [], "EnergyPlus alone": [], "persistence": []}
        for k in looks:
            for name, s in k["said"].items():
                truth = seen[name].get(k["minute"] + h)
                if truth is None or s["value"][i] is None:
                    continue
                errors["twin"].append(s["value"][i] - truth)
                errors["EnergyPlus alone"].append(s["simulated"][i] - truth)
                errors["persistence"].append(s["last"] - truth)
        score[h] = {"n": len(errors["twin"]), **{k: round(math.sqrt(sum(e * e for e in v) / len(v)), 3) for k, v in errors.items() if v}}
    report.update(looks=[{k: v for k, v in x.items() if k != "said"} for x in looks], rmse_K=score, zones=len(looks[0]["said"]))
    args.out.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report["looks"]), json.dumps(score))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
