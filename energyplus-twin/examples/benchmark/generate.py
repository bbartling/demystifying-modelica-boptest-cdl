"""Made days of the two-zone VAV building, with and without faults, for a blind test of a fault detector.

  python energyplus-twin/examples/benchmark/generate.py OUTPUT --split graded --workers 4

Recordings have meaningless names. What was done to each one is written under sealed/, which a detector never opens.
GENERATOR.md describes the design and the labels.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import math
import multiprocessing
import os
import random
import secrets
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[1] / "forecast"), str(HERE.parents[2])]

import synthetic  # noqa: E402
from twin_server import idf, telemetry  # noqa: E402

FORMAT = "twin-benchmark/v1"
DEVELOPMENT_SEED = 20260701  # public on purpose: the development set is for tests and for work on a detector
YEAR = 2026
DESIGN_FLOW = {"A": 0.085, "B": 0.30}  # largest air flow of each terminal in m3/s, as EnergyPlus sizes the unchanged model
MONTHS = {"winter": (1, 2, 12), "summer": (6, 7, 8), "shoulder": (3, 4, 5, 9, 10, 11)}
WEATHER = {"winter": ((-15.0, -3.0), (4.0, 9.0), (7.5, 16.75)), "summer": ((17.0, 23.0), (9.0, 13.0), (5.0, 19.5)), "shoulder": ((5.0, 13.0), (8.0, 13.0), (6.25, 18.25))}  # low, rise to the high, sunrise and sunset
FULL = {"lead_in": 720, "start": 0, "minutes": 1440}
SHORT = {"lead_in": 60, "start": 480, "minutes": 240}
WEATHER_POINTS = ("OA-T", "OA-RH", "SUN-DIRECT", "SUN-DIFFUSE", "WIND")
FEEDBACK_POINTS = ("ZA-DAMPER", "ZB-DAMPER")

NUISANCES = ("other occupancy", "schedule shifted", "weather station dropout", "feedback lag", "controller deadband")
# kind: how many of the graded split's variants are of this kind
QUOTA = {**{n: 4 for n in NUISANCES}, "zone sensor bias": 12, "zone sensor drift": 10, "stuck sensor": 8, "sensor of the controller": 8, "supply sensor bias": 8,
         "airflow restriction": 9, "coil capacity loss": 9, "two faults": 6, "ambiguous": 4, "unobservable": 4}
PLANT = ("sensor of the controller", "airflow restriction", "coil capacity loss", "reheat capacity loss")
CAUSE = {"zone sensor bias": "zone air sensor", "zone sensor drift": "zone air sensor", "stuck sensor": "stuck sensor", "supply sensor bias": "supply air sensor",
         "sensor of the controller": "zone air sensor", "airflow restriction": "air flow restriction", "coil capacity loss": "less cooling from the coil", "reheat capacity loss": "less heat from the reheat coil"}
# what else gives the same recording
ALIKE = {"sensor of the controller": ["another load in the zone"]}


# --- the design -----------------------------------------------------------------------------------
def day_of(rng: random.Random, season: str, taken: set[str]) -> str:
    """A working day of the season that no other day of this set uses."""
    days = [dt.date(YEAR, 1, 1) + dt.timedelta(days=i) for i in range(365)]
    free = [d for d in days if d.month in MONTHS[season] and d.weekday() < 5 and d > dt.date(YEAR, 1, 8) and d.strftime("%m-%d") not in taken]
    day = rng.choice(free).strftime("%m-%d")
    taken.add(day)
    return day


def base_day(rng: random.Random, ident: str, season: str, condition: str, taken: set[str]) -> dict[str, Any]:
    """One day with its weather, its own noise and its own small differences of the made building."""
    weather = "shoulder" if condition == "low load" else season
    (a, b), (c, d), sun = WEATHER[weather]
    low = rng.uniform(a, b)
    quiet = rng.randint(9 * 60, 15 * 60)
    return {"id": ident, "day": day_of(rng, weather, taken), "season": weather, "condition": condition, "low": round(low, 2), "high": round(low + rng.uniform(c, d), 2), "sun": list(sun),
            "weather_seed": rng.randrange(2**48), "noise_seed": rng.randrange(2**48), "noise_scale": round(rng.uniform(0.85, 1.2), 3), "wind_direction": float(rng.randrange(0, 360, 10)),
            "leakage": round(1.4 * rng.uniform(0.85, 1.15), 4), "gains": {z: round(1.25 * rng.uniform(0.9, 1.1) * (0.4 if condition == "low load" else 1.0), 4) for z in "AB"},
            "insulation": round(rng.uniform(0.92, 1.1), 4), "coil": round(rng.uniform(0.97, 1.0), 4), "used_from": 5 if condition == "early start" else 7,
            "quiet": [quiet, quiet + rng.randint(12, 30)]}


def compatible(kind: str, base: dict[str, Any]) -> bool:
    if kind == "coil capacity loss":
        return base["season"] != "winter"
    if kind == "unobservable":  # only where the failed coil is certainly or almost certainly off
        return base["season"] in ("winter", "summer")
    return True


def assign(rng: random.Random, bases: list[dict[str, Any]], quota: dict[str, int]) -> dict[str, list[str]]:
    """A balanced random design: every base day gets as many variants as every other, and no kind twice."""
    slots = sum(quota.values())
    order = sorted(quota, key=lambda k: (sum(compatible(k, b) for b in bases), -quota[k]))
    for _ in range(1000):
        room = {b["id"]: slots // len(bases) + (i < slots % len(bases)) for i, b in enumerate(rng.sample(bases, len(bases)))}
        out: dict[str, list[str]] = {b["id"]: [] for b in bases}
        for kind in order:
            fit = [b["id"] for b in bases if compatible(kind, b) and room[b["id"]]]
            if len(fit) < quota[kind]:
                break
            for ident in sorted(fit, key=lambda i: (-room[i], rng.random()))[:quota[kind]]:
                out[ident].append(kind)
                room[ident] -= 1
        else:
            return out
    raise ValueError("no balanced design fits these base days")


class Levels:
    """Sizes in turn, so that every size of a kind is used about equally often."""

    def __init__(self, rng: random.Random):
        self.rng, self.left = rng, {}

    def take(self, name: str, values: tuple) -> Any:
        if not self.left.get(name):
            self.left[name] = self.rng.sample(values, len(values))
        return self.left[name].pop()


def fault(rng: random.Random, levels: Levels, kind: str, times: dict[str, int]) -> dict[str, Any]:
    zone = rng.choice("AB")
    onset = times["start"] + int(rng.uniform(0.25, 0.65) * times["minutes"])  # minutes after midnight, standard time
    out: dict[str, Any] = {"kind": kind, "where": "plant" if kind in PLANT else "telemetry", "onset": onset, "zone": zone, "cause": CAUSE[kind]}
    sign = rng.choice((-1.0, 1.0))
    if kind == "zone sensor bias":
        out["size"] = sign * levels.take(kind, (0.2, 0.5, 1.0, 2.0))  # K
    elif kind == "zone sensor drift":
        out["size"] = sign * levels.take(kind, (0.03, 0.08, 0.2))  # K an hour
    elif kind == "stuck sensor":
        out["size"] = levels.take(kind, (120, 360, 1440))  # minutes that the value stays
    elif kind == "sensor of the controller":
        out["size"] = sign * levels.take(kind, (0.3, 0.8, 1.5))  # K that the sensor reads too much
    elif kind == "supply sensor bias":
        out["size"], out["zone"] = sign * levels.take(kind, (0.3, 1.0, 2.0)), None  # K
    elif kind == "airflow restriction":
        out["size"], out["onset"] = levels.take(kind, (0.4, 0.6, 0.8)), None  # share of the design flow that still passes, from the first minute
    elif kind == "coil capacity loss":
        out["size"], out["zone"] = levels.take(kind, (0.45, 0.65, 0.85)), None  # share of the capacity that is left
    elif kind == "reheat capacity loss":
        out["size"], out["onset"], out["zone"] = levels.take(kind, (100.0, 300.0)), None, "B"  # W that is left
    return out


def variant(rng: random.Random, levels: Levels, kind: str, base: dict[str, Any], times: dict[str, int]) -> dict[str, Any]:
    """What one recording gets: faults, or a healthy nuisance."""
    out: dict[str, Any] = {"kind": kind, "faults": [], "nuisance": None, "missing": [], "alike": []}
    if kind in NUISANCES:
        n: dict[str, Any] = {"name": kind}
        if kind == "other occupancy":
            n["factor"] = {z: round(levels.take(kind, (0.6, 0.8, 1.2, 1.35)) * rng.uniform(0.97, 1.03), 3) for z in "AB"}
        elif kind == "schedule shifted":
            n["minutes"] = levels.take(kind, (-60, 60))
        elif kind == "weather station dropout":
            start = times["start"] + int(rng.uniform(0.2, 0.6) * times["minutes"])
            n["from"], n["to"] = start, start + int(rng.uniform(0.04, 0.12) * times["minutes"])
        elif kind == "feedback lag":
            n["minutes"] = rng.randint(3, 10)
        else:
            n["kelvin"] = round(levels.take(kind, (0.2, 0.3, 0.4, 0.5)) * rng.uniform(0.9, 1.1), 3)
        out["nuisance"] = n
    elif kind == "two faults":
        pool = ["zone sensor bias", "airflow restriction", "supply sensor bias", "zone sensor drift"] + (["coil capacity loss"] * 2 if compatible("coil capacity loss", base) else [])
        first = rng.choice(pool)
        second = rng.choice([p for p in pool if p != first and {p, first} != {"zone sensor bias", "zone sensor drift"}])
        out["faults"] = [fault(rng, levels, k, times) for k in (first, second)]
    elif kind == "ambiguous":
        # The points that would tell the causes apart are not recorded.
        coil = compatible("coil capacity loss", base) and levels.take(kind, (True, False))
        out["faults"] = [fault(rng, levels, "coil capacity loss" if coil else "airflow restriction", times)]
        z = out["faults"][0]["zone"]
        out["missing"] = ["AHU-SAT", "ZA-DAT", "ZB-DAT"] if coil else [f"Z{z}-FLOW", f"Z{z}-DAMPER", "AHU-FLOW"]
        out["alike"] = ["another load in the zone", "zone air sensor"] if not coil else ["another load in the zone"]
    elif kind == "unobservable":
        out["faults"] = [fault(rng, levels, "coil capacity loss" if base["season"] == "winter" else "reheat capacity loss", times)]
    else:
        out["faults"] = [fault(rng, levels, kind, times)]
        out["alike"] = ALIKE.get(kind, [])
    return out


def design(master: int, split: str, times: dict[str, int], plan: dict[str, list[tuple[str, str, list[str] | None]]] | None = None) -> list[dict[str, Any]]:
    """The groups of recordings: one base day with its healthy twin and variants, or one reference day. plan replaces the standard days (tests)."""
    rng = random.Random(master)
    levels, taken = Levels(rng), set()
    if plan is None and split == "graded":
        plan = {"base": [*((s, "usual", None) for s in ("winter", "summer", "shoulder") for _ in range(4)), ("shoulder", "low load", None), (rng.choice(("winter", "shoulder")), "early start", None)],
                "reference": [*((s, "usual", None) for s in ("winter", "summer", "shoulder") for _ in range(5)), ("shoulder", "low load", None), ("shoulder", "early start", None)]}
    elif plan is None:
        plan = {"base": [("summer", "usual", ["weather station dropout", "zone sensor bias", "coil capacity loss", "ambiguous"]), ("winter", "usual", ["unobservable", "sensor of the controller", "schedule shifted"])],
                "reference": [("summer", "usual", None), ("winter", "usual", None)]}
    bases = [base_day(rng, f"b{i:02d}", s, c, taken) for i, (s, c, _) in enumerate(plan["base"])]
    given = [v for _, _, v in plan["base"]]
    kinds = {b["id"]: v for b, v in zip(bases, given)} if all(v is not None for v in given) else assign(rng, bases, QUOTA)
    groups = []
    for b in bases:
        cases = [{"id": f"{b['id']}-twin", "kind": "healthy twin", "faults": [], "nuisance": None, "missing": [], "alike": []}]
        cases += [{"id": f"{b['id']}-v{i}", **variant(rng, levels, k, b, times)} for i, k in enumerate(kinds[b["id"]])]
        groups.append({"base": b, "split": split, "cases": cases})
    for i, (s, c, _) in enumerate(plan["reference"]):
        b = base_day(rng, f"r{i:02d}", s, c, taken)
        groups.append({"base": b, "split": "reference", "cases": [{"id": f"{b['id']}-twin", "kind": "reference", "faults": [], "nuisance": None, "missing": [], "alike": []}]})
    for g in groups:
        for case in g["cases"]:
            case["name"] = hashlib.sha256(f"{master}:{case['id']}".encode()).hexdigest()[:16]
    rng.shuffle(groups)
    return groups


# --- one recording --------------------------------------------------------------------------------
def building(base: dict[str, Any], faults: list[dict], nuisance: dict | None) -> str:
    """The text of the made building."""
    text = synthetic.MODEL.read_text(encoding="utf-8")
    m = idf.Model(text)
    for n in range(len(list(m.all("Material")))):
        item = list(m.all("Material"))[n]
        if item.get(0) in ("Insulated Panel", "Roof Insulation"):
            m = m.set(item, 3, round(float(item.get(3)) * base["insulation"], 6))
    text = synthetic.other_building(m.text, base["leakage"], 1.0)
    m = idf.Model(text)
    factor = (nuisance or {}).get("factor", {})
    for zone, gain in base["gains"].items():
        item = m.one("ElectricEquipment", f"Zone {zone} Gains")
        m = m.set(item, 4, round(float(item.get(4)) * gain * factor.get(zone, 1.0), 3))
    for f in faults:
        if f["kind"] == "airflow restriction":
            item = m.one("AirTerminal:SingleDuct:VAV:Reheat", f"Zone {f['zone']} VAV Reheat")
            at = next(i for i, v in enumerate(item.fields) if v.casefold() == "autosize")
            m = m.set(item, at, round(DESIGN_FLOW[f["zone"]] * f["size"], 5))
        elif f["kind"] == "reheat capacity loss":
            item = m.one("Coil:Heating:Electric", f"Zone {f['zone']} Reheat Coil")
            m = m.set(item, 3, f["size"])
    return m.text


def commands_for(base: dict[str, Any], nuisance: dict | None):
    shift = dt.timedelta(minutes=(nuisance or {}).get("minutes", 0) if (nuisance or {}).get("name") == "schedule shifted" else 0)

    def commands(t: dt.datetime) -> dict[str, float]:
        here = (t - shift).astimezone(telemetry.clock.zone(synthetic.TZ))
        minute = here.hour * 60 + here.minute
        used = here.weekday() < 5 and base["used_from"] * 60 <= minute < 18 * 60
        return {"zone_a.cooling_setpoint_c": 24.0 if used else 28.0, "zone_a.heating_setpoint_c": 21.0 if used else 16.0, "zone_b.cooling_setpoint_c": 23.5 if used else 28.0, "zone_b.heating_setpoint_c": 21.0 if used else 16.0,
                "ahu.cooling_supply_setpoint_c": 13.0 if minute < 14 * 60 else 14.5, "zone_b_vav_reheat.min_flow_fraction": 0.35 if used else 0.3}

    return commands


def make_weather(base: dict[str, Any], begin: dt.datetime, minutes: int) -> list[dict[str, float]]:
    """One value a minute with wind and passing clouds, and the sun up when it is up at this time of year."""
    rng, out, gust, drift = random.Random(base["weather_seed"]), [], 0.0, 0.0
    cloud, low, high, (rise, fall) = rng.random() * 0.8, base["low"], base["high"], base["sun"]
    strength = {"winter": 0.8, "summer": 1.0, "shoulder": 0.92}[base["season"]]
    for i in range(minutes + 1):
        t = (begin + dt.timedelta(minutes=i)).astimezone(synthetic.STANDARD)
        hour = t.hour + t.minute / 60
        gust = 0.97 * gust + rng.gauss(0, 0.12)
        drift = 0.995 * drift + rng.gauss(0, 0.05)
        cloud = min(1.0, max(0.0, 0.997 * cloud + rng.gauss(0.0012, 0.025)))
        temp = (low + high) / 2 + (high - low) / 2 * math.sin((hour - 9.5) / 24 * 2 * math.pi) + drift
        up = math.sin((hour - rise) / (fall - rise) * math.pi) * strength if rise < hour < fall else 0.0
        out.append({"dry_bulb_c": round(temp, 3), "relative_humidity_pct": round(min(98.0, max(25.0, 62 - 2.4 * (temp - (low + high) / 2))), 2), "direct_w_m2": round(820 * up ** 0.4 * (1 - cloud), 1) if up else 0.0,
                    "diffuse_w_m2": round(110 * up ** 0.6 * (1 + 1.2 * cloud), 1) if up else 0.0, "wind_speed_m_s": round(max(0.2, 3.2 + gust), 2), "wind_direction_deg": base["wind_direction"]})
    return out


def window(base: dict[str, Any], times: dict[str, int]) -> tuple[dt.datetime, dt.datetime, dt.datetime]:
    """First simulated minute, first minute of the day's window, and midnight, in local standard time."""
    month, number = map(int, base["day"].split("-"))
    midnight = dt.datetime(YEAR, month, number, tzinfo=synthetic.STANDARD)
    first = midnight + dt.timedelta(minutes=times["start"])
    begin = first - dt.timedelta(minutes=times["lead_in"])
    return begin + dt.timedelta(minutes=1) if (begin.hour, begin.minute) == (0, 0) else begin, first, midnight


def simulate(adapter: Any, base: dict[str, Any], times: dict[str, int], faults: list[dict], nuisance: dict | None) -> list[dict[str, Any]]:
    begin, first, midnight = window(base, times)
    count = round((first - begin).total_seconds() / 60) + times["minutes"]
    deadband = (nuisance or {}).get("kelvin", 0.0)

    def plant(t: dt.datetime, asked: dict[str, float]) -> dict[str, float]:
        minute, out = (t - midnight).total_seconds() / 60, {}
        left = base["coil"]
        for f in faults:
            if f["kind"] == "coil capacity loss" and minute >= f["onset"]:
                left *= f["size"]
        out["fault.coil_capacity"] = out["fault.coil_capacity_low"] = left
        # The building system asks what it always asks; the controller in the building acts differently.
        for z in ("a", "b"):
            heat, cool = f"zone_{z}.heating_setpoint_c", f"zone_{z}.cooling_setpoint_c"
            off = sum(f["size"] for f in faults if f["kind"] == "sensor of the controller" and f["zone"] == z.upper() and minute >= f["onset"])
            if deadband or off:
                out[heat], out[cool] = asked[heat] - deadband - off, asked[cool] + deadband - off
        return out

    return synthetic.simulate(adapter, building(base, faults, nuisance), adapter.weather(), begin, count, make_weather(base, begin, count), commands_for(base, nuisance), plant)


def readings(base: dict[str, Any], times: dict[str, int], states: list[dict[str, Any]], nuisance: dict | None) -> list[dict[str, Any]]:
    """What the sensors and the network make of it. Each point has its own random numbers, one set a minute, so that
    two recordings of one base day have the same noise wherever they have a reading at all."""
    begin, _, midnight = window(base, times)
    weather = make_weather(base, begin, len(states) - 1)
    commands = commands_for(base, nuisance)
    iso = lambda t: t.astimezone(dt.timezone.utc).isoformat()
    rows: list[tuple[int, int, dict[str, Any]]] = []
    for order, (name, (kind, twin, unit, noise, resolution)) in enumerate(synthetic.POINTS.items()):
        rng, last = random.Random(f"{base['noise_seed']}:{name}"), "none"
        for i in range(-10, len(states)):
            t = begin + dt.timedelta(minutes=i)
            gauss, delay, draw, late = rng.gauss(0, 1), rng.uniform(1, 8), rng.random(), rng.randint(3, 25)
            if kind == "command":
                asked = commands(t).get(twin)
                if i >= 0 and last != asked:
                    last = asked
                    rows.append((i, order, {"point": name, "event": iso(t), "receipt": iso(t), "value": round(synthetic.back(asked, twin, unit), 4), "source": "made BAS"}))
                continue
            true = weather[max(i, 0)][twin[8:]] if twin.startswith("weather.") else states[i].get(twin) if i >= 0 else None
            if true is None:
                continue
            value = synthetic.back(true, twin, unit) + noise * base["noise_scale"] * gauss
            value = round(round(value / resolution) * resolution, 4)
            row = {"point": name, "event": iso(t), "receipt": iso(t + dt.timedelta(seconds=round(delay, 1))), "value": max(value, 0.0) if unit in ("kW", "kg/s", "W/m2", "%", "mph") else value}
            minute = (t - midnight).total_seconds() / 60
            if name == "ZB-T" and base["quiet"][0] <= minute < base["quiet"][1]:
                continue
            if draw < 0.004:
                row["receipt"] = iso(t + dt.timedelta(minutes=late))
            elif draw < 0.006:
                row["quality"] = "bad"
            elif draw < 0.008:
                row["value"] = None
            elif draw < 0.012:
                rows.append((i, order, dict(row)))
            elif draw < 0.014:  # corrected a moment later
                rows.append((i, order, {**row, "value": round(row["value"] + 5, 4), "receipt": iso(t + dt.timedelta(seconds=1))}))
                row["revision"] = 1
            rows.append((i, order, row))
    return [r for _, _, r in sorted(rows, key=lambda x: (x[0], x[1]))]


def recorded(base: dict[str, Any], times: dict[str, int], rows: list[dict], case: dict[str, Any], faults: list[dict]) -> list[dict]:
    """What the faults of the telemetry, the nuisance and the missing sensors change in the readings."""
    midnight = window(base, times)[2]
    nuisance = case["nuisance"] or {}
    out, held = [], {}
    for r in rows:
        r, t = dict(r), dt.datetime.fromisoformat(r["event"])
        minute = (t - midnight).total_seconds() / 60
        if r["point"] in case["missing"]:
            continue
        if nuisance.get("name") == "weather station dropout" and r["point"] in WEATHER_POINTS and nuisance["from"] <= minute < nuisance["to"]:
            continue
        if nuisance.get("name") == "feedback lag" and r["point"] in FEEDBACK_POINTS:
            r["receipt"] = (dt.datetime.fromisoformat(r["receipt"]) + dt.timedelta(minutes=nuisance["minutes"])).isoformat()
            r["event"] = (t + dt.timedelta(minutes=nuisance["minutes"])).isoformat()  # the device reports an old position as the present one
        for n, f in enumerate(faults):
            zone_t, unit_per_k = (f"Z{f['zone']}-T", 1.8 if f["zone"] == "A" else 1.0)
            if f["onset"] is None or r["value"] is None:
                continue
            if minute < f["onset"]:
                if r["point"] == zone_t:
                    held[n] = r["value"]  # of two rows of one minute the right one comes last
                continue
            if r["point"] == zone_t and f["kind"] in ("zone sensor bias", "sensor of the controller", "zone sensor drift"):
                add = f["size"] * ((minute - f["onset"]) / 60 if f["kind"] == "zone sensor drift" else 1.0)
                r["value"] = round(r["value"] + add * unit_per_k, 2)
            elif r["point"] == zone_t and f["kind"] == "stuck sensor" and minute < f["onset"] + f["size"]:
                r["value"] = held.setdefault(n, r["value"])
            elif r["point"] == "AHU-SAT" and f["kind"] == "supply sensor bias":
                r["value"] = round(r["value"] + f["size"], 1)
        out.append(r)
    return out


# --- labels ---------------------------------------------------------------------------------------
def threshold(name: str, scale: float) -> float:
    """The least difference of one reading that the noise of its sensor does not explain."""
    _, _, _, noise, resolution = synthetic.POINTS[name]
    return max(2 * noise * scale, 1.5 * resolution, 0.02 if name.endswith("REHEAT") else 0.0)


def series(rows: list[dict]) -> dict[str, dict[str, float]]:
    """point -> event time -> the value that counts."""
    best: dict[tuple[str, str], tuple[int, float]] = {}
    for r in rows:
        key, rev = (r["point"], r["event"]), r.get("revision", 0)
        if r["value"] is not None and r.get("quality", "good") == "good" and rev >= best.get(key, (0, 0.0))[0]:
            best[key] = rev, r["value"]
    out: dict[str, dict[str, float]] = {}
    for (name, event), (_, value) in best.items():
        out.setdefault(name, {})[event] = value
    return out


def first_beyond(pairs: list[tuple[Any, float, float]], least: float) -> Any:
    """The first time of (time, one, other) from which 5 of 10 readings differ by more than least."""
    far = [abs(a - b) > least for _, a, b in pairs]
    for i, hit in enumerate(far):
        if hit and sum(far[i:i + 10]) >= 5:
            return pairs[i][0]
    return None


def compare(base: dict[str, Any], times: dict[str, int], case: tuple[list[dict], list[dict]], twin: tuple[list[dict], list[dict]], missing: list[str]) -> dict[str, Any]:
    """Which points differ from the healthy twin: in the true values, and from which minute in what was recorded."""
    begin = window(base, times)[0]
    states, rows = case
    true_states, true_rows = twin
    mine, other = series(rows), series(true_rows)
    moved, seen = [], {}
    for name, (kind, at, unit, _, _) in synthetic.POINTS.items():
        if kind == "command" or at.startswith("weather."):
            truth = False
        else:
            pairs = [(i, synthetic.back(a[at], at, unit), synthetic.back(b[at], at, unit)) for i, (a, b) in enumerate(zip(states, true_states)) if a.get(at) is not None and b.get(at) is not None]
            truth = first_beyond(pairs, threshold(name, base["noise_scale"])) is not None
        a, b = mine.get(name, {}), other.get(name, {})
        shared = [(e, a[e], b[e]) for e in sorted(a.keys() & b.keys()) if dt.datetime.fromisoformat(e) >= begin]
        when = None if name in missing else first_beyond(shared, threshold(name, base["noise_scale"]))
        if truth or when:
            moved.append(name)
            seen[name] = when
    return {"affected": moved, "first_observable": seen, "observable": any(seen.values()),
            "reason": "at least one recorded point differs from the healthy twin by more than the noise of its sensor" if any(seen.values())
            else "the true values differ, but no recorded point does so by more than the noise of its sensor" if moved
            else "no value of any point differs from the healthy twin by more than the noise: the fault has nothing to act on"}


def label(group: dict[str, Any], times: dict[str, int], case: dict[str, Any], per_fault: list[dict], whole: dict[str, Any] | None) -> dict[str, Any]:
    base = group["base"]
    midnight = window(base, times)[2]
    at = lambda minute: (midnight + dt.timedelta(minutes=minute)).astimezone(dt.timezone.utc).isoformat()
    faults = [{"kind": f["kind"], "where": f["where"], "size": f["size"], "zone": f["zone"], "cause": f["cause"], "onset": at(f["onset"]) if f["onset"] is not None else window(base, times)[0].astimezone(dt.timezone.utc).isoformat(), **found}
              for f, found in zip(case["faults"], per_fault)]
    observable = bool(whole and whole["observable"])
    causes = [f["cause"] for f in faults]
    if faults:
        causes = list(dict.fromkeys([*causes, *case["alike"], *([] if observable else ["no fault"])]))
    return {"split": group["split"], "day": base["day"], "base": base["id"], "season": base["season"], "condition": base["condition"], "kind": case["kind"], "healthy": not faults, "nuisance": case["nuisance"],
            "faults": faults, "missing_points": case["missing"], "affected": whole["affected"] if whole else [], "observable": observable if faults else None,
            "true_causes": [f["cause"] for f in faults], "causes_not_told_apart": causes, "twin": next(c["name"] for c in group["cases"] if c["kind"] in ("healthy twin", "reference"))}


def make_group(job: tuple[str, dict[str, Any], dict[str, int]]) -> str:
    """All recordings of one base day, in one process."""
    out, group, times = Path(job[0]), job[1], job[2]
    from twin_server.eplus_adapter import EnergyPlusAdapter
    adapter, base = EnergyPlusAdapter(), group["base"]
    head = {**synthetic.header(), "source": "EnergyPlus with a changed copy of examples/two_zone/two_zone.idf"}
    cache: dict[str, list[dict]] = {}

    def run(faults: list[dict], case: dict[str, Any]) -> tuple[list[dict], list[dict]]:
        nuisance = case["nuisance"]
        plant = [f for f in faults if f["kind"] in PLANT]
        key = json.dumps([plant, nuisance], sort_keys=True)
        if key not in cache:
            cache[key] = simulate(adapter, base, times, plant, nuisance)
        return cache[key], recorded(base, times, readings(base, times, cache[key], nuisance), case, faults)

    nothing = {"nuisance": None, "missing": []}
    twin = run([], nothing)
    labels = {}
    for case in group["cases"]:
        states_rows = run(case["faults"], case)
        per_fault, whole = [], None
        if case["faults"]:
            whole = compare(base, times, states_rows, twin, case["missing"])
            per_fault = [whole] if len(case["faults"]) == 1 else [compare(base, times, run([f], case), twin, case["missing"]) for f in case["faults"]]
        labels[case["name"]] = label(group, times, case, per_fault, whole)
        write(out / "recordings" / f"{case['name']}.jsonl", "".join(json.dumps(x) + "\n" for x in ({**head, "title": case["name"]}, *states_rows[1])))
    write(out / "sealed" / "parts" / f"{base['id']}.json", json.dumps(labels, sort_keys=True))
    return base["id"]


# --- the set --------------------------------------------------------------------------------------
def write(path: Path, text: str) -> None:
    """All or nothing, so that an interrupted run leaves no half file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(path.suffix + ".part")
    part.write_text(text, encoding="utf-8", newline="\n")
    os.replace(part, path)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def revision() -> str | None:
    try:
        return subprocess.run(["git", "-C", str(HERE.parent), "rev-parse", "HEAD"], capture_output=True, text=True, check=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def generate(out: Path, split: str = "graded", seed: int | None = None, workers: int = 4, times: dict[str, int] | None = None, plan: dict | None = None, say=print) -> dict[str, Any]:
    """The whole set in out. Days that are already there are kept, so a stopped run goes on where it was."""
    out = Path(out)
    times = times or (FULL if split == "graded" else SHORT)
    manifest_path = out / "sealed" / "manifest.json"
    code, commit = digest(HERE), revision()
    if manifest_path.is_file():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        if old["generator_sha256"] != code or old["split"] != split or old["times"] != times or (seed is not None and seed != old["master_seed"]):
            raise ValueError(f"{out} holds a set of another generator, split or seed; use an empty folder")
        master, commit = old["master_seed"], old["git_revision"]
    else:
        if (out / "recordings").exists():
            raise ValueError(f"{out} holds recordings without a manifest; use an empty folder")
        master = seed if seed is not None else DEVELOPMENT_SEED if split == "development" else secrets.randbits(128)
    groups = design(master, split, times, plan)
    manifest = {"format": FORMAT, "split": split, "master_seed": master, "generator_sha256": code, "git_revision": commit, "times": times,
                "uses_sha256": {f.name: digest(f) for f in (HERE.parents[1] / "forecast" / "synthetic.py", synthetic.MODEL)},
                "parameters": {"design_flow_m3_s": DESIGN_FLOW, "weather": WEATHER, "quota": QUOTA, "points": synthetic.POINTS}, "groups": groups}
    write(manifest_path, json.dumps(manifest, indent=1, sort_keys=True) + "\n")

    done = lambda g: (out / "sealed" / "parts" / f"{g['base']['id']}.json").is_file() and all((out / "recordings" / f"{c['name']}.jsonl").is_file() for c in g["cases"])
    jobs = [(str(out), g, times) for g in groups if not done(g)]
    count = sum(len(g["cases"]) for g in groups)
    made = count - sum(len(j[1]["cases"]) for j in jobs)
    if jobs:
        with concurrent.futures.ProcessPoolExecutor(max(1, workers), mp_context=multiprocessing.get_context("spawn")) as pool:
            sizes = {pool.submit(make_group, j): len(j[1]["cases"]) for j in jobs}
            for future in concurrent.futures.as_completed(sizes):
                future.result()
                before, made = made, made + sizes[future]
                if made // 10 > before // 10 or made == count:
                    say(f"{made} of {count} days", flush=True)

    labels: dict[str, Any] = {}
    for g in groups:
        labels.update(json.loads((out / "sealed" / "parts" / f"{g['base']['id']}.json").read_text(encoding="utf-8")))
    write(out / "sealed" / "labels.json", json.dumps(labels, indent=1, sort_keys=True) + "\n")
    index = {"format": FORMAT, "days": [{"name": n, "day": labels[n]["day"], "split": labels[n]["split"]} for n in sorted(labels)],
             "sealed_sha256": {name: digest(out / "sealed" / name) for name in ("labels.json", "manifest.json")}}
    write(out / "index.json", json.dumps(index, indent=1) + "\n")
    for path in (out / "recordings").iterdir():  # the order in which they were made says nothing
        os.utime(path, (946684800, 946684800))
    return index


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", type=Path, help="folder of the set; finished days in it are kept")
    p.add_argument("--split", choices=("graded", "development"), default="graded")
    p.add_argument("--seed", type=int, help="makes the set reproducible; without it the graded split is drawn from secrets")
    p.add_argument("--workers", type=int, default=4)
    a = p.parse_args()
    index = generate(a.out, a.split, a.seed, a.workers)
    print(f"{len(index['days'])} recordings; sealed files: " + ", ".join(f"{k} {v}" for k, v in index["sealed_sha256"].items()))


if __name__ == "__main__":
    main()
