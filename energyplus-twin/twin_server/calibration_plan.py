"""Decide what bills can say about a model, fit only that, and look at the holdout once.

The parts are kept apart on purpose. split() names the holdout before anything is simulated. study_plan() and fit() get the fit bills and
nothing else, so they can not use the holdout even by mistake. judge() comes last and gives nothing back to the fit.
"""
from __future__ import annotations

import datetime as dt
import math
import threading
from typing import Any, Callable, Iterable, Mapping, Sequence

from . import bills, identifiability, idf, study

STATEMENT = ("NMBE and CV(RMSE) are given with n and p; positive NMBE means that the model is too low. This is no statement of compliance with ASHRAE Guideline 14, which asks for more than two numbers.")
ENERGY = 0.05  # uncertainty of one bill, model error included, as a share of what this fuel uses in that many days
STEP = 0.05  # of the range, for slopes
MOST_STEPS = 8
STARTS = 3
CLOSE = 0.02  # of the range: starts that end nearer than this agree
NEVER = "The solver, the timestep, convection and other physics settings are never fitted to bills."
CATALOG: dict[str, dict[str, Any]] = {
    "infiltration": {"label": "Infiltration", "group": "weather", "share": (0.3, 3.0, 0.5), "kinds": {"ZoneInfiltration:DesignFlowRate": ("design_flow_rate_calculation_method", {
        "flow/zone": "design_flow_rate", "flow/area": "flow_rate_per_floor_area", "flow/exteriorarea": "flow_rate_per_exterior_surface_area", "flow/exteriorwallarea": "flow_rate_per_exterior_surface_area", "airchanges/hour": "air_changes_per_hour"})}},
    "plug_load": {"label": "Plug load density", "group": "electric load", "share": (0.5, 2.0, 0.25), "kinds": {"ElectricEquipment": ("design_level_calculation_method", {
        "equipmentlevel": "design_level", "watts/area": "watts_per_floor_area", "watts/person": "watts_per_person"})}},
    "lighting": {"label": "Lighting density", "group": "electric load", "share": (0.4, 2.0, 0.3), "kinds": {"Lights": ("design_level_calculation_method", {
        "lightinglevel": "lighting_level", "watts/area": "watts_per_floor_area", "watts/person": "watts_per_person"})}},
    "occupancy": {"label": "Occupancy", "group": "people", "share": (0.3, 2.0, 0.3), "kinds": {"People": ("number_of_people_calculation_method", {
        "people": "number_of_people", "people/area": "people_per_floor_area", "area/person": "floor_area_per_person"})}},
    "heating_efficiency": {"label": "Efficiency of gas heating", "group": "efficiency", "share": (0.8, 1.2, 0.05), "kinds": {"Coil:Heating:Fuel": (None, "burner_efficiency"), "Boiler:HotWater": (None, "nominal_thermal_efficiency")}},
    "schedule_shift": {"label": "Shift of the operating hours", "group": "schedule", "kinds": {}},
}
OUTSIDE = {
    "people": "outside of tier 0: people have no meter of their own, and their heat in a bill looks like other loads. Counts or a CO2 trace with known outdoor air would decide",
    "efficiency": "outside of tier 0: less efficiency and more leakage give the same gas bill. A flue gas test or the name plate decides; it stays as it is in the model",
    "schedule": "outside of tier 0: a bill holds the sum of all hours, so it can not see when they were. Hourly electricity would",
}


class Interrupted(Exception):
    """The job was asked to stop."""


# --- parameters of a model --------------------------------------------------------------------------
def _floor_areas(m: idf.Model) -> dict[str, float]:
    """m2 of each zone, from its field or from its floors."""
    area: dict[str, float] = {}
    for s in m.all("BuildingSurface:Detailed"):
        if m.value(s, "surface_type").casefold() != "floor":
            continue
        numbers = [idf.number(v) for v in s.fields[m.sch.index_of(s.kind, "number_of_vertices") + 1:] if v]
        if len(numbers) < 9 or len(numbers) % 3 or None in numbers:
            return {}
        points = [numbers[i:i + 3] for i in range(0, len(numbers), 3)]
        cross = [math.fsum(a[i] * b[j] - a[j] * b[i] for a, b in zip(points, points[1:] + points[:1])) / 2 for i, j in ((1, 2), (2, 0), (0, 1))]
        zone = m.value(s, "zone_name").casefold()
        area[zone] = area.get(zone, 0.0) + math.hypot(*cross)
    for z in m.all("Zone"):
        if (own := idf.number(m.value(z, "floor_area"))) is not None:
            area[z.get(0).casefold()] = own
    return area


def slots(m: idf.Model, key: str) -> list[dict[str, Any]]:
    """The fields that this parameter scales, one for each object. ValueError: a field without a number."""
    out = []
    for kind, (method, fields) in CATALOG[key]["kinds"].items():
        for item in m.all(kind):
            if key == "heating_efficiency" and "gas" not in m.value(item, "fuel_type", "NaturalGas").casefold():
                continue
            way = ""
            if method:
                way = m.value(item, method, m.sch.props(kind)[method].get("default", "")).casefold()
            field = fields[way] if method and way in fields else fields if not method else None
            value = idf.number(m.value(item, field, str(m.sch.props(kind).get(field, {}).get("default", "")))) if field else None
            if value is None:
                raise ValueError(f"{kind} {item.get(0)} has no plain number to change")
            out.append({"item": item, "kind": kind, "name": item.get(0), "field": field, "value": value, "way": way, "zone": item.get(1).casefold(), "inverse": way == "area/person"})
    return out


def describe(m: idf.Model, key: str) -> dict[str, Any]:
    """The value that stands for all objects of this parameter, in a unit that people use when the model allows it."""
    found = slots(m, key)
    live = [s for s in found if s["value"] > 0]
    if not found or not live:
        return {"objects": [f"{s['kind']} {s['name']}" for s in found], "value": None, "unit": None, "slots": []}
    value, unit, ways = 1.0, "times the values in the model", {s["way"] for s in live}
    if key == "infiltration" and ways == {"airchanges/hour"}:
        value, unit = math.fsum(s["value"] for s in live) / len(live), "air changes per hour, mean of the objects"
    elif key == "heating_efficiency":
        value, unit = math.fsum(s["value"] for s in live) / len(live), "gas to heat, mean of the objects"
    elif ways == {"watts/area"} and len({s["value"] for s in live}) == 1:
        value, unit = live[0]["value"], "W/m2"
    elif key in ("plug_load", "lighting") and not any("person" in w for w in ways):
        area = _floor_areas(m)
        if all(s["zone"] in area for s in live):
            total = math.fsum(area[z] for z in {s["zone"] for s in live})
            if total > 0:
                value, unit = math.fsum(s["value"] * (area[s["zone"]] if s["way"] == "watts/area" else 1) for s in live) / total, "W/m2 of the floor of the zones that have it"
    return {"objects": [f"{s['kind']} {s['name']}" for s in live], "value": float(f"{value:.6g}"), "unit": unit, "slots": live}


def candidates(m: idf.Model, asked: Sequence[Mapping[str, Any]], schedules_known: bool, more: Mapping[str, str]) -> list[dict[str, Any]]:
    """Every parameter of the catalog with its value, bounds and spread, and `locked` when that is decided before any simulation.
    more: parameter -> another reason to lock it."""
    wanted = {a["id"]: a for a in asked}
    if unknown := sorted(set(wanted) - set(CATALOG)):
        raise ValueError(f"{', '.join(unknown)}: not a parameter for bills; choose from {', '.join(CATALOG)}. {NEVER}")
    if len(wanted) != len(asked):
        raise ValueError("every parameter once")
    out = []
    for key, c in CATALOG.items():
        ask = wanted.get(key) or {}
        row: dict[str, Any] = {"id": key, "label": c["label"], "group": c["group"], "objects": [], "value": None, "unit": None, "low": None, "high": None, "prior": None, "prior_sd": None, "assumed": [], "evidence": ask.get("evidence") or "", "known": bool(ask.get("known")), "locked": None}
        out.append(row)
        if key == "schedule_shift":
            row["locked"] = "the schedules are known" if schedules_known else OUTSIDE["schedule"]
            continue
        try:
            row |= {k: v for k, v in describe(m, key).items() if k != "slots"}
        except ValueError as exc:
            row["locked"] = str(exc)
            continue
        if row["value"] is None:
            row["locked"] = "every such object is zero in the model, so there is nothing to scale" if row["objects"] else f"the model has no {' or '.join(c['kinds'])}{' for gas' if key == 'heating_efficiency' else ''}"
            continue
        now, given = row["value"], {k: ask.get(k) for k in ("low", "high", "prior", "prior_sd")}
        low, high, sd = (f * now for f in c["share"])
        default = {"low": low, "high": min(high, 1.0) if key == "heating_efficiency" else high, "prior": now, "prior_sd": sd}
        row |= {k: float(f"{(default[k] if v is None else v):.6g}") for k, v in given.items()}
        row["assumed"] = [k for k, v in given.items() if v is None]
        if not (0 < row["low"] < row["high"] and row["low"] <= now <= row["high"] and row["low"] <= row["prior"] <= row["high"]):
            raise ValueError(f"{key}: the value of the model, {now:g} {row['unit']}, and the prior have to be inside the bounds {row['low']:g} to {row['high']:g}, and the lower one above zero")
        if ask.get("known"):
            row["locked"] = f"known by the user: {row['evidence'] or 'no evidence given'}"
        elif c["group"] in OUTSIDE:
            row["locked"] = OUTSIDE[c["group"]]
        elif key in more:
            row["locked"] = more[key]
    return out


def scaled(m: idf.Model, values: Mapping[str, float]) -> str:
    """The text with these values. All objects of a parameter are scaled together, so their proportions stay."""
    edits = []
    for key, value in values.items():
        d = describe(m, key)
        by = value / d["value"]
        if abs(by - 1) < 1e-9:
            continue
        for s in d["slots"]:
            item, at = s["item"], m.sch.index_of(s["kind"], s["field"])
            new = f"{s['value'] / by if s['inverse'] else s['value'] * by:.8g}"
            if at < len(item.fields):
                edits.append((*item.spans[at], new))
            else:
                edits.append((item.end - 1, item.end - 1, ", " * (at - len(item.fields) + 1) + new))
    text = m.text
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def apply(text: str, sch: idf.Schema, values: Mapping[str, float]) -> str:
    return scaled(idf.Model(text, sch), values)


# --- fit, holdout or excluded -----------------------------------------------------------------------
def split(observations: Sequence[Mapping[str, Any]], holdout: Mapping[str, Any], faults: Sequence[Mapping[str, Any]], covered: Callable[[Mapping[str, Any]], str | None]) -> list[dict[str, Any]]:
    """Every observation gets one use and a reason. holdout: {start} for everything from this day, or {observations: ids}."""
    begin, named = holdout.get("start"), set(holdout.get("observations") or ())
    if (begin is None) == (not named):
        raise ValueError("name the holdout either by start or by observations")
    if unknown := sorted(named - {o["id"] for o in observations}):
        raise ValueError(f"the holdout names bills that are not there: {', '.join(unknown[:5])}")
    begin = begin and bills.day(begin).isoformat()
    for f in faults:
        if bills.day(f["end"]) <= bills.day(f["start"]) or not f["reason"].strip():
            raise ValueError("an excluded interval needs an end after its start, and a reason")
    out = []
    for o in observations:
        why = list(o["reasons"])
        why += [f"known fault from {f['start']} to {f['end']}: {f['reason']}" for f in faults if f.get("fuel") in (None, o["fuel"]) and o["start"] < bills.day(f["end"]).isoformat() and o["end"] > bills.day(f["start"]).isoformat()]
        if lost := covered(o):
            why.append(lost)
        held = o["id"] in named if named else o["start"] >= begin
        if not held and begin and o["end"] > begin:
            why.append(f"it crosses {begin}, where the holdout begins")
        out.append({**{k: o[k] for k in ("id", "fuel", "start", "end", "days", "kwh")}, "use": "excluded" if why else "holdout" if held else "fit",
                    "reason": "; ".join(why) if why else "named as holdout before any fit" if held else "for fitting", "named_as_holdout": held})
    fuels = {o["fuel"] for o in out if o["use"] == "fit"}
    for o in out:
        if fuels and o["use"] == "holdout" and o["fuel"] not in fuels:
            o.update(use="excluded", reason="no bill of this fuel is used for fitting, so it can not test the fit")
    held = [o for o in out if o["use"] == "holdout"]
    if not held:
        raise ValueError("no usable bill is left for the holdout; " + (next((f"{o['id']}: {o['reason']}" for o in out if o["named_as_holdout"]), f"no bill begins on or after {begin}")))
    fitted = [o for o in out if o["use"] == "fit"]
    if not fitted:
        raise ValueError("no usable bill is left for fitting; " + "; ".join(f"{o['id']}: {o['reason']}" for o in out if o["use"] == "excluded")[:400])
    for a in fitted:
        if twin := next((b["id"] for b in held if b["fuel"] == a["fuel"] and a["start"] < b["end"] and b["start"] < a["end"]), None):
            raise ValueError(f"{a['id']} and {twin} share days, so the holdout would be used for fitting")
    return out


def remarks(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """What the split itself can not show."""
    out = []
    months = lambda use, fuel: {(bills.day(o["start"]) + dt.timedelta(days=k)).month for o in rows if o["use"] == use and o["fuel"] == fuel for k in range(0, o["days"], 7)}
    for fuel in bills.FUELS:
        fit, held = months("fit", fuel), months("holdout", fuel)
        if fit and not held:
            out.append(f"{fuel}: no holdout, so nothing here can show whether the fit helps on other days")
        elif held and not fit:
            out.append(f"{fuel}: only holdout bills")
        elif held and len(fit) < 10:
            out.append(f"{fuel}: the fit bills touch only {len(fit)} of 12 months; the other seasons are extrapolated")
        elif held and len(held) < 10:
            out.append(f"{fuel}: the holdout touches only {len(held)} of 12 months; the other seasons stay untested")
    return out


# --- simulations ------------------------------------------------------------------------------------
class Bench:
    """Simulated energy of some observations for some values. It knows nothing else about the bills."""

    def __init__(self, text: str, sch: idf.Schema, adapter: Any, years: Mapping[int, Mapping[str, Any]], tz: str, steps: int | None, workers: int,
                 stop: threading.Event | None = None, progress: Callable[[int], None] = lambda n: None, cache: Any = None):
        """years: year -> {weather: bytes, utc_offset_h}. cache: get(key) and put(key, sums), so that a restart does not begin again."""
        self.text, self.sch, self.adapter, self.years, self.tz, self.steps = text, sch, adapter, years, tz, steps
        self.workers, self.stop, self.progress, self.cache = workers, stop, progress, cache
        self.simulations, self.reused, self.seconds, self.engine = 0, 0, [], adapter.build()
        self.known: dict[str, list[float]] = {}
        self.ready: dict[tuple[int, int | None], idf.Model] = {}

    def __call__(self, points: Sequence[Mapping[str, float]], observations: Sequence[Mapping[str, Any]], steps: int | None = None) -> list[list[float]]:
        offset = next(iter(self.years.values()))["utc_offset_h"]
        out = [[0.0] * len(observations) for _ in points]
        inside = [bills.pieces(o["start"], o["end"], self.tz, offset) for o in observations]
        for year, w in sorted(self.years.items()):
            own = [i for i, need in enumerate(inside) if year in need]
            if not own:
                continue
            part = [{k: observations[i][k] for k in ("fuel", "start", "end")} for i in own]
            mark = bills.digest([part, self.tz, offset, year])
            made = (year, steps or self.steps)
            if made not in self.ready:
                self.ready[made] = idf.Model(bills.year_text(self.text, *made), self.sch)
            cases = [scaled(self.ready[made], p) for p in points]
            keys = [f"{study.case_key(c, w['weather'], self.engine)}:{mark}" for c in cases]
            todo = {}
            for key, case in zip(keys, cases):
                if key not in self.known:
                    stored = self.cache.get(key) if self.cache else None
                    if stored is None:
                        todo[key] = case
                    else:
                        self.known[key], self.reused = stored, self.reused + 1
            if todo:
                self.check()
                before = self.simulations
                results = study.run_cases(list(todo.items()), w["weather"], self.adapter, self.workers, self.stop, lambda done, _total: self.progress(before + done))
                self.check()
                for key, r in results.items():
                    if "error" in r:
                        raise RuntimeError(f"a simulation failed: {r['error']}")
                    lacking = [f for f in {p["fuel"] for p in part} if sum(r["hourly"].get(bills.FUELS[f], [])) <= 0]
                    if lacking:
                        raise ValueError(f"the model uses no {' and no '.join(sorted(lacking))}, so it can not be compared with these bills. Leave them out, or correct the model first")
                    self.known[key] = bills.modelled({year: r}, part, self.tz, offset)
                    if self.cache:
                        self.cache.put(key, self.known[key])
                    if not r.get("from_cache") and r.get("runtime_s"):
                        self.seconds.append(r["runtime_s"])
                self.simulations += len(todo)
                self.progress(self.simulations)
            for row, key in zip(out, keys):
                for i, v in zip(own, self.known[key]):
                    row[i] += v
        return out

    def check(self) -> None:
        if self.stop is not None and self.stop.is_set():
            raise Interrupted("the job was stopped")


def sigmas(observations: Sequence[Mapping[str, Any]], share: float) -> list[float]:
    """Uncertainty of each bill in kWh: this share of what its fuel uses on average in as many days."""
    rate = {f: math.fsum(o["kwh"] for o in own) / sum(o["days"] for o in own) for f in bills.FUELS if (own := [o for o in observations if o["fuel"] == f])}
    if any(r <= 0 for r in rate.values()):
        raise ValueError("the bills for fitting add up to nothing for a fuel; exclude that fuel")
    return [share * rate[o["fuel"]] * o["days"] for o in observations]


# --- what the bills can decide ----------------------------------------------------------------------
def steps_used(asked: int | None, own: int) -> int:
    """A coarser step saves time. A finer one than that of the model would only take longer, so it is not used."""
    return min(asked or own, own)


def study_plan(parameters: Sequence[Mapping[str, Any]], observations: Sequence[Mapping[str, Any]], bench: Bench, share: float, own_steps: int | None = None) -> dict[str, Any]:
    """Move each parameter up and down, and say which ones the fit bills determine. observations: only those for fitting."""
    sigma = sigmas(observations, share)
    rows = [dict(p) for p in parameters]
    moving = [r for r in rows if r["value"] is not None]
    points: list[dict[str, float]] = [{}]
    for r in moving:
        step = min(2 * STEP * (r["high"] - r["low"]), r["prior_sd"])
        r["steps"] = [float(f"{max(r['low'], r['value'] - step):.6g}"), float(f"{min(r['high'], r['value'] + step):.6g}")]
        points += [{r["id"]: v} for v in r["steps"]]
    y = bench(points, observations)
    middle, columns = y[0], {}
    total = {f: math.fsum(v for v, o in zip(middle, observations) if o["fuel"] == f) for f in {o["fuel"] for o in observations}}
    for i, r in enumerate(moving):
        (a, b), low, high = r["steps"], y[1 + 2 * i], y[2 + 2 * i]
        slope = [(h - l) / (b - a) for l, h in zip(low, high)]
        columns[r["id"]] = [s * r["prior_sd"] / u for s, u in zip(slope, sigma)]
        change = {f: math.fsum(s for s, o in zip(slope, observations) if o["fuel"] == f) * r["prior_sd"] for f in total}
        r["sensitivity"] = {f: {"kwh_for_one_prior_sd": round(v, 2), "percent": round(100 * v / total[f], 3)} for f, v in sorted(change.items())}
        part, spread = (r["value"] - a) / (b - a), math.fsum((h - l) ** 2 for l, h in zip(low, high))
        r["nonlinearity"] = round(2 * math.sqrt(math.fsum((l + part * (h - l) - m) ** 2 for l, h, m in zip(low, high, middle)) / spread), 4) if spread and a < r["value"] < b else None
        r["slope"] = slope
    open_ = [r for r in moving if not r["locked"]]
    names = [r["id"] for r in moving]
    everything = identifiability.analyse(names, [columns[n] for n in names], 0, len(observations)) if names else None
    size = {n: math.sqrt(math.fsum(v * v for v in columns[n])) for n in names}
    # Tier 0 has room for one constant electric load. The one that moves the bills most is asked for; the other keeps its value.
    loads = sorted((r for r in open_ if r["group"] == "electric load"), key=lambda r: -size[r["id"]])
    for r in loads[1:]:
        alike = everything["similarity"][names.index(r["id"])][names.index(loads[0]["id"])]
        r["locked"] = f"bills can not separate it from {loads[0]['id']} (similarity {alike:.3f}), and tier 0 supports one constant electric load. Say that {loads[0]['id']} is known to fit this one"
    open_ = [r for r in open_ if not r["locked"]]
    asked = identifiability.analyse([r["id"] for r in open_], [columns[r["id"]] for r in open_], 0, len(observations)) if open_ else None
    fit_ = asked["fit"] if asked else []
    judged = {p["id"]: p for p in asked["parameters"]} if asked else {}
    overall = {p["id"]: p for p in everything["parameters"]} if everything else {}
    for r in rows:
        found = judged.get(r["id"])
        r["status"] = "eligible" if r["id"] in fit_ else "locked"
        reason = r.pop("locked") or found["reason"]
        r["reason"] = f"too few observations: {asked['gate']['reason']}" if found and "more parameters than the data support" in reason else reason
        if r["id"] in overall:  # with every doubt at once, also about what stays locked
            r["response"], r["remaining_uncertainty"] = overall[r["id"]]["response"], overall[r["id"]]["remaining_uncertainty"]
    doubtful = {r["id"]: columns[r["id"]] for r in moving if not r["known"]}  # what was measured adds no doubt
    out = {"parameters": rows, "fit": fit_, "gate": asked["gate"] if asked else identifiability.gate(0, len(observations), 0), "order": names, "similarity": everything and everything["similarity"], "correlation": everything and everything["correlation"],
           "condition_all": everything and everything["condition_all"], "condition_fit": asked and asked["condition_chosen"], "how_to_read": everything and everything["how_to_read"], "assumed_uncertainty": share,
           "prior_sensitivity": prior_sensitivity([columns[n] for n in fit_], fit_), "influence_of_locked": influence(doubtful, fit_, {r["id"]: r["prior_sd"] for r in moving}), "never": NEVER}
    if own_steps and bench.steps and own_steps != bench.steps:
        fine = bench([{}], observations, own_steps)[0]
        gap = {f: math.fsum(a - b for a, b, o in zip(middle, fine, observations) if o["fuel"] == f) for f in total}
        out["timestep_check"] = {"used_per_hour": bench.steps, "model_per_hour": own_steps, "largest_difference_in_bill_uncertainties": round(max(abs(a - b) / u for a, b, u in zip(middle, fine, sigma)), 4), "total_percent": {f: round(100 * v / total[f], 4) for f, v in gap.items()},
                                 "note": "The plan and the fit use the coarser step for every case alike. A candidate keeps the timestep of the model."}
    return out


def prior_sensitivity(columns: Sequence[Sequence[float]], names: Sequence[str]) -> dict[str, Any]:
    """How far an answer would move with its assumption, if the assumption counted as one more measurement."""
    if not names:
        return {"parameters": {}, "note": "nothing is fitted"}
    spread = identifiability.inverse([[identifiability._dot(a, b) + (i == j) for j, b in enumerate(columns)] for i, a in enumerate(columns)])
    share = {n: round(spread[i][i], 4) for i, n in enumerate(names)}
    return {"parameters": {n: {"answer_moves_by": v, "follows_the_prior": v > 0.1} for n, v in share.items()},
            "note": "Part of a shift of the assumed value that the answer would follow, if the assumption counted as a measurement. The fit does not count it: the prior only sets the scale and the bounds. Values that stay locked still move the answer; see influence_of_locked."}


def with_prior(columns: Sequence[Sequence[float]], rows: Sequence[Mapping[str, Any]], values: Mapping[str, float]) -> dict[str, dict[str, float]]:
    """What the answer would be if the expectation counted as one more measurement. A large difference means that it would be an echo of the expectation."""
    spread = identifiability.inverse([[identifiability._dot(a, b) + (i == j) for j, b in enumerate(columns)] for i, a in enumerate(columns)])
    gap = [(r["prior"] - values[r["id"]]) / r["prior_sd"] for r in rows]
    return {r["id"]: {"expected": r["prior"], "bills_alone": values[r["id"]], "with_expectation": float(f"{values[r['id']] + r['prior_sd'] * math.fsum(v * g for v, g in zip(spread[i], gap)):.6g}")} for i, r in enumerate(rows)}


def influence(columns: Mapping[str, Sequence[float]], fitted: Sequence[str], sd: Mapping[str, float]) -> dict[str, dict[str, float]]:
    """How far a fitted value moves when a locked one is wrong by one of its prior standard deviations: locked -> fitted -> change in its unit."""
    if not fitted:
        return {}
    a = [columns[n] for n in fitted]
    inv = identifiability.inverse([[identifiability._dot(x, y) for y in a] for x in a])
    out = {}
    for name, c in columns.items():
        if name not in fitted:
            side = [identifiability._dot(x, c) for x in a]
            out[name] = {n: float(f"{-math.fsum(v * s for v, s in zip(inv[i], side)) * sd[n]:.4g}") for i, n in enumerate(fitted)}
    return out


# --- the fit ---------------------------------------------------------------------------------------
def _solve(j: Sequence[Sequence[float]], r: Sequence[float], damp: float, z: Sequence[float]) -> list[float]:
    """One damped Gauss-Newton step inside the bounds 0 to 1. A number that is at a bound and wants to go further stays there."""
    grad = [identifiability._dot(c, r) for c in j]
    free = [i for i in range(len(z)) if not (z[i] <= 0 and grad[i] > 0) and not (z[i] >= 1 and grad[i] < 0) and any(j[i])]
    step = [0.0] * len(z)
    while free:
        a = [[identifiability._dot(j[p], j[q]) * (1 + damp * (p == q)) for q in free] for p in free]
        inv = identifiability.inverse(a)
        move = [-math.fsum(v * grad[q] for v, q in zip(row, free)) for row in inv]
        out = [i for i, d in zip(free, move) if (z[i] <= 0 and d < 0) or (z[i] >= 1 and d > 0)]
        if not out:
            for i, d in zip(free, move):
                step[i] = d
            break
        free = [i for i in free if i not in out]
    return [min(1.0, max(0.0, a + d)) - a for a, d in zip(z, step)]


def _descend(start: Sequence[float], n: int):
    """A coroutine: it yields places in 0 to 1 and gets the residuals there. So several starts share the processor."""
    z = list(start)
    ahead = [STEP if v + STEP <= 1 else -STEP for v in z]
    first = yield [z, *([v + h * (i == k) for i, v in enumerate(z)] for k, h in enumerate(ahead))]
    r = first[0]
    j = [[(b - a) / h for a, b in zip(r, moved)] for moved, h in zip(first[1:], ahead)]
    path, damp, why = [[*z]], 1e-3, "the largest number of steps"
    for _ in range(MOST_STEPS):
        step = _solve(j, r, damp, z)
        if max(map(abs, step)) < 5e-4:
            why = "the next step is smaller than 0.05 % of the range"
            break
        there = [a + d for a, d in zip(z, step)]
        got = (yield [there])[0]
        old, new = identifiability._dot(r, r), identifiability._dot(got, got)
        size = identifiability._dot(step, step)
        miss = [b - a - math.fsum(j[q][i] * step[q] for q in range(n)) for i, (a, b) in enumerate(zip(r, got))]
        j = [[c + m * step[k] / size for c, m in zip(j[k], miss)] for k in range(n)]  # Broyden: the slopes learn from every simulation, so they are not measured again
        if new < old:
            z, r, damp = there, got, damp / 10
            path.append([*z])
            if old - new < 1e-5 * max(old, 1e-12):
                why = "the misfit no longer changes"
                break
        else:
            damp = max(damp, 1e-3) * 30
            if damp > 1e6:
                why = "no smaller misfit in any direction"
                break
    return {"z": z, "residual": r, "path": path, "ended": why}


def fit(parameters: Sequence[Mapping[str, Any]], observations: Sequence[Mapping[str, Any]], bench: Bench, share: float) -> dict[str, Any]:
    """Bounded damped Gauss-Newton from three starts. parameters: those that may be fitted. observations: only those for fitting."""
    rows, n = list(parameters), len(parameters)
    if not rows or not observations:
        raise ValueError("nothing to fit")
    sigma, measured = sigmas(observations, share), [o["kwh"] for o in observations]
    width = [r["high"] - r["low"] for r in rows]
    real = lambda z: {r["id"]: float(f"{r['low'] + min(1.0, max(0.0, v)) * w:.8g}") for r, v, w in zip(rows, z, width)}

    def residuals(places: Sequence[Sequence[float]]) -> list[list[float]]:
        return [[(s - m) / u for s, m, u in zip(y, measured, sigma)] for y in bench([real(z) for z in places], observations)]

    starts = [[(r["value"] - r["low"]) / w for r, w in zip(rows, width)], *([(s[r["id"]] - r["low"]) / w for r, w in zip(rows, width)] for s in identifiability.multistart(rows, STARTS - 1))]
    walks = [_descend(s, n) for s in starts]
    asked, ends = {i: next(w) for i, w in enumerate(walks)}, {}
    while asked:
        order = [(i, z) for i, places in asked.items() for z in places]
        got = residuals([z for _, z in order])
        answers = {i: [r for (k, _), r in zip(order, got) if k == i] for i in asked}
        asked = {}
        for i, answer in answers.items():
            try:
                asked[i] = walks[i].send(answer)
            except StopIteration as end:
                ends[i] = end.value
    sse = {i: identifiability._dot(e["residual"], e["residual"]) for i, e in ends.items()}
    best = min(sse, key=lambda i: (sse[i], i))
    z = ends[best]["z"]
    # Slopes at the answer, on both sides, for its uncertainty.
    sides = [(max(0.0, v - STEP), min(1.0, v + STEP)) for v in z]
    around = residuals([[s if i == k else v for i, v in enumerate(z)] for k, side in enumerate(sides) for s in side])
    slope = [[(b - a) / (sides[k][1] - sides[k][0]) for a, b in zip(around[2 * k], around[2 * k + 1])] for k in range(n)]
    seen = all(any(c) for c in slope)
    spread = identifiability.inverse([[identifiability._dot(a, b) for b in slope] for a in slope]) if seen and identifiability.condition(slope) < 1e6 else None
    free = len(observations) - n
    scale = max(1.0, sse[best] / free) if free > 0 else 1.0  # bills that fit worse than assumed are less certain than assumed
    error = [math.sqrt(spread[i][i] * scale) if spread else math.inf for i in range(n)]
    profile = {}
    if spread:
        held = []
        for k in range(n):
            for side in (-2, -1, 1, 2):
                v = min(1.0, max(0.0, z[k] + side * error[k]))
                if abs(v - z[k]) < 1e-6:
                    continue
                others = [i for i in range(n) if i != k]
                place = [*z]
                place[k] = v
                if others:
                    inv = identifiability.inverse([[identifiability._dot(slope[a], slope[b]) for b in others] for a in others])
                    pull = [identifiability._dot(slope[a], slope[k]) * (v - z[k]) for a in others]
                    for a, row in zip(others, inv):
                        place[a] = min(1.0, max(0.0, z[a] - math.fsum(x * p for x, p in zip(row, pull))))
                held.append((k, place))
        for (k, place), r in zip(held, residuals([p for _, p in held])):
            rise = (identifiability._dot(r, r) - sse[best]) / scale
            profile.setdefault(rows[k]["id"], []).append({"held": real(place)[rows[k]["id"]], "others": {a: v for a, v in real(place).items() if a != rows[k]["id"]}, "misfit_rise": round(rise, 3), "bills_allow_it": rise < 4})
    values = real(z)
    finals = [{"start": real(starts[i]), "found": real(ends[i]["z"]), "misfit": round(math.sqrt(sse[i] / len(observations)), 4), "steps": len(ends[i]["path"]) - 1, "ended": ends[i]["ended"]} for i in sorted(ends)]
    apart = {r["id"]: max(abs(ends[i]["z"][k] - z[k]) for i in ends) for k, r in enumerate(rows)}
    return {"values": values, "parameters": [{"id": r["id"], "unit": r["unit"], "before": r["value"], "after": values[r["id"]], "low": r["low"], "high": r["high"], "standard_error": float(f"{error[k] * width[k]:.4g}") if spread else None,
                                              "interval_95": [float(f"{max(r['low'], values[r['id']] - 2 * error[k] * width[k]):.5g}"), float(f"{min(r['high'], values[r['id']] + 2 * error[k] * width[k]):.5g}")] if spread else None,
                                              "at_bound": "low" if z[k] < 1e-3 else "high" if z[k] > 1 - 1e-3 else None, "starts_differ_by": float(f"{apart[r['id']] * width[k]:.4g}")} for k, r in enumerate(rows)],
            "starts": finals, "starts_agree": max(apart.values()) <= CLOSE, "misfit": round(math.sqrt(sse[best] / len(observations)), 4), "misfit_scale": round(scale, 3), "profile": profile, "observations": len(observations), "parameters_fitted": n,
            "columns": {r["id"]: [c * r["prior_sd"] / w for c in slope[k]] for k, (r, w) in enumerate(zip(rows, width))}}


# --- the only look at the holdout -------------------------------------------------------------------
def score(measured: Sequence[float], modeled: Sequence[float], p: int) -> dict[str, Any]:
    if not measured:
        return {"n": 0, "p": p, "nmbe_pct": None, "cvrmse_pct": None, "note": "no bills"}
    try:
        out = study.score(list(measured), list(modeled), p)
    except ValueError:
        return {"n": len(measured), "p": p, "nmbe_pct": None, "cvrmse_pct": None, "note": "too few bills, or their mean is zero"}
    return {**out, **({"note": "few bills, so these numbers are uncertain themselves"} if len(measured) < 9 else {})}


def judge(rows: Sequence[Mapping[str, Any]], before: Sequence[float], after: Sequence[float], p: int) -> dict[str, Any]:
    """Both scores of both parts for each fuel. rows: fit and holdout observations in the order of the values."""
    out: dict[str, Any] = {}
    for fuel in sorted({r["fuel"] for r in rows}):
        out[fuel] = {}
        for use in ("fit", "holdout"):
            at = [i for i, r in enumerate(rows) if r["fuel"] == fuel and r["use"] == use]
            measured = [rows[i]["kwh"] for i in at]
            out[fuel][use] = {"before": score(measured, [before[i] for i in at], 0), "after": score(measured, [after[i] for i in at], p if use == "fit" else 0)}
        a, b = (out[fuel]["holdout"][k]["cvrmse_pct"] for k in ("before", "after"))
        out[fuel]["improves_holdout"] = None if a is None or b is None else b < a
    return out


def warnings_of(result: Mapping[str, Any], scores: Mapping[str, Any], plan: Mapping[str, Any]) -> list[str]:
    out = []
    for p in result["parameters"]:
        if p["at_bound"]:
            out.append(f"{p['id']} ended at its {p['at_bound']} bound. The bound decided, not the bills; look for what else is wrong before widening it")
        if p["interval_95"] and not p["at_bound"] and p["interval_95"][0] == p["low"] and p["interval_95"][1] == p["high"]:
            out.append(f"{p['id']}: every value between the bounds is possible")
        if p["standard_error"] is None:
            out.append(f"{p['id']}: no uncertainty could be computed, because the bills do not react to it at the answer")
    if not result["starts_agree"]:
        out.append("the three starts ended at different values, so the bills do not determine the answer")
    if result["misfit_scale"] > 1.5:
        out.append(f"the bills differ from the model more than was assumed (scale {result['misfit_scale']:g}). Something is wrong that no fitted number can repair, such as a schedule, a meter or a fault")
    for fuel, s in scores.items():
        if s["improves_holdout"] is False:
            out.append(f"{fuel}: the fitted model is not better on the holdout than the model before. Do not publish it for this fuel")
        elif s["improves_holdout"] is None:
            out.append(f"{fuel}: no holdout score, so nothing shows that the fit helps")
    for locked, effect in plan["influence_of_locked"].items():
        for p in result["parameters"]:
            move = abs(effect.get(p["id"], 0.0))
            if p["standard_error"] and move > p["standard_error"]:
                out.append(f"{p['id']} would move by {move:.3g} if {locked} is wrong by one prior standard deviation. That is more than its standard error of {p['standard_error']:.3g}, and good scores do not show it")
    return out


def with_locked(result: Mapping[str, Any], plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The uncertainty of each fitted value together with the doubt about what stayed locked."""
    out = []
    for p in result["parameters"]:
        extra = math.sqrt(math.fsum(e.get(p["id"], 0.0) ** 2 for e in plan["influence_of_locked"].values()))
        both = None if p["standard_error"] is None else math.hypot(p["standard_error"], extra)
        out.append({**p, "from_locked": float(f"{extra:.4g}"), "standard_error_with_locked": both and float(f"{both:.4g}"),
                    "interval_95_with_locked": both and [float(f"{max(p['low'], p['after'] - 2 * both):.5g}"), float(f"{min(p['high'], p['after'] + 2 * both):.5g}")]})
    return out


def pairs(rows: Iterable[Mapping[str, Any]], before: Sequence[float], after: Sequence[float]) -> list[dict[str, Any]]:
    return [{"id": r["id"], "use": r["use"], "fuel": r["fuel"], "start": r["start"], "end": r["end"], "days": r["days"], "billed_kwh": r["kwh"], "before_kwh": round(b, 2), "after_kwh": round(a, 2)} for r, b, a in zip(rows, before, after)]
