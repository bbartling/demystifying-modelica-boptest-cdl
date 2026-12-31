"""How good looks ahead are against doing without a model, by horizon, operating state and disturbance.

  python energyplus-twin/examples/forecast/accuracy.py DIR [--json FILE]        DIR: what lab.py --ahead wrote

rmse / persistence is given as the geometric mean over cases (one building, one season, one sensor), so that no case with large errors decides alone.
Below 1 is better than the last reading. A case is worse when it is more than 5 % worse than the last reading.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Callable

HORIZONS = (1, 5, 15, 30, 60, 120, 240)
NAMES = {"twin": "twin", "simulated": "EnergyPlus alone", "mean5": "mean of the last 5 minutes", "yesterday": "same time yesterday"}


def rmse(errors: list[float]) -> float:
    return math.sqrt(sum(e * e for e in errors) / len(errors))


def errors(doc: dict[str, Any], point: str, h: int, how: str, which: Callable[[dict, int], bool]) -> tuple[list[float], list[float]]:
    """Of the method and of the last reading, on the same looks."""
    mine, last = [], []
    for look in doc["looks"]:
        y, said = look["truth"][point][h], look["said"]["twin"][point]
        v = look["mean5"][point] if how == "mean5" else look["yesterday"][point][h] if how == "yesterday" else said["simulated"][h] if how == "simulated" else look["said"].get(how, {}).get(point, {"value": [None] * 9})["value"][h]
        if None not in (y, v, said["last"]) and which(look, h):
            mine.append(v - y)
            last.append(said["last"] - y)
    return mine, last


def ratios(docs: list[dict], h: int, how: str, which: Callable[[dict, int], bool] = lambda *_: True, least: int = 3) -> tuple[list[float], list[float], list[float]]:
    out, all_mine, all_last = [], [], []
    for doc in docs:
        for point in doc["looks"][0]["truth"]:
            mine, last = errors(doc, point, h, how, which)
            all_mine += mine
            all_last += last
            if len(mine) >= least:
                out.append(max(rmse(mine), 0.02) / max(rmse(last), 0.02))  # a sensor does not show differences below that
    return out, all_mine, all_last


STATES: dict[str, Callable[[dict, int], bool]] = {
    "unit on at issue": lambda k, h: k["on"] == 1, "unit off at issue": lambda k, h: k["on"] == 0,
    "hours of use begin or end before the target": lambda k, h: any(k["local_hour"] * 60 + 37 < e * 60 <= k["local_hour"] * 60 + 37 + HORIZONS[h] for e in (6, 7, 18, 21)),
    "steady hours": lambda k, h: not STATES["hours of use begin or end before the target"](k, h),
    "outdoor moves more than 2 K": lambda k, h: abs(k["outdoor_moves"][h]) > 2, "sun on the target": lambda k, h: k["sun"][h] > 100,
}


def table(docs: list[dict]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    gm = lambda r: round(math.exp(sum(map(math.log, r)) / len(r)), 3) if r else None
    hows = [*NAMES, *(k for k in docs[0]["looks"][0]["said"] if k != "twin")]
    for building in dict.fromkeys(d["spec"]["building"] for d in docs):
        mine = [d for d in docs if d["spec"]["building"] == building]
        at = out[building] = {"cases": len(ratios(mine, 0, "twin")[0]), "looks": sum(len(d["looks"]) for d in mine), "methods": {}, "states": {}}
        at["persistence_rmse_k"] = [round(rmse(ratios(mine, h, "twin")[2]), 3) for h in range(len(HORIZONS))]
        at["twin_rmse_k"] = [round(rmse(ratios(mine, h, "twin")[1]), 3) for h in range(len(HORIZONS))]
        for how in hows:
            got = [ratios(mine, h, how)[0] for h in range(len(HORIZONS))]
            at["methods"][how] = {"ratio": [gm(r) for r in got], "worse_share": [round(sum(x > 1.05 for x in r) / len(r), 2) if r else None for r in got], "worst": [round(max(r), 2) if r else None for r in got]}
        for name, which in STATES.items():
            pooled = [ratios(mine, h, "twin", which) for h in range(len(HORIZONS))]
            if any(p[1] for p in pooled):
                at["states"][name] = {"looks": [len(p[1]) for p in pooled], "ratio_of_all": [round(max(rmse(p[1]), 0.02) / max(rmse(p[2]), 0.02), 3) if len(p[1]) >= 10 else None for p in pooled]}
    return out


def show(doc: dict[str, Any]) -> str:
    out, cell = [], lambda v: "" if v is None else f"{v:.2f}"
    for building, at in doc.items():
        out += ["", f"**{building}**: {at['cases']} cases, {at['looks']} looks ahead", "", "| rmse / persistence | " + " | ".join(f"{h} min" for h in HORIZONS) + " |", "| --- |" + " ---: |" * len(HORIZONS)]
        out += [f"| {NAMES.get(how, 'twin, ' + how)} | " + " | ".join(f"{cell(r)} ({w:.0%}, {cell(x)})" if r is not None else "" for r, w, x in zip(m["ratio"], m["worse_share"], m["worst"])) + " |" for how, m in at["methods"].items()]
        out += [f"| {name} | " + " | ".join(cell(v) for v in s["ratio_of_all"]) + " |" for name, s in at["states"].items()]
        out += [f"| persistence, K | " + " | ".join(cell(v) for v in at["persistence_rmse_k"]) + " |", f"| twin, K | " + " | ".join(cell(v) for v in at["twin_rmse_k"]) + " |"]
    return "\n".join(out[1:])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    got = table([json.loads(p.read_text(encoding="utf-8")) for p in sorted(args.folder.glob("*.json"))])
    if args.json:
        args.json.write_text(json.dumps(got, indent=1) + "\n", encoding="utf-8")
    print(show(got))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
