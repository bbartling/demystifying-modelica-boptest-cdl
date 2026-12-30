"""One question: how much does the result of this model depend on its time step, and how much of that is only other equipment?

A model with autosized equipment gets other sizes with another time step. So there are two groups of cases. `fixed` has the sizes that
EnergyPlus chose with the time step of the model, written into the text with the sizing runs switched off. `resized` lets every case
choose its own. The fixed case at the time step of the model repeats the resized one; if it does not, the sizes were not copied
completely and the fixed group proves nothing.

All cases have the same text, weather file, schedules, controls and days. None is a measurement, and nothing here changes the model or
its calibration.
"""
from __future__ import annotations

import datetime as dt
import re
import threading
from typing import Any, Callable, Mapping

from . import idf, model, study

FORMAT = "twin-timesteps/v1"
STEPS = (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60)  # what Timestep allows
MAX_CASES, MAX_DAYS = 24, 14
WINDOWS = (15, 30, 60)
SMALL = {"energy_pct": 1.0, "peak_pct": 5.0, "zone_k": 0.2}  # limits of this service, not of a standard: below all of them the time step hardly matters
COPIED_PCT = 0.5  # the copied sizes have five digits in the report of EnergyPlus
# What the report of EnergyPlus calls a field, when that is not the name of the field.
ALIAS = {
    "maximum_hot_water_or_steam_flow_rate": ("maximum_reheat_water_flow_rate", "maximum_reheat_steam_flow_rate"), "design_maximum_flow_rate": ("design_flow_rate",),
    "design_fan_power": ("fan_power_at_design_air_flow_rate",), "design_u_factor_times_area_value": ("u_factor_times_area_value_at_design_air_flow_rate",),
}
_WORDS = re.compile(r"[^a-z0-9]+")


def slug(words: str) -> str:
    words = re.sub(r"\[.*?\]", "", words.casefold()).strip()
    return _WORDS.sub("_", words.removeprefix("design size ")).strip("_")


def table(eio: str, title: str) -> list[dict[str, str]]:
    """The rows of one report of eplusout.eio by the names in its heading."""
    head, rows = None, []
    for line in eio.splitlines():
        cells = [c.strip() for c in line.split(",")]
        if cells[0] == f"! <{title}>":
            head = cells[1:]
        elif cells[0] == title and head:
            rows.append(dict(zip(head, cells[1:])))
    return rows


def sizes(eio: str) -> dict[tuple[str, str], dict[str, str]]:
    out: dict[tuple[str, str], dict[str, str]] = {}
    for r in table(eio, "Component Sizing Information"):
        out.setdefault((r["Component Type"].casefold(), r["Component Name"].casefold()), {})[slug(r["Input Field Description"])] = r["Value"]
    return out


def open_sizes(m: idf.Model) -> list[tuple[idf.Item, int, str]]:
    """Every field of equipment that EnergyPlus is to choose, also a blank one whose default says so. Sizing objects only steer the sizing runs."""
    found = []
    for item in m.items:
        if item.kind.casefold().startswith("sizing:"):
            continue
        for key, value in m.row(item).items():
            if str(value).casefold() == "autosize":
                found.append((item, m.sch.index_of(item.kind, key), key))
    return found


def fix_sizes(text: str, eio: str, sch: idf.Schema) -> tuple[str | None, list[dict[str, Any]], list[str]]:
    """The text with the reported size in each open field and without sizing runs, what was written, and what the report does not name. No text when anything is missing."""
    known, m, written, missing = sizes(eio), idf.Model(text, sch), [], []
    for item, index, key in reversed(open_sizes(m)):  # from the end, so that the places before it stay
        report = known.get((item.kind.casefold(), item.get(0).casefold()), {})
        value = next((report[k] for k in (key, *ALIAS.get(key, ())) if k in report), None)
        if value is None or idf.number(value) is None:
            missing.append(f"{item.kind} {item.get(0)}, {key}")
            continue
        m = m.set(item, index, value)
        written.append({"object": item.kind, "name": item.get(0), "field": key, "value": float(value)})
    if missing:
        return None, written[::-1], missing[::-1]
    for i in (0, 1, 2):
        m = m.set(m.one("SimulationControl"), i, "No")
    return m.text, written[::-1], []


def typical(epw: bytes) -> list[dict[str, Any]]:
    """A winter and a summer week. The weather file names its typical weeks; without that line the third week of January and of July."""
    out = []
    line = next((l for l in epw.decode("latin-1").splitlines()[:8] if l.upper().startswith("TYPICAL/EXTREME")), "")
    cells = [c.strip() for c in line.split(",")]
    for season, other in (("Winter", (1, 15)), ("Summer", (7, 15))):
        at = next((i for i, c in enumerate(cells) if c.startswith(season) and cells[i + 1:i + 2] == ["Typical"]), None)
        try:
            month, day = (int(n) for n in cells[at + 2].split("/"))
            why = f"{cells[at]}, named by the weather file"
        except (TypeError, ValueError, IndexError):
            (month, day), why = other, "the weather file names no typical week"
        if (dt.date(2025, month, day) - dt.date(2025, 1, 1)).days > 358:
            month, day = 12, 25
        out.append({"name": season.casefold(), "start": [month, day], "days": 7, "why": why})
    return out


def plan(text: str, epw: bytes, body: Mapping[str, Any], sch: idf.Schema | None) -> dict[str, Any]:
    """Everything that is fixed before the first simulation, or ValueError."""
    if sch is None:
        raise ValueError("this EnergyPlus has no Energy+.schema.epJSON, which names the fields")
    m = idf.Model(text, sch)
    own = m.one("Timestep")
    source = int(idf.number(own.get(0)) or 6) if own else 6
    steps = [source, *sorted({int(s) for s in body.get("steps") or (6, 60)} - {source})]
    bad = [s for s in steps if s not in STEPS]
    if bad:
        raise ValueError(f"EnergyPlus has no {bad[0]} time steps per hour; it allows {', '.join(map(str, STEPS))}")
    if len(steps) < 2:
        raise ValueError(f"the model has {source} time steps per hour already; name another number")
    periods = [dict(p) for p in body.get("periods") or typical(epw)]
    if len({p["name"] for p in periods}) != len(periods):
        raise ValueError("every period needs its own name")
    for p in periods:
        if p["days"] > MAX_DAYS and p["days"] != 365:
            raise ValueError(f"a period has at most {MAX_DAYS} days, or 365 for the whole year")
        study.period_text(text, tuple(p["start"]), p["days"])  # ValueError when it does not fit the year
    sized = open_sizes(m)
    groups = ["resized", "fixed"] if sized else ["fixed"]
    total = len(periods) * len(groups) * len(steps)
    if total > MAX_CASES:
        raise ValueError(f"{total} simulations are more than {MAX_CASES}; choose fewer periods or time steps")
    window = next((w for w in WINDOWS if all(w * s % 60 == 0 for s in steps)), None)
    if window is None:
        raise ValueError("these time steps share no window of an hour or less, so their peaks can not be compared")
    average = next((idf.number(i.get(2)) for i in m.all("Sizing:Parameters") if i.get(2)), None)
    return {"source_steps": source, "steps": steps, "periods": periods, "groups": groups, "autosized_fields": len(sized), "window_minutes": window, "sizing_steps": average, "people": any(m.all("People")), "total": total}


def _row(steps: int, r: Mapping[str, Any], area: float | None, planned: Mapping[str, Any], sized: bool) -> dict[str, Any]:
    messages = (r["log"] or {}).get("messages", [])
    energy = {n: round(sum(v), 3) for n, v in r["monthly_kwh"].items()}
    fuels = {n: v for n, v in energy.items() if n in ("electricity", "gas", *study.FUELS)}
    people = {z.partition("|")[2] for z in r["unmet_h"]}
    unmet = {what: {"worst_zone_h": max((h for n, h in r["unmet_h"].items() if n.startswith(what + "|")), default=None), "zone_hours": round(sum(h for n, h in r["unmet_h"].items() if n.startswith(what + "|")), 3)} for what in study.UNMET}
    if not planned["people"]:
        unmet |= {"heating_occupied": None, "cooling_occupied": None}  # without People objects EnergyPlus counts no occupied hour, and 0 would look like comfort
    average = planned["sizing_steps"]
    return {"steps_per_hour": steps, "state": "done", "effective_steps_per_hour": r["steps_per_hour"], "energy_kwh": energy, "fuels_kwh": fuels,
            "kwh_per_m2_in_this_period": round(sum(fuels.values()) / area, 4) if area else None,
            "peak_w": {n: p["w"] for n, p in r["window_peak_w"].items()}, "own_step_peak_w": {n: p["w"] for n, p in r["peak_w"].items()}, "unmet": unmet, "zones": len(people),
            "sizing_average_minutes": None if not sized else round((average or steps) * 60 / steps, 2), "sizing_average_from": None if not sized else "Sizing:Parameters" if average else "blank, so EnergyPlus takes one hour",
            "controller_sampling_minutes": 60 / steps, "system_steps": r["system_steps"], "shortest_system_step_minutes": r["shortest_system_step_minutes"], "system_steps_per_zone_step": round(r["system_steps"] / max(r["steps"], 1), 2),
            "warmup_days": next((int(float(d["NumberofWarmupDays"])) for d in reversed(table(r["eio"], "Environment:WarmupDays"))), None),
            "runtime_s": r["runtime_s"], "ms_per_simulated_minute": r["ms_per_simulated_minute"], "memory_mb": r["memory_mb"], "warnings": (r["log"] or {}).get("warning"), "severe": (r["log"] or {}).get("severe"),
            "convergence_messages": [m["message"][:200] for m in messages if re.search(r"converge|iteration", m["message"], re.I)][:5], "case_sha256": r["case_sha256"], "from_cache": r["from_cache"]}


def _far(base: Mapping[str, Any], r: Mapping[str, Any]) -> dict[str, Any]:
    """How far a case is from the case at the time step of the model, in the same group. Peaks are means over the common window."""
    seen = study.differences({**base, "peak_w": base["window_peak_w"]}, {**r, "peak_w": r["window_peak_w"]})
    zones = seen["zone_temperature_k"]
    worst = max(zones, key=lambda z: zones[z]["rmse"], default=None)
    return {"energy": seen["energy"], "peak": seen["peak"], "zone_k": {"worst_zone": worst, **zones[worst]} if worst else None, "supply_k": seen["supply_temperature_k"]}


def _large(far: Mapping[str, Any]) -> list[str]:
    out = []
    for n in ("electricity", "gas", *study.FUELS):
        pct = far["energy"].get(n, {}).get("difference_pct")
        if pct is not None and abs(pct) > SMALL["energy_pct"]:
            e = far["energy"][n]
            out.append(f"{n.replace('_', ' ')} by {e['kwh'] - e['reference_kwh']:+.1f} kWh ({pct:+.1f} %)")
        pct = far["peak"].get(n, {}).get("difference_pct")
        if pct is not None and abs(pct) > SMALL["peak_pct"]:
            p = far["peak"][n]
            out.append(f"the {n.replace('_', ' ')} peak by {(p['w'] - p['reference_w']) / 1000:+.2f} kW ({pct:+.1f} %)")
    if far["zone_k"] and far["zone_k"]["rmse"] > SMALL["zone_k"]:
        out.append(f"the room temperature by {far['zone_k']['rmse']:.2f} K RMS in {far['zone_k']['worst_zone']}")
    return out


def run(text: str, weather: bytes, adapter: Any, planned: Mapping[str, Any], workers: int, stop: threading.Event, progress: Callable[..., None]) -> dict[str, Any]:
    sch = idf.schema(adapter.root)
    detail = {"window_minutes": planned["window_minutes"], "zones": [z.get(0) for z in idf.Model(text).all("Zone")]}
    done, total = 0, planned["total"]

    def cases(rows: list[tuple[str, str]]) -> dict[str, Any]:
        nonlocal done
        before = done
        got = study.run_cases(rows, weather, adapter, workers, stop, lambda n, _: progress(before + n, total), detail)
        done += len(rows)
        progress(done, total)
        if stop.is_set():
            raise RuntimeError("cancelled")
        return got

    source, out, fixed, note = planned["source_steps"], [], text, None
    base = {"start": planned["periods"][0]["start"], "days": planned["periods"][0]["days"]}
    copied: dict[str, Any] | None = None
    if planned["autosized_fields"]:
        first = cases([("first", study.period_text(text, tuple(base["start"]), base["days"], source))])["first"]
        done -= 1  # the same case comes again below, from the store of results
        if "error" in first:
            raise RuntimeError(f"the model with its own time step failed: {first['error']}")
        fixed, written, missing = fix_sizes(text, first["eio"], sch)
        note = f"EnergyPlus does not report {len(missing)} of its sizes, for example {missing[0]}. So there are no cases with fixed sizes." if missing else None
        copied = {"fields": len(written), "missing": missing[:20], "from_steps_per_hour": source, "sizes": written[:2000]}
    for p in planned["periods"]:
        for group in planned["groups"]:
            words = text if group == "resized" else fixed
            if words is None:
                out.append({"period": p["name"], "group": group, "state": "not possible", "why": note, "cases": []})
                continue
            got = cases([(str(s), study.period_text(words, tuple(p["start"]), p["days"], s)) for s in planned["steps"]])
            own = got[str(source)]
            rows: list[dict[str, Any]] = []
            for s in planned["steps"]:
                r = got[str(s)]
                if "error" in r:
                    rows.append({"steps_per_hour": s, "state": "failed", "error": r["error"]})
                    continue
                area = sum(float(z["Floor Area {m2}"]) * float(z["Zone Multiplier"]) * float(z["Zone List Multiplier"]) for z in table(r["eio"], "Zone Information") if z.get("Part of Total Building Area", "Yes") == "Yes")
                row = _row(s, r, area, planned, group == "resized")
                if s != source and "error" not in own:
                    row["from_source"] = _far(own, r)
                    row["large"] = _large(row["from_source"])
                    if group == "resized":
                        a, b = sizes(own["eio"]), sizes(r["eio"])
                        moved = [(100 * (float(b[k][f]) - float(v)) / float(v), k[1], f) for k in a if k in b for f, v in a[k].items() if f in b[k] and idf.number(v) and idf.number(b[k][f]) is not None]
                        most = max(moved, key=lambda x: abs(x[0]), default=None)
                        row["sizes"] = {"compared": len(moved), "changed": sum(abs(x[0]) > 0.1 for x in moved), "largest": {"name": most[1], "field": most[2], "difference_pct": round(most[0], 2)} if most else None}
                rows.append(row)
            out.append({"period": p["name"], "group": group, "state": "done", "cases": rows, **({"_own": own} if "error" not in own else {})})
    checks = []
    for p in planned["periods"]:
        pair = {o["group"]: o.pop("_own", None) for o in out if o["period"] == p["name"]}
        if pair.get("resized") and pair.get("fixed"):
            far = _far(pair["resized"], pair["fixed"])
            worst = max((abs(v["difference_pct"]) for v in far["energy"].values() if v["difference_pct"] is not None), default=0.0)
            checks.append({"period": p["name"], "largest_energy_difference_pct": worst, "ok": worst <= COPIED_PCT, "zone_k": far["zone_k"]})
    return {"format": FORMAT, "source_steps": source, "steps": planned["steps"], "periods": planned["periods"], "window_minutes": planned["window_minutes"], "groups": out, "copied_sizes": copied, "copied_sizes_proof": checks,
            "limits": SMALL, "says": says(planned, out, checks), "engine": adapter.build(),
            "same_in_all_cases": ["the text apart from Timestep, the days and, in the fixed group, the sizes", "the weather file. It has hourly values, and EnergyPlus draws lines between them for shorter steps", "schedules and controls of the model", "the tolerance for unmet hours",
                                  "the way to begin: each case repeats its first day until it settles. warmup_days says how often"],
            "not_the_same": ["thermostats and controls look once in each time step, so a shorter step is also a faster control"],
            "not_tested": ["other weeks" if all(p["days"] < 365 for p in planned["periods"]) else "other years", "other weather", "heat conduction methods; see POST /api/experiments", "agreement with a measurement"],
            "note": "All differences are between simulations. More steps are not a measurement and not a better calibration. The model, its score and its calibration are unchanged."}


def says(planned: Mapping[str, Any], out: list[dict[str, Any]], checks: list[dict[str, Any]]) -> list[str]:
    """What the numbers allow somebody to say, in words."""
    words = []
    if checks and not all(c["ok"] for c in checks):
        words.append("The copied sizes do not repeat the first result, so the fixed group proves nothing here.")
    for p in planned["periods"]:
        by = {o["group"]: {c["steps_per_hour"]: c for c in o["cases"] if c["state"] == "done" and "large" in c} for o in out if o["period"] == p["name"]}
        for s in planned["steps"][1:]:
            for group, start in (("fixed", "With the same equipment"), ("resized", "With equipment sized again")):
                c = by.get(group, {}).get(s)
                if c:
                    words.append(f"{p['name']}: {start}, {s} instead of {planned['source_steps']} steps per hour " + (f"changes {', '.join(c['large'])}." if c["large"] else "changes less than the limits below."))
    if any(c.get("large") for o in out for c in o["cases"]):
        words.append("Before anything is changed: look at the cases with large differences, and check a changed model again. An accepted calibration belongs to the time step with which it was made.")
    elif words:
        words.append("Leave the time step as it is, unless a method of the model needs a shorter one.")
    return words
