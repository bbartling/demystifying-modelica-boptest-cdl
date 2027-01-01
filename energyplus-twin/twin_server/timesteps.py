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
# Screening limits of this service, not of a standard: below all of them the time step hardly matters. A fuel or a peak that is almost zero in
# the reference has no percentage, so its change counts from energy_kwh and peak_w on.
SMALL = {"energy_pct": 1.0, "energy_kwh": 1.0, "peak_pct": 5.0, "peak_w": study.ON_W, "zone_k": 0.2}
COPIED = {"energy_pct": 0.5, "energy_kwh": 0.5, "peak_pct": 1.0, "peak_w": study.ON_W, "zone_k": 0.05}  # the same model twice; the copied sizes have five digits in the report of EnergyPlus
LIMITS_ARE = "Screening limits of this service. They come from no standard and say nothing about agreement with a measurement."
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


def most_water(eio: str, coils: Mapping[str, Mapping[str, Any]]) -> dict[str, float]:
    """The largest water flow of each coil in kg/s: the number in the model, else the one that EnergyPlus chose."""
    found, out = sizes(eio), {}
    for name, p in coils.items():
        kind, called = (x.casefold() for x in p["coil"])
        mine = found.get((kind, called), {})
        most = p.get("most_m3_s") or idf.number(mine.get("design_water_flow_rate") or mine.get("maximum_water_flow_rate") or "")
        if most:
            out[name] = float(most) * (983.0 if "heating" in kind else 1000.0)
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
    expected = {n.partition("|")[2] for x in (base, r) for n in x["series"] if n.startswith("zone_temperature_k|")}
    unmet = {}
    for what in study.UNMET:
        a, b = ({n.partition("|")[2]: h for n, h in x["unmet_h"].items() if n.partition("|")[0] == what} for x in (base, r))
        unmet[what] = {"zone_hours": round(sum(b.values()) - sum(a.values()), 3), "largest_in_a_zone_h": max((round(b[z] - a[z], 3) for z in a), key=abs)} if a and a.keys() == b.keys() else None
    return {"energy": seen["energy"], "peak": seen["peak"], "zone_k": {"worst_zone": worst, **zones[worst]} if worst else None, "supply_k": seen["supply_temperature_k"], "unmet_h": unmet,
            "zones_compared": len(zones), "peaks_missing": sorted(n for n in {**base["monthly_kwh"], **r["monthly_kwh"]} if n not in base["window_peak_w"] or n not in r["window_peak_w"]), "zones_missing": sorted(expected - zones.keys())}


FUEL = ("electricity", "gas", *study.FUELS)


def _large(far: Mapping[str, Any], limits: Mapping[str, float] = SMALL, names: tuple[str, ...] | None = FUEL) -> list[str]:
    """What moved by more than the limits, each fuel for itself. names=None: every meter."""
    out = []

    def beyond(x: Mapping[str, Any] | None, change: str, pct: str, least: str) -> bool:
        if not x or x.get(change) is None:
            return False  # that is a gap, see _gaps
        return abs(x["difference_pct"]) > limits[pct] if x["difference_pct"] is not None else abs(x[change]) >= limits[least]

    words = lambda x: f" ({x['difference_pct']:+.1f} %)" if x["difference_pct"] is not None else ""
    for n in names or dict.fromkeys((*far["energy"], *far["peak"])):
        e, p = far["energy"].get(n), far["peak"].get(n)
        if beyond(e, "difference_kwh", "energy_pct", "energy_kwh"):
            out.append(f"{n.replace('_', ' ')} by {e['difference_kwh']:+.1f} kWh{words(e) or f' from almost nothing' * (e['reference_kwh'] < e['kwh']) or ' to almost nothing'}")
        if beyond(p, "difference_w", "peak_pct", "peak_w"):
            out.append(f"the {n.replace('_', ' ')} peak by {p['difference_w'] / 1000:+.2f} kW{words(p)}")
    if far["zone_k"] and far["zone_k"]["rmse"] > limits["zone_k"]:
        out.append(f"the room temperature by {far['zone_k']['rmse']:.2f} K RMS in {far['zone_k']['worst_zone']}")
    return out


def _gaps(far: Mapping[str, Any], every: bool = False) -> list[str]:
    """What could not be compared. With any of it nobody may say that two cases are alike."""
    out = []
    fuels = [n for n in FUEL if n in far["energy"]]
    if not fuels:
        out.append("no fuel was reported")
    for n in far["energy"] if every else fuels:
        if far["energy"][n]["difference_kwh"] is None:
            out.append(f"{n.replace('_', ' ')} was reported in only one of the two cases")
    for n in far["peaks_missing"]:
        if every or n in FUEL:
            out.append(f"the peak of {n.replace('_', ' ')} was not reported in both cases")
    if far["zones_missing"] or not far["zones_compared"]:
        out.append(f"the temperature of {len(far['zones_missing']) or 'every'} zone{'s' if len(far['zones_missing']) != 1 else ''} was not reported in both cases")
    return out


def _judge(far: Mapping[str, Any]) -> dict[str, Any]:
    large, gaps = _large(far), _gaps(far)
    return {"from_source": far, "large": large, "not_compared": gaps, "verdict": "different" if large else "not enough" if gaps else "alike"}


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
                    row |= _judge(_far(own, r))
                    if group == "resized":
                        a, b = sizes(own["eio"]), sizes(r["eio"])
                        moved = [(100 * (float(b[k][f]) - float(v)) / float(v), k[1], f) for k in a if k in b for f, v in a[k].items() if f in b[k] and idf.number(v) and idf.number(b[k][f]) is not None]
                        most = max(moved, key=lambda x: abs(x[0]), default=None)
                        row["sizes"] = {"compared": len(moved), "changed": sum(abs(x[0]) > 0.1 for x in moved), "largest": {"name": most[1], "field": most[2], "difference_pct": round(most[0], 2)} if most else None}
                rows.append(row)
            out.append({"period": p["name"], "group": group, "state": "done", "cases": rows, "_own": own})
    checks = [_copy_check(p["name"], {o["group"]: o.pop("_own", None) for o in out if o["period"] == p["name"]}) for p in planned["periods"]] if planned["autosized_fields"] else []
    for o in out:
        if o["group"] == "fixed" and checks and o["state"] == "done":
            o["usable"] = next(c["ok"] for c in checks if c["period"] == o["period"])
    return {"format": FORMAT, "source_steps": source, "steps": planned["steps"], "periods": planned["periods"], "window_minutes": planned["window_minutes"], "groups": out, "copied_sizes": copied, "copied_sizes_proof": checks,
            "limits": SMALL, "limits_are": LIMITS_ARE, "copy_limits": COPIED, "says": says(planned, out, checks), "engine": adapter.build(),
            "same_in_all_cases": ["the text apart from Timestep, the days and, in the fixed group, the sizes", "the weather file. It has hourly values, and EnergyPlus draws lines between them for shorter steps", "schedules and controls of the model", "the tolerance for unmet hours",
                                  "the way to begin: each case repeats its first day until it settles. warmup_days says how often"],
            "not_the_same": ["thermostats and controls look once in each time step, so a shorter step is also a faster control"],
            "not_tested": ["other weeks" if all(p["days"] < 365 for p in planned["periods"]) else "other years", "other weather", "heat conduction methods; see POST /api/experiments", "agreement with a measurement"],
            "note": "All differences are between simulations. More steps are not a measurement and not a better calibration. The model, its score and its calibration are unchanged."}


def _copy_check(period: str, own: Mapping[str, Mapping[str, Any] | None]) -> dict[str, Any]:
    """Does the case with copied sizes repeat the one that sized itself, in energy, peaks and rooms? Only then the fixed group of this period proves something."""
    pair = [own.get("resized"), own.get("fixed")]
    lost = [f"the case {what} {'failed' if r else 'does not exist'}" for what, r in zip(("that sized itself", "with copied sizes"), pair) if not r or "error" in r]
    if lost:
        return {"period": period, "state": "not checked", "ok": False, "why": lost, "largest_energy_difference_pct": None, "zone_k": None}
    far = _far(*pair)
    large, gaps = _large(far, COPIED, None), _gaps(far, every=True)
    return {"period": period, "state": "differs" if large else "not checked" if gaps else "repeats it", "ok": not large and not gaps, "why": large or gaps,
            "largest_energy_difference_pct": max((abs(v["difference_pct"]) for v in far["energy"].values() if v["difference_pct"] is not None), default=None),
            "largest_peak_difference_pct": max((abs(v["difference_pct"]) for v in far["peak"].values() if v["difference_pct"] is not None), default=None), "zone_k": far["zone_k"], "zones_compared": far["zones_compared"]}


def says(planned: Mapping[str, Any], out: list[dict[str, Any]], checks: list[dict[str, Any]]) -> list[str]:
    """What the numbers allow somebody to say, in words. Nothing is said about a group that proves nothing, and nothing is called alike with a gap."""
    words, verdicts, source = [], [], planned["source_steps"]
    unusable = {c["period"]: c for c in checks if not c["ok"]}
    for p in planned["periods"]:
        groups = {o["group"]: o for o in out if o["period"] == p["name"]}
        for group, start in (("fixed", "With the same equipment"), ("resized", "With equipment sized again")):
            o = groups.get(group)
            if o is None:
                continue
            if o["state"] != "done":
                verdicts.append("not enough")
                words.append(f"{p['name']}: {start} nothing can be said. {o['why']}")
                continue
            if group == "fixed" and p["name"] in unusable:
                verdicts.append("not enough")
                c = unusable[p["name"]]
                words.append(f"{p['name']}: {start} nothing can be said. " + ("The copied sizes do not repeat the first result: they change " if c["state"] == "differs" else "Whether the copied sizes repeat the first result is not known: ") + f"{', '.join(c['why'][:3])}.")
                continue
            rows = {c["steps_per_hour"]: c for c in o["cases"]}
            if rows[source]["state"] != "done":
                verdicts.append("not enough")
                words.append(f"{p['name']}: {start} nothing can be said, because the case with the {source} steps per hour of the model failed.")
                continue
            for s in planned["steps"][1:]:
                c = rows[s]
                if c["state"] != "done":
                    verdicts.append("not enough")
                    words.append(f"{p['name']}: {start}, the case with {s} steps per hour failed.")
                    continue
                verdicts.append(c["verdict"])
                gap = f" Not compared: {'; '.join(c['not_compared'][:3])}." if c["not_compared"] else ""
                worse = [f"{what.replace('_', ' ')} {u['zone_hours']:+.1f}" for what, u in c["from_source"]["unmet_h"].items() if u and abs(u["zone_hours"]) >= 0.1 and (planned["people"] or not what.endswith("occupied"))]
                words.append(f"{p['name']}: {start}, {s} instead of {source} steps per hour " + (f"changes {', '.join(c['large'])}." if c["large"] else "changes less than the limits below." if c["verdict"] == "alike" else "shows no large change in what was compared, and that is not enough to call them alike.") + gap
                             + (f" Hours in all zones that missed the setpoint: {', '.join(worse)}." if worse else "") + (f" EnergyPlus reported {len(c['convergence_messages'])} kinds of trouble to converge." if c.get("convergence_messages") else ""))
    if "different" in verdicts:
        words.append("Before anything is changed: look at the cases with large differences, and check a changed model again. An accepted calibration belongs to the time step with which it was made.")
    if "not enough" in verdicts:
        words.append("There is no conclusion that the time step does not matter, because not everything could be compared.")
    elif verdicts and "different" not in verdicts:
        words.append("Leave the time step as it is, unless a method of the model needs a shorter one.")
    return words
