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
DEVELOPMENT = [(1, "07-21")]  # seed and day on which the rules of detect.py were developed
HELD_OUT = [(11, "07-14"), (12, "07-15"), (13, "07-16")]  # used once the rules were finished


def changed(text: str, kind: str, rng: random.Random) -> str:
    """The text of the made building."""
    text = synthetic.other_building(text)
    m = idf.Model(text)
    if kind == "airflow restriction":  # a stuck fire damper or a crushed duct: the terminal can not pass its design flow
        item = m.one("AirTerminal:SingleDuct:VAV:Reheat", "Zone B VAV Reheat")
        at = next(i for i, f in enumerate(item.fields) if f.casefold() == "autosize")
        text = m.set(item, at, repr(round(rng.uniform(0.12, 0.17), 3))).text
    return text


def make(adapter: Any, kind: str, seed: int, day: str = "07-15", low: float | None = None, high: float | None = None) -> tuple[dict, list[dict], dict[str, Any]]:
    """Header, readings, and the label with the first minute at which the fault was visible in the true values."""
    spec, rng = KINDS[kind], random.Random(1000 * seed + len(kind))
    low, high = low if low is not None else spec.get("low", rng.uniform(18, 22)), high if high is not None else spec.get("high", rng.uniform(28, 33))
    begin, first = synthetic.window(day, LEAD_IN)
    onset = first + dt.timedelta(minutes=spec.get("onset", 0))
    text = synthetic.MODEL.read_text(encoding="utf-8")
    left = rng.uniform(0.45, 0.6)
    broken = kind in ("coil degradation", "coil or sensor")
    plant = (lambda t, _asked: {"fault.coil_capacity": left, "fault.coil_capacity_low": left} if t >= onset else {}) if broken else (lambda *_: {})
    commands = synthetic.schedule
    if kind == "people stay late":  # and the system knows: the setpoints of the day stay until 21:00
        commands = lambda t: synthetic.schedule(t if not 18 <= (h := t.astimezone(synthetic.telemetry.clock.zone(synthetic.TZ)).hour) < 21 else t - dt.timedelta(hours=h - 16))
    head, rows, states = synthetic.make(adapter, seed, day, LEAD_IN, MINUTES, True, changed(text, kind, rng), commands, plant, low, high)
    size = None
    if spec["where"] == "telemetry":
        rows, size = corrupt(rows, kind, onset, rng)
    if kind == "coil or sensor":  # the two sensors that could tell are out of order
        rows = [r for r in rows if r["point"] not in ("ZA-DAT", "ZB-DAT")]
    visible = onset
    if spec["where"] == "plant":
        _, _, sound = synthetic.make(adapter, seed, day, LEAD_IN, MINUTES, True, synthetic.other_building(text), commands, low=low, high=high)
        least = {"zone_b_vav_reheat.outlet_flow_kg_s": 0.01, "zone_b_vav_reheat.damper_fraction": 0.03, "zone_b.temp_c": 0.2, "ahu.supply_temp_c": 0.3}
        hit = next((i for i in range(LEAD_IN, len(states)) if any(abs(states[i][n] - sound[i][n]) > v for n, v in least.items())), None)
        visible = begin + dt.timedelta(minutes=hit) if hit is not None else None
    label = {"kind": kind, "seed": seed, "where": spec["where"], "cause": spec.get("cause"), "possible": spec.get("possible"), "size": size if size is not None else round(left, 3) if broken else None,
             "onset": onset.isoformat() if spec["where"] else None, "visible": visible.isoformat() if spec["where"] and visible else None, "outdoor": [round(low, 1), round(high, 1)]}
    return head, rows, label


def corrupt(rows: list[dict], kind: str, onset: dt.datetime, rng: random.Random) -> tuple[list[dict], float]:
    """Change what is recorded. The building itself notices nothing."""
    out, stuck = [], None
    size = {"sensor bias": rng.uniform(1.0, 1.6), "sensor drift": rng.uniform(0.15, 0.25), "stuck sensor": 0.0, "clock offset": float(rng.randint(15, 30)), "supply sensor bias": rng.uniform(1.0, 2.0)}[kind]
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
