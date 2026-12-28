"""Made days with and without faults, for a fair test of detection. Every recording has a meaningless name; what was done to it is
written to another file that detection never opens.

A fault of the plant changes the building that EnergyPlus simulates. A fault of the telemetry changes only what is recorded.
"""
from __future__ import annotations

import datetime as dt
import random
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[1] / "forecast"), str(HERE.parents[2])]

import synthetic  # noqa: E402
from twin_server import idf  # noqa: E402

LEAD_IN, MINUTES = 720, 1440
REFERENCE = [("07-06", 101, 20, 31), ("07-07", 102, 19, 29), ("07-08", 103, 22, 33), ("07-09", 104, 21, 32), ("07-10", 105, 18, 27)]  # day, seed, low, high
# name: kind of day, plant or telemetry, onset in minutes after midnight (standard time), low and high outdoor temperature
KINDS: dict[str, dict[str, Any]] = {
    "healthy": {"where": None}, "hot weather": {"where": None, "low": 25, "high": 37}, "cool weather": {"where": None, "low": 14, "high": 23}, "people stay late": {"where": None},
    "sensor bias": {"where": "telemetry", "onset": 480, "low": 16, "high": 25, "cause": "zone air sensor"}, "sensor drift": {"where": "telemetry", "onset": 420, "low": 16, "high": 25, "cause": "zone air sensor"},
    "stuck sensor": {"where": "telemetry", "onset": 600, "cause": "stuck sensor"}, "clock offset": {"where": "telemetry", "onset": 0, "cause": "clock of the controller"}, "supply sensor bias": {"where": "telemetry", "onset": 600, "cause": "supply air sensor"},
    "airflow restriction": {"where": "plant", "onset": 0, "cause": "air flow restriction"}, "coil degradation": {"where": "plant", "onset": 660, "cause": "less cooling from the coil"},
    "coil or sensor": {"where": "plant", "onset": 660, "cause": None, "possible": "less cooling from the coil"},
}
# Written after the rules were first finished and the days above were judged, because those faults turned out to be easy. "like" is the kind it varies.
HARD: dict[str, dict[str, Any]] = {
    "healthy": KINDS["healthy"],
    **{f"sensor bias {v} K": {**KINDS["sensor bias"], "like": "sensor bias", "size": (v, v)} for v in (0.1, 0.2, 0.4)}, "sensor drift 0.03 K an hour": {**KINDS["sensor drift"], "like": "sensor drift", "size": (0.03, 0.03)},
    **{f"supply sensor bias {v} K": {**KINDS["supply sensor bias"], "like": "supply sensor bias", "size": (v, v)} for v in (0.1, 0.3)}, "clock offset 6 min": {**KINDS["clock offset"], "like": "clock offset", "size": (6, 6)},
    **{f"coil factor {v}": {**KINDS["coil degradation"], "like": "coil degradation", "size": (v, v)} for v in (0.7, 0.85)}, **{f"airflow {v} m³/s": {**KINDS["airflow restriction"], "like": "airflow restriction", "size": (v, v)} for v in (0.2, 0.26)},
    **{f"more load in zone B, {round(100 * v - 100)} %": {"where": "plant", "onset": 0, "like": "more load", "size": (v, v), "cause": None, "possible": "another load in the zone"} for v in (1.2, 1.6)},
    # The controller reads the faulty sensor, so it cools the zone too much and the reading itself looks right.
    "sensor of the controller 1.5 K": {"where": "plant", "onset": 480, "like": "sensor of the controller", "size": (1.5, 1.5), "low": 16, "high": 25, "cause": None, "possible": "zone air sensor"},
}
HARD_DAYS = [(21, "07-22")]
# Points that a fault can move, for every kind of fault. An alarm of any other point is a false one, also on the day of the fault.
ZONE_B = ("ZB-T", "ZB-FLOW", "ZB-DAMPER", "ZB-DAT", "ZB-REHEAT")
AFFECTS = {"sensor bias": ("ZB-T",), "sensor drift": ("ZB-T",), "stuck sensor": ("ZB-T",), "clock offset": ZONE_B, "supply sensor bias": ("AHU-SAT",), "airflow restriction": (*ZONE_B, "AHU-FLOW", "AHU-SAT"), "more load": (*ZONE_B, "AHU-FLOW", "AHU-SAT"), "sensor of the controller": (*ZONE_B, "AHU-FLOW", "AHU-SAT")}
BEHIND_COIL = (*ZONE_B, "ZA-T", "ZA-FLOW", "ZA-DAMPER", "ZA-DAT", "ZA-REHEAT", "AHU-FLOW", "AHU-SAT")
AFFECTS.update({"coil degradation": BEHIND_COIL, "coil or sensor": BEHIND_COIL})
DEVELOPMENT = [(1, "07-21")]  # seed and day on which the rules of detect.py were developed
HELD_OUT = [(11, "07-14"), (12, "07-15"), (13, "07-16")]  # first used once the rules were finished; the rules were corrected afterwards


def changed(text: str, kind: str, size: float) -> str:
    """The text of the made building."""
    text = synthetic.other_building(text)
    m = idf.Model(text)
    if kind == "airflow restriction":  # a stuck fire damper or a crushed duct: the terminal can not pass its design flow
        item = m.one("AirTerminal:SingleDuct:VAV:Reheat", "Zone B VAV Reheat")
        at = next(i for i, f in enumerate(item.fields) if f.casefold() == "autosize")
        text = m.set(item, at, repr(round(size, 3))).text
    if kind == "more load":  # a kind of trouble that no rule of detect.py was written for
        item = m.one("ElectricEquipment", "Zone B Gains")
        text = m.set(item, 4, repr(round(float(item.get(4)) * size, 1))).text
    return text


def make(adapter: Any, kind: str, seed: int, day: str = "07-15", low: float | None = None, high: float | None = None) -> tuple[dict, list[dict], dict[str, Any]]:
    """Header, readings, and the label with the first minute at which the fault was visible in the true values."""
    spec, rng = {**KINDS, **HARD}[kind], random.Random(1000 * seed + len(kind))
    name, kind = kind, spec.get("like", kind)
    low, high = low if low is not None else spec.get("low", rng.uniform(18, 22)), high if high is not None else spec.get("high", rng.uniform(28, 33))
    begin, first = synthetic.window(day, LEAD_IN)
    onset = first + dt.timedelta(minutes=spec.get("onset", 0))
    text = synthetic.MODEL.read_text(encoding="utf-8")
    left = rng.uniform(*spec.get("size", (0.45, 0.6)))
    amount = rng.uniform(*spec.get("size", (0.12, 0.17))) if kind in ("airflow restriction", "more load", "sensor of the controller") else 0.0
    broken = kind in ("coil degradation", "coil or sensor")
    plant = (lambda t, _asked: {"fault.coil_capacity": left, "fault.coil_capacity_low": left} if t >= onset else {}) if broken else (lambda *_: {})
    if kind == "sensor of the controller":  # a controller that reads x too much keeps the zone x below what was asked for
        plant = lambda t, asked: {n: asked[n] - amount for n in ("zone_b.cooling_setpoint_c", "zone_b.heating_setpoint_c")} if t >= onset else {}
    commands = synthetic.schedule
    if kind == "people stay late":  # and the system knows: the setpoints of the day stay until 21:00
        commands = lambda t: synthetic.schedule(t if not 18 <= (h := t.astimezone(synthetic.telemetry.clock.zone(synthetic.TZ)).hour) < 21 else t - dt.timedelta(hours=h - 16))
    head, rows, states = synthetic.make(adapter, seed, day, LEAD_IN, MINUTES, True, changed(text, kind, amount), commands, plant, low, high)
    size = None
    if spec["where"] == "telemetry":
        rows, size = corrupt(rows, kind, onset, rng, spec.get("size"))
    if kind == "sensor of the controller":
        rows = [{**r, "value": round(r["value"] + amount, 2)} if r["point"] == "ZB-T" and r["value"] is not None and dt.datetime.fromisoformat(r["event"]) >= onset else r for r in rows]
    if kind == "coil or sensor":  # the two sensors that could tell are out of order
        rows = [r for r in rows if r["point"] not in ("ZA-DAT", "ZB-DAT")]
    visible = onset
    if spec["where"] == "plant":
        _, _, sound = synthetic.make(adapter, seed, day, LEAD_IN, MINUTES, True, synthetic.other_building(text), commands, low=low, high=high)
        least = {"zone_b_vav_reheat.outlet_flow_kg_s": 0.01, "zone_b_vav_reheat.damper_fraction": 0.03, "zone_b.temp_c": 0.2, "ahu.supply_temp_c": 0.3}
        hit = next((i for i in range(LEAD_IN, len(states)) if any(abs(states[i][n] - sound[i][n]) > v for n, v in least.items())), None)
        visible = begin + dt.timedelta(minutes=hit) if hit is not None else None
    affects = list(AFFECTS.get(kind, ())) if spec["where"] else []
    recorded = {r["point"] for r in rows}
    label = {"kind": name, "affects": affects, "observable": [p for p in affects if p in recorded] if spec["where"] and visible else [],
             "day": day, "seed": seed, "where": spec["where"], "cause": spec.get("cause"), "possible": spec.get("possible"), "size": size if size is not None else round(left, 3) if broken else round(amount, 3) if spec["where"] == "plant" else None,
             "onset": onset.isoformat() if spec["where"] else None, "visible": visible.isoformat() if spec["where"] and visible else None, "outdoor": [round(low, 1), round(high, 1)]}
    return head, rows, label


def corrupt(rows: list[dict], kind: str, onset: dt.datetime, rng: random.Random, given: tuple[float, float] | None = None) -> tuple[list[dict], float]:
    """Change what is recorded. The building itself notices nothing."""
    out, stuck = [], None
    size = {"sensor bias": rng.uniform(1.0, 1.6), "sensor drift": rng.uniform(0.15, 0.25), "stuck sensor": 0.0, "clock offset": float(rng.randint(15, 30)), "supply sensor bias": rng.uniform(1.0, 2.0)}[kind]
    size = given[0] if given else size
    for r in rows:
        r, t = dict(r), dt.datetime.fromisoformat(r["event"])
        if t >= onset and r["value"] is not None:
            if kind == "sensor bias" and r["point"] == "ZB-T":
                r["value"] = round(r["value"] + size, 2)
            elif kind == "sensor drift" and r["point"] == "ZB-T":  # degrees per hour
                r["value"] = round(r["value"] + size * (t - onset).total_seconds() / 3600, 2)
            elif kind == "stuck sensor" and r["point"] == "ZB-T":
                stuck = r["value"] if stuck is None else stuck
                r["value"] = stuck
            elif kind == "supply sensor bias" and r["point"] == "AHU-SAT":
                r["value"] = round(r["value"] + size, 1)
        if kind == "clock offset" and r["point"] in ("ZB-T", "ZB-FLOW", "ZB-DAMPER", "ZB-DAT") and t >= onset - dt.timedelta(minutes=LEAD_IN):
            r["event"] = (t + dt.timedelta(minutes=-size)).isoformat()  # the clock is slow, so readings look older than they are
        out.append(r)
    return out, round(size, 3)
