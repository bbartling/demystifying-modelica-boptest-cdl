"""A calibration plan for a building before it has point data: bills, a few open numbers, everything known kept fixed.

  python energyplus-twin/examples/calibration/billing_plan.py --out plan --write energyplus-twin/examples/calibration/RESULTS.md

The building, its bills and its weather are made. The two-zone model gets gas heating and lights; a changed copy of it pays the bills. The
first year is for fitting, the second year with other weather is only looked at once. The result is a candidate file. This program knows no
server and publishes nothing: a person imports the candidate, checks it, and can go back to the revision before it.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import json
import math
import random
import sys
import threading
from pathlib import Path
from typing import Any, Mapping, Sequence

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent), str(HERE.parents[2])]

from calibration_fit import Bill, metrics, validate_bills  # noqa: E402
from twin_server import identifiability, idf, study  # noqa: E402
from twin_server.eplus_adapter import EnergyPlusAdapter  # noqa: E402

MODEL = HERE.parents[1] / "two_zone" / "two_zone.idf"
AREA_M2 = 80.0  # of each zone
STEPS = 4  # an hour; the live model uses 60
BILL_SIGMA = 0.02  # assumed uncertainty of a bill, as a share of the mean bill
LIMITS = {"nmbe_pct": 5.0, "cvrmse_pct": 15.0, "source": "the monthly limits usually quoted from ASHRAE Guideline 14. Meeting them here is no statement of compliance: the bills are made, and the guideline asks for more than two numbers"}
OPEN: dict[str, dict[str, Any]] = {
    "infiltration_ach": {"value": 0.3, "low": 0.1, "high": 0.9, "sd": 0.15, "unit": "air changes per hour", "source": "assumed, never measured", "objects": ["Zone A Infiltration", "Zone B Infiltration"]},
    "plugs_factor": {"value": 1.0, "low": 0.6, "high": 1.6, "sd": 0.2, "unit": f"times 500 W in zone A and 3,500 W in zone B ({500 / AREA_M2:.2f} and {3500 / AREA_M2:.2f} W/m²)", "source": "counted once during a visit", "objects": ["Zone A Gains", "Zone B Gains"]},
    "lights_w_m2": {"value": 8.0, "low": 3.0, "high": 16.0, "sd": 2.5, "unit": "W/m²", "source": "typical for the age of the building", "objects": ["Zone A Lights", "Zone B Lights"]},
    "burner_efficiency": {"value": 0.80, "low": 0.70, "high": 0.95, "sd": 0.04, "unit": "gas to heat", "source": "name plate", "objects": ["every Coil:Heating:Fuel"]},
    "cooling_cop": {"value": 3.0, "low": 2.2, "high": 4.0, "sd": 0.3, "unit": "at rated conditions, high speed", "source": "name plate", "objects": ["AHU Cooling Coil"]},
}
FIXED = {"all schedules and setpoints": "read from the control system, so they are known", "minimum terminal flows": "from the commissioning report", "walls, roof, floor": "from the drawings; their loss looks like infiltration in a bill",
         "fan": "no measurement that shows it alone", "convection, heat balance, time step": "choices of the solver, never fitted to bills"}
TRUTH = {"infiltration_ach": 0.44, "plugs_factor": 1.12, "lights_w_m2": 8.6, "burner_efficiency": 0.79, "cooling_cop": 2.85}
READ_ON = {"electricity": (1, 34, 62, 95, 123, 155, 184, 216, 247, 276, 309, 337, 366), "gas": (1, 29, 60, 88, 120, 149, 181, 211, 243, 272, 303, 335, 366)}  # day of the year, end of the bill excluded


def with_gas(text: str) -> str:
    """The two-zone model with gas coils and lights."""
    m = idf.Model(text)
    coils = [i.fields for i in m.all("Coil:Heating:Electric")]
    m = m.without("Coil:Heating:Electric")
    for name, schedule, _efficiency, *rest in coils:
        m = m.append("Coil:Heating:Fuel", [name, schedule, "NaturalGas", 0.8, *rest])
    text = m.text.replace("Coil:Heating:Electric,", "Coil:Heating:Fuel,")  # where branches and terminals name the kind
    return text + "".join(f"\nLights,\n  Zone {z} Lights,\n  Zone {z},\n  Internal Gains,\n  Watts/Area,\n  ,\n  8.0,\n  ,\n  0,\n  0.4,\n  0.2,\n  0;\n" for z in "AB")


def apply(text: str, values: Mapping[str, float]) -> str:
    m = idf.Model(text, idf.schema(EnergyPlusAdapter().root))

    def put(kind: str, name: str | None, field: str, value: Any) -> None:
        nonlocal m
        for n in [i.get(0) for i in m.all(kind) if name is None or i.get(0) == name]:
            item = m.one(kind, n)
            at = m.sch.index_of(m.sch.name(item.kind), field)
            m = m.set(item, at, repr(round(value(float(item.get(at))) if callable(value) else value, 6)))
    for key, v in values.items():
        if key == "infiltration_ach":
            put("ZoneInfiltration:DesignFlowRate", None, "air_changes_per_hour", v)
        elif key == "plugs_factor":
            put("ElectricEquipment", None, "design_level", lambda now, v=v: now * v)
        elif key == "lights_w_m2":
            put("Lights", None, "watts_per_floor_area", v)
        elif key == "burner_efficiency":
            put("Coil:Heating:Fuel", None, "burner_efficiency", v)
        elif key == "cooling_cop":
            put("Coil:Cooling:DX:TwoSpeed", None, "high_speed_gross_rated_cooling_cop", v)
        else:
            raise ValueError(f"unknown parameter {key}")
    return m.text


def made_year(epw: bytes, seed: int, shift: float) -> bytes:
    """Another year: whole days are warmer or colder than in the file. Relative humidity stays."""
    rng, lines, offset = random.Random(seed), epw.decode("latin-1").splitlines(), 0.0
    for i in range(8, len(lines)):
        if (i - 8) % 24 == 0:
            offset = 0.8 * offset + rng.gauss(0, 1.3)
        f = lines[i].split(",")
        f[6], f[7] = (f"{float(v) + offset + shift:.1f}" for v in f[6:8])
        lines[i] = ",".join(f)
    return ("\n".join(lines) + "\n").encode("latin-1")


def bills_of(result: Mapping[str, Any], year: int, split: str) -> list[Bill]:
    """Energy between two readings. Electricity and gas are read on different days."""
    day = lambda n: (dt.date(year, 1, 1) + dt.timedelta(days=n - 1)).isoformat()
    return [Bill(day(a), day(b), fuel, math.fsum(result["hourly"][fuel][(a - 1) * 24:(b - 1) * 24]), split) for fuel, days in READ_ON.items() for a, b in zip(days, days[1:])]


class Plan:
    def __init__(self, workers: int = 4, seed: int = 5):
        self.adapter, self.workers, self.simulations, self.lock = EnergyPlusAdapter(), workers, 0, threading.Lock()
        self.text = with_gas(MODEL.read_text(encoding="utf-8"))
        self.years = {2024 + n: made_year(self.adapter.weather(), seed + n, shift) for n, shift in ((1, 0.0), (2, 1.2))}  # 2025 and 2026 have 365 days
        rng = random.Random(seed)
        real = {year: self.run([TRUTH], year)[0] for year in self.years}
        self.bills = [Bill(b.start, b.end, b.fuel, round(b.kwh * (1 + rng.gauss(0, 0.01)), 1), b.split) for year, split in ((2025, "train"), (2026, "validation")) for b in bills_of(real[year], year, split)]
        validate_bills(self.bills)
        self.mean = {f: sum(b.kwh for b in self.bills if b.fuel == f and b.split == "train") / 12 for f in READ_ON}

    def run(self, cases: Sequence[Mapping[str, float]], year: int) -> list[dict[str, Any]]:
        texts = [(str(i), study.period_text(apply(self.text, c), steps=STEPS)) for i, c in enumerate(cases)]
        out = study.run_cases(texts, self.years[year], self.adapter, self.workers)
        if bad := next((r["error"] for r in out.values() if "error" in r), None):
            raise RuntimeError(bad)
        with self.lock:
            self.simulations += sum(not r["from_cache"] for r in out.values())
            print(f"{self.simulations} simulated years", file=sys.stderr, flush=True)
        return [out[str(i)] for i in range(len(cases))]

    def predicted(self, cases: Sequence[Mapping[str, float]], year: int = 2025) -> list[list[float]]:
        return [[b.kwh for b in bills_of(r, year, "train")] for r in self.run(cases, year)]

    def slopes(self, names: Sequence[str], at: Mapping[str, float], share: float) -> list[list[float]]:
        """Change of each bill for the whole range of a parameter, from a step of this share of the range, inside the bounds."""
        cases, widths = [], []
        for n in names:
            low, high = OPEN[n]["low"], OPEN[n]["high"]
            step = share * (high - low)
            a, b = max(low, at[n] - step), min(high, at[n] + step)
            cases += [{**at, n: a}, {**at, n: b}]
            widths.append((b - a) / (high - low))
        y = self.predicted(cases)
        return [[(h - l) / w for l, h in zip(y[2 * i], y[2 * i + 1])] for i, w in enumerate(widths)]

    def fit(self, names: Sequence[str], start: Mapping[str, float], prior: float = 0.0, others: Mapping[str, float] | None = None) -> dict[str, Any]:
        """Bounded least squares on the bills of the first year. prior 1 counts what was assumed as one more measurement of each parameter. others: values of what is not fitted here."""
        import numpy as np
        from scipy.optimize import least_squares

        train = [b for b in self.bills if b.split == "train"]
        base = {**{n: p["value"] for n, p in OPEN.items()}, **(others or {})}
        width = {n: OPEN[n]["high"] - OPEN[n]["low"] for n in names}
        real = lambda z: {**base, **{n: OPEN[n]["low"] + float(v) * width[n] for n, v in zip(names, z)}}
        sigma = [BILL_SIGMA * self.mean[b.fuel] for b in train]

        def gaps(z):
            now = real(z)
            r = [(s - b.kwh) / u for s, b, u in zip(self.predicted([now])[0], train, sigma)]
            return np.array(r + [prior * (now[n] - OPEN[n]["value"]) / OPEN[n]["sd"] for n in names])

        def jacobian(z):
            columns = self.slopes(names, real(z), 0.05)
            top = np.array([[v / u for v, u in zip(c, sigma)] for c in columns]).T
            return np.vstack([top, np.diag([prior * width[n] / OPEN[n]["sd"] for n in names])])
        result = least_squares(gaps, [(start[n] - OPEN[n]["low"]) / width[n] for n in names], jac=jacobian, bounds=(0, 1), xtol=1e-3, ftol=1e-4, max_nfev=6)
        found = real(result.x)
        return {"start": {n: round(start[n], 4) for n in names}, "found": {n: round(found[n], 4) for n in names}, "misfit": round(float(np.sqrt(np.mean(result.fun[:len(train)] ** 2))), 4), "success": bool(result.success), "at_bound": [n for n, z in zip(names, result.x) if z < 1e-3 or z > 1 - 1e-3]}

    def scores(self, values: Mapping[str, float], p: int) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for year, split in ((2025, "train"), (2026, "validation")):
            modeled = self.predicted([values], year)[0]
            rows = [(b, m) for b, m in zip([b for b in self.bills if b.split == split], modeled)]
            for fuel in READ_ON:
                pairs = [(b.kwh, m) for b, m in rows if b.fuel == fuel]
                s = metrics([o for o, _ in pairs], [m for _, m in pairs], p if split == "train" else 0)
                out.setdefault(fuel, {})[split] = {**{k: round(v, 2) if isinstance(v, float) else v for k, v in s.items()}, "within_limits": abs(s["nmbe_pct"]) <= LIMITS["nmbe_pct"] and s["cvrmse_pct"] <= LIMITS["cvrmse_pct"]}
        return out


def carry_out(plan: Plan) -> dict[str, Any]:
    import numpy as np

    names, base = list(OPEN), {n: p["value"] for n, p in OPEN.items()}
    slopes = plan.slopes(names, base, 0.05)
    coarse = plan.slopes(names, base, 0.15)
    bend = {n: round(math.sqrt(sum((a - b) ** 2 for a, b in zip(x, y)) / max(sum(b * b for b in y), 1e-12)), 3) for n, x, y in zip(names, coarse, slopes)}
    fuels = [b.fuel for b in plan.bills if b.split == "train"]
    share = lambda n: OPEN[n]["sd"] / (OPEN[n]["high"] - OPEN[n]["low"])
    columns = [[v * share(n) / (BILL_SIGMA * plan.mean[f]) for v, f in zip(c, fuels)] for n, c in zip(names, slopes)]
    asked = identifiability.analyse(names, columns, 0, 24)
    chosen = asked["fit"]
    # What an electricity meter that is read every hour would add: the days of the year as separate observations.
    lots = []
    for n in names:
        step = 0.05 * (OPEN[n]["high"] - OPEN[n]["low"])
        low, high = plan.run([{**base, n: base[n] - step}, {**base, n: base[n] + step}], 2025)
        hours = [(h - l) / (2 * step) * OPEN[n]["sd"] for l, h in zip(low["hourly"]["electricity"], high["hourly"]["electricity"])]
        mean = plan.mean["electricity"] / 730
        gas = [c for c, f in zip(columns[names.index(n)], fuels) if f == "gas"]
        lots.append([h / (0.05 * mean * math.sqrt(24)) for h in hours] + gas)
    # The analysis uses only products of these columns, and the triangle of their QR decomposition has the same ones in five rows.
    small = np.linalg.qr(np.array(lots).T, mode="r").T.tolist()
    hourly = identifiability.analyse(names, small, 1, 365 + 12)
    starts = identifiability.multistart([{"id": n, "low": OPEN[n]["low"], "high": OPEN[n]["high"]} for n in chosen], 3)
    with concurrent.futures.ThreadPoolExecutor(3) as pool:  # each fit waits for its own simulations
        fits = list(pool.map(lambda s: plan.fit(chosen, s), starts))
        best = min(fits, key=lambda f: f["misfit"])
        # The pair that looks most alike, with everything else as fitted: hold one at several values and fit all the rest again.
        size, look = len(names), asked["similarity"]
        i, j = max(((i, j) for i in range(size) for j in range(i)), key=lambda p: abs(look[p[0]][p[1]]))
        held, free = names[i], names[j]
        others = {n: v for n, v in best["found"].items() if n not in (held, free)}
        steps = [OPEN[held]["value"] + k * OPEN[held]["sd"] for k in (-2, -1, 0, 1, 2)]
        middle = {n: OPEN[n]["value"] for n in (held, free)}
        line = [pool.submit(plan.fit, [free, *others], {**middle, **others}, 0.0, {held: v}) for v in steps]
        both = [pool.submit(plan.fit, [held, free], middle, prior, others) for prior in (0.0, 1.0)]
        profile = [{"held": round(v, 4), "found": f.result()["found"][free], "misfit": f.result()["misfit"]} for v, f in zip(steps, line)]
        free_fit, prior_fit = (f.result() for f in both)
    least = min(free_fit["misfit"], *(p["misfit"] for p in profile))
    for p in profile:  # 24 bills; 4 is about the 95 % limit for one number
        p["bills_allow_it"] = 24 * (p["misfit"] ** 2 - least ** 2) < 4
    values = {**base, **best["found"]}
    return {"asked": asked, "hourly": hourly, "step_check": bend, "fits": fits, "chosen": chosen, "best": best, "values": values, "before": plan.scores(base, 0), "after": plan.scores(values, len(chosen)),
            "alike": {"held": held, "free": free, "similarity": look[i][j], "profile": profile, "fit": free_fit, "with_prior": prior_fit}, "simulations": plan.simulations, "engine": plan.adapter.build(),
            "fixed": FIXED, "open": OPEN, "limits": LIMITS, "truth": TRUTH, "candidate": apply(plan.text, values)}


def report(r: dict[str, Any], bills: list[Bill]) -> str:
    row = lambda *c: "| " + " | ".join(str(x) for x in c) + " |"
    left = {p["id"]: p for p in r["asked"]["parameters"]}
    more = {p["id"]: p for p in r["hourly"]["parameters"]}
    out = ["# Calibration from bills, before any point data", "", "Written by `billing_plan.py`. **Building, bills and weather are made.** The true values are known here only because of that.", "",
           f"EnergyPlus {r['engine']['version']} ({r['engine']['build']}), {r['simulations']} simulated years. Twelve electricity and twelve gas bills of 2025, read on different days, are for fitting. The 24 bills of 2026, with weather that is 1.2 K warmer and has other cold spells, were compared once at the end.", "",
           "## The plan", "", row("Open number", "Assumed", "Range", "Spread of the assumption", "Unit", "Source", "Changes", "Bills decide it?", "With hourly electricity?"), row(*["---"] * 9)]
    for n, p in r["open"].items():
        out.append(row(n, p["value"], f"{p['low']} to {p['high']}", p["sd"], p["unit"], p["source"], ", ".join(p["objects"]), ("**fitted**" if left[n]["eligible"] else "no, " + left[n]["reason"]) + f"; {100 * left[n]['remaining_uncertainty']:.0f} % of the doubt remains", ("yes" if more[n]["eligible"] else "no, " + more[n]["reason"]) + f"; {100 * more[n]['remaining_uncertainty']:.0f} % remains"))
    out += ["", *(f"- Fixed: {k}. Reason: {v}." for k, v in r["fixed"].items()), "", f"All five together have a condition number of {r['asked']['condition_all']}, the chosen ones {r['asked']['condition_chosen']}. {r['asked']['gate']['reason']}.", "",
            f"Slopes from steps of 5 % and 15 % of the range differ by {', '.join(f'{100 * v:.0f} % for {n}' for n, v in r['step_check'].items())}.", "", "## Fit", "", row("Start", "Found", "Misfit, in bill uncertainties", "At a bound"), row(*["---"] * 4)]
    show = lambda d: ", ".join(f"{k} {v:g}" for k, v in d.items())
    out += [row(show(f["start"]), show(f["found"]), f["misfit"], ", ".join(f["at_bound"]) or "no") for f in r["fits"]]
    out += ["", f"True values: {show({n: r['truth'][n] for n in r['chosen']})}. A fitted value also absorbs the errors of what stayed fixed ({show({n: v for n, v in r['truth'].items() if n not in r['chosen']})} in truth), so it is not the true one.", "",
            "## Bills against the model", "", row("Fuel", "Year", "Fitted numbers p", "NMBE before", "CV(RMSE) before", "NMBE after", "CV(RMSE) after", "Within 5 % and 15 %"), row("---", "---", *["---:"] * 5, "---")]
    for fuel in r["after"]:
        for split, year in (("train", "2025, fitted"), ("validation", "2026, not used")):
            a, b = r["before"][fuel][split], r["after"][fuel][split]
            out.append(row(fuel, year, b["p"], f"{a['nmbe_pct']} %", f"{a['cvrmse_pct']} %", f"{b['nmbe_pct']} %", f"{b['cvrmse_pct']} %", "yes" if b["within_limits"] else "**no**"))
    out += ["", f"n is 12 for each line. NMBE is the sum of measured minus simulated over (n − p) times the mean bill, CV(RMSE) the root of the squared sum over (n − p), over the mean bill. The limits are {r['limits']['source']}.", "",
            f"## Two numbers that look alike in a bill: {r['alike']['held']} and {r['alike']['free']}", "", f"Their effects have a similarity of {r['alike']['similarity']}. Each line holds the first at one value and fits the second and the other fitted numbers again.", "",
            row(f"{r['alike']['held']}, held", f"{r['alike']['free']}, fitted", "Misfit", "Do the bills allow it?"), row(*["---"] * 4)]
    out += [row(p["held"], p["found"], p["misfit"], "yes" if p["bills_allow_it"] else "no") for p in r["alike"]["profile"]]
    allowed = [p for p in r["alike"]["profile"] if p["bills_allow_it"]]
    out += ["", f"The bills allow {len(allowed)} of {len(r['alike']['profile'])} lines, with {r['alike']['free']} from {min(p['found'] for p in allowed)} to {max(p['found'] for p in allowed)}. Fitting both at once gives {show(r['alike']['fit']['found'])}, misfit {r['alike']['fit']['misfit']}. "
            f"With the assumption counted as one more measurement it gives {show(r['alike']['with_prior']['found'])}, misfit {r['alike']['with_prior']['misfit']}. True values: {show({n: r['truth'][n] for n in (r['alike']['held'], r['alike']['free'])})}.", "",
            "A flue gas test of the burner, or a blower door test of the building, measures one of them directly. An hourly electricity meter hardly helps here: see the last column of the plan.", "", "## Bills", "", row("From", "To, not included", "Fuel", "kWh", "Use"), row("---", "---", "---", "---:", "---"), *(row(b.start, b.end, b.fuel, b.kwh, b.split) for b in bills)]
    return "\n".join(out) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, required=True, help="folder for candidate.idf, plan.json and bills.csv")
    p.add_argument("--write", type=Path)
    p.add_argument("--workers", type=int, default=2, help="simulations at the same time in each of three fits")
    a = p.parse_args()
    plan = Plan(a.workers)
    r = carry_out(plan)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "candidate.idf").write_text(r.pop("candidate"), encoding="utf-8", newline="\n")
    (a.out / "plan.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
    with (a.out / "bills.csv").open("w", encoding="utf-8", newline="") as stream:
        w = csv.writer(stream)
        w.writerow(["start", "end", "fuel", "kwh", "split"])
        w.writerows([b.start, b.end, b.fuel, b.kwh, b.split] for b in plan.bills)
    text = report(r, plan.bills)
    if a.write:
        a.write.write_text(text, encoding="utf-8", newline="\n")
    print(text)


if __name__ == "__main__":
    main()
