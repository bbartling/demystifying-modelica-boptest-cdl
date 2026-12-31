"""Yearly sensitivity matrix of the two bundled models: timesteps and algorithms against a one-minute reference.

    python examples/sensitivity_matrix.py out_folder [--workers 6]

Writes results.json and results.md. Needs EnergyPlus 26.1 on this machine. The reference is a simulation, not a building.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
from twin_server import experiments, model  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402


def cases() -> list[dict]:
    step = lambda n: {"id": "timestep", "value": n}
    fine = [step(60)]
    out = [{"name": "reference: 1 min", "changes": fine}]
    out += [{"name": f"{m} min", "changes": [step(60 // m)]} for m in (2, 3, 5, 10, 15)]
    for key, values in (("conduction", ["ConductionFiniteDifference"]), ("inside_convection", ["Simple", "AdaptiveConvectionAlgorithm"]), ("outside_convection", ["TARP", "MoWiTT", "AdaptiveConvectionAlgorithm"]),
                        ("zone_air", ["AnalyticalSolution", "EulerMethod"])):
        out += [{"name": f"{key}: {v}", "changes": [*fine, {"id": key, "value": v}]} for v in values]
    return out


def table(result: dict) -> list[str]:
    head = ["Case", "Electricity %", "Heating load %", "Cooling load %", "Peak W %", "Zone °C MAE", "Zone °C RMSE", "Zone °C max", "Supply °C RMSE", "RH % RMSE", "HVAC starts", "Warnings", "Severe", "Time s", "ms per min", "Memory MB"]
    rows = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    show = lambda v: "–" if v is None else f"{v:g}"
    worst = lambda d, key: max((x[key] for x in d.values()), default=None)
    for c in result["cases"]:
        if c["state"] != "done":
            rows.append(f"| {c['name']} | {c['state']}: {c.get('error') or c['blocked'][0]} |")
            continue
        d = c["difference"]
        e = lambda k: d["energy"].get(k, {}).get("difference_pct")
        rows.append("| " + " | ".join([c["name"], *map(show, (e("electricity"), e("heating_load"), e("cooling_load"), d["peak"].get("electricity", {}).get("difference_pct"), worst(d["zone_temperature_k"], "mae"),
                                                          worst(d["zone_temperature_k"], "rmse"), worst(d["zone_temperature_k"], "max"), worst(d["supply_temperature_k"], "rmse"), worst(d["humidity_pct"], "rmse"), c["hvac_starts"],
                                                          c["log"].get("warning"), c["log"].get("severe"), c["runtime_s"], c["ms_per_simulated_minute"], c["memory_mb"]))]) + " |")
    return rows


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("--workers", type=int, default=4)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    adapter, lab = EnergyPlusAdapter(), None
    lab = experiments.Lab(adapter)
    lab.workers = args.workers
    lines, results, began = ["# Sensitivity matrix", "", experiments.NOTE, ""], {}, time.time()
    for label, text in (("house", model.calibrated_idf()), ("two_zone", (APP / "examples" / "two_zone" / "two_zone.idf").read_text(encoding="utf-8"))):
        plan = experiments.plan(text, {"cases": cases(), "start": (1, 1), "days": 365})
        result = lab._compare(plan, adapter.weather(), threading.Event(), lambda done, total: print(f"{label}: {done}/{total}", flush=True))
        results[label] = {"model_sha256": model.sha256(text), **result}
        lines += [f"## {label}", "", *([result["autosized"], ""] if result["autosized"] else []), *table(result), ""]
    engine = adapter.build()
    lines += [f"EnergyPlus {adapter.engine_version}, {engine if isinstance(engine, str) else json.dumps(engine)}. Weather: the bundled file. {args.workers} simulations at the same time, so times are upper values.", ""]
    (args.out / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    (args.out / "results.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"done in {time.time() - began:.0f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
