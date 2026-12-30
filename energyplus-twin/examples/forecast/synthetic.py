"""A made building with made sensors: EnergyPlus simulates a changed copy of the two-zone model, and its results are written as readings.

  python energyplus-twin/examples/forecast/synthetic.py trace.jsonl --seed 7 --day 07-15

The copy has other air leakage, other loads and people who do not keep to the schedule, so the model that forecasts is wrong in known ways,
as a model of a real building is. Weather and commands are made as well. Everything here is synthetic, and the trace says so.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import random
import sys
from pathlib import Path
from typing import Any, Callable, Mapping

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))

from adapter_contract import RunConfig  # noqa: E402
from twin_server import forecast, idf, model, profiles, telemetry  # noqa: E402

TZ, STANDARD = "America/Chicago", dt.timezone(dt.timedelta(hours=-6))
OCCUPIED = {"from": "07:00", "to": "18:00", "days": [0, 1, 2, 3, 4], "tz": TZ}
MODEL = HERE.parents[1] / "two_zone" / "two_zone.idf"
# point: kind, twin, unit in the trace, noise (standard deviation) in that unit, resolution, interval
POINTS = {
    "OA-T": ("observation", "weather.dry_bulb_c", "degF", 0.1, 0.1), "OA-RH": ("observation", "weather.relative_humidity_pct", "%", 0.5, 0.1), "SUN-DIRECT": ("observation", "weather.direct_w_m2", "W/m2", 2.0, 1.0),
    "SUN-DIFFUSE": ("observation", "weather.diffuse_w_m2", "W/m2", 1.0, 1.0), "WIND": ("observation", "weather.wind_speed_m_s", "mph", 0.1, 0.1),
    "ZA-T": ("observation", "zone_a.temp_c", "degF", 0.09, 0.1), "ZB-T": ("observation", "zone_b.temp_c", "degC", 0.05, 0.05),
    "AHU-SAT": ("observation", "ahu.supply_temp_c", "degC", 0.1, 0.1), "AHU-FLOW": ("observation", "ahu.supply_flow_kg_s", "kg/s", 0.005, 0.001),
    "ZA-FLOW": ("observation", "zone_a_vav_reheat.outlet_flow_kg_s", "kg/s", 0.003, 0.001), "ZB-FLOW": ("observation", "zone_b_vav_reheat.outlet_flow_kg_s", "kg/s", 0.003, 0.001),
    "ZA-DAMPER": ("feedback", "zone_a_vav_reheat.damper_fraction", "%", 0.3, 0.1), "ZB-DAMPER": ("feedback", "zone_b_vav_reheat.damper_fraction", "%", 0.3, 0.1),
    "ZA-DAT": ("observation", "zone_a_vav_reheat.outlet_temp_c", "degC", 0.1, 0.1), "ZB-DAT": ("observation", "zone_b_vav_reheat.outlet_temp_c", "degC", 0.1, 0.1),
    "ZA-REHEAT": ("observation", "zone_a_reheat_coil.power_w", "kW", 0.0, 0.001), "ZB-REHEAT": ("observation", "zone_b_reheat_coil.power_w", "kW", 0.0, 0.001),
    "ZA-CSP": ("command", "zone_a.cooling_setpoint_c", "degF", 0, 0), "ZA-HSP": ("command", "zone_a.heating_setpoint_c", "degF", 0, 0),
    "ZB-CSP": ("command", "zone_b.cooling_setpoint_c", "degC", 0, 0), "ZB-HSP": ("command", "zone_b.heating_setpoint_c", "degC", 0, 0),
    "AHU-SAT-SP": ("command", "ahu.cooling_supply_setpoint_c", "degC", 0, 0), "ZB-MINFLOW": ("command", "zone_b_vav_reheat.min_flow_fraction", "%", 0, 0),
}


def header() -> dict[str, Any]:
    return {"format": telemetry.FORMAT, "origin": "synthetic", "title": "Two-zone VAV, made sensors", "tz": TZ, "occupied": OCCUPIED, "source": "EnergyPlus with a changed copy of examples/two_zone/two_zone.idf",
            "points": [{"point": n, "kind": kind, "twin": twin, "unit": unit, **({"accuracy": round(3 * noise, 4)} if noise else {})} for n, (kind, twin, unit, noise, _) in POINTS.items()]}


def other_building(text: str, leakage: float = 1.4, loads: float = 1.25) -> str:
    """The copy that stands for reality. Only numbers that nobody measures exactly are changed."""
    m = idf.Model(text)
    for kind, key, factor in (("ZoneInfiltration:DesignFlowRate", "infiltration", leakage), ("OtherEquipment", "gains", loads), ("ElectricEquipment", "gains", loads)):
        for n in range(len(list(m.all(kind)))):
            item = list(m.all(kind))[n]
            for at, text_value in enumerate(item.fields[3:], 3):
                if (v := idf.number(text_value)) is not None and v > 0:
                    m = m.set(item, at, round(v * factor, 6))
                    break
    return m.text


def make_weather(seed: int, begin: dt.datetime, minutes: int, low: float = 21.0, high: float = 33.0) -> list[dict[str, float]]:
    """One value a minute: a warm day with wind and passing clouds. The next minute is not known from the one before."""
    rng, out, gust, cloud, drift = random.Random(seed), [], 0.0, 0.0, 0.0
    for i in range(minutes + 1):
        t = (begin + dt.timedelta(minutes=i)).astimezone(STANDARD)
        hour = t.hour + t.minute / 60
        gust = 0.97 * gust + rng.gauss(0, 0.12)
        drift = 0.995 * drift + rng.gauss(0, 0.03)
        cloud = min(1.0, max(0.0, 0.98 * cloud + rng.gauss(0.006, 0.05)))
        temp = (low + high) / 2 + (high - low) / 2 * math.sin((hour - 9.5) / 24 * 2 * math.pi) + drift
        up = max(0.0, math.sin((hour - 5) / 14.5 * math.pi)) if 5 < hour < 19.5 else 0.0
        out.append({"dry_bulb_c": round(temp, 3), "relative_humidity_pct": round(min(98.0, max(25.0, 62 - 2.4 * (temp - 27))), 2), "direct_w_m2": round(820 * up ** 0.4 * (1 - cloud), 1) if up else 0.0,
                    "diffuse_w_m2": round(110 * up ** 0.6 * (1 + 1.2 * cloud), 1) if up else 0.0, "wind_speed_m_s": round(max(0.2, 3.2 + gust), 2), "wind_direction_deg": 200.0})
    return out


def schedule(t: dt.datetime) -> dict[str, float]:
    """What the made building system asks for at an instant, in the units of the model."""
    here = t.astimezone(telemetry.clock.zone(TZ))
    minute = here.hour * 60 + here.minute
    used = here.weekday() < 5 and 7 * 60 <= minute < 18 * 60
    return {"zone_a.cooling_setpoint_c": 24.0 if used else 28.0, "zone_a.heating_setpoint_c": 21.0 if used else 16.0, "zone_b.cooling_setpoint_c": 23.5 if used else 28.0, "zone_b.heating_setpoint_c": 21.0 if used else 16.0,
            "ahu.cooling_supply_setpoint_c": 13.0 if minute < 14 * 60 else 14.5, "zone_b_vav_reheat.min_flow_fraction": 0.35 if used else 0.3}


# What can break in the made building at any minute, as actuators of EnergyPlus. The model that forecasts does not have them.
# A terminal has no such actuator: the largest flow of its inlet node can be set, but EnergyPlus 26.1 writes over it.
FAULTS = {"fault.coil_capacity": ["Curve", "Curve Result", "AHU DX COIL CAP-FT"], "fault.coil_capacity_low": ["Curve", "Curve Result", "AHU DX COIL LOW CAP-FT"]}


def simulate(adapter: Any, text: str, epw: bytes, begin: dt.datetime, minutes: int, weather: list[Mapping[str, float]], commands: Callable[[dt.datetime], Mapping[str, float | None]],
             plant: Callable[[dt.datetime, dict[str, Any]], Mapping[str, float | None]] = lambda *_: {}, faults: Mapping[str, list[str]] = FAULTS) -> list[dict[str, Any]]:
    """The state at the end of every minute. plant changes what the equipment does, unknown to the building system."""
    table = forecast.point_table(text, adapter.root)
    table["points"] = table["points"] + [{"name": n, "direction": "input", "unit": "1", "value_type": "number", "writable": True, "low": 0, "high": 10, "required": True, "actuator": a} for n, a in faults.items()]
    local = begin.astimezone(STANDARD)
    files = {"model.idf": text.encode(), "effective.idf": model.live_idf(text, local.date()).encode(), "weather.epw": forecast.made_weather(epw, weather[0]), "points.json": json.dumps(table).encode()}
    state = adapter.start(RunConfig("made-building", "synthetic", adapter.engine, adapter.engine_version, 60, config={"start_at": local.strftime("%m-%dT%H:%M")}, artifacts=files))
    try:
        out = [dict(adapter.read_points(state))]
        for i in range(minutes):
            t = begin + dt.timedelta(minutes=i)
            asked = dict(commands(t))
            out.append(dict(adapter.advance(state, 60, {**{f"weather.{k}": v for k, v in weather[i + 1].items()}, **asked, **plant(t, asked)}).points))
        return out
    finally:
        adapter.stop(state)


def readings(seed: int, begin: dt.datetime, states: list[Mapping[str, Any]], weather: list[Mapping[str, float]], commands: Callable[[dt.datetime], Mapping[str, float | None]], trouble: bool = True) -> list[dict[str, Any]]:
    """What the sensors and the network make of it: noise, steps, delays, and with trouble also gaps, repeats and late rows."""
    rng, rows, last = random.Random(seed + 1), [], {}
    iso = lambda t: t.astimezone(dt.timezone.utc).isoformat()
    for i, state in ((n, states[n] if n >= 0 else {}) for n in range(-10, len(states))):  # the weather station was on before the building was
        t = begin + dt.timedelta(minutes=i)
        asked = commands(t)
        for name, (kind, twin, unit, noise, resolution) in POINTS.items():
            if kind == "command":
                if i >= 0 and twin in asked and last.get(name, "none") != asked[twin]:
                    last[name] = asked[twin]
                    rows.append({"point": name, "event": iso(t), "receipt": iso(t), "value": None if asked[twin] is None else round(back(asked[twin], twin, unit), 4), "source": "made BAS"})
                continue
            true = weather[max(i, 0)][twin[8:]] if twin.startswith("weather.") else state.get(twin)
            if true is None:
                continue
            value = back(true, twin, unit) + (rng.gauss(0, noise) if noise else 0.0)
            value = round(round(value / resolution) * resolution, 4)
            delay = rng.uniform(1, 8)
            draw = rng.random()
            row = {"point": name, "event": iso(t), "receipt": iso(t + dt.timedelta(seconds=round(delay, 1))), "value": max(value, 0.0) if unit in ("kW", "kg/s", "W/m2", "%", "mph") else value}
            if trouble:
                if name == "ZB-T" and 13 * 60 <= (t.astimezone(STANDARD).hour * 60 + t.astimezone(STANDARD).minute) < 13 * 60 + 20:
                    continue  # the sensor of zone B is silent for 20 minutes
                if draw < 0.004:
                    row["receipt"] = iso(t + dt.timedelta(minutes=rng.randint(3, 25)))  # late
                elif draw < 0.006:
                    row["quality"] = "bad"
                elif draw < 0.008:
                    row["value"] = None
                elif draw < 0.012:
                    rows.append(dict(row))  # the same row twice
                elif draw < 0.014:
                    rows.append({**row, "value": row["value"] + 5, "receipt": iso(t + dt.timedelta(seconds=1))})
                    row["revision"] = 1  # corrected a moment later
            rows.append(row)
    if trouble:  # neighbours in the file change places; the times stay what they are
        for i in range(0, len(rows) - 1, 97):
            rows[i], rows[i + 1] = rows[i + 1], rows[i]
    return rows


BACK = {("degC", "degF"): lambda v: v * 9 / 5 + 32, ("W", "kW"): lambda v: v / 1000, ("1", "%"): lambda v: v * 100, ("m/s", "mph"): lambda v: v / 0.44704}
UNIT_OF = {"_c": "degC", "_w": "W", "fraction": "1", "m_s": "m/s"}


def back(value: float, twin: str, unit: str) -> float:
    own = next((u for end, u in UNIT_OF.items() if twin.endswith(end)), unit)
    return BACK[own, unit](value) if (own, unit) in BACK else value


def window(day: str, lead_in: int) -> tuple[dt.datetime, dt.datetime]:
    """First minute of the simulation, and the decision time at which the day begins, in local standard time."""
    month, number = map(int, day.split("-"))
    first = dt.datetime(2026, month, number, 0, 0, tzinfo=STANDARD)
    begin = first - dt.timedelta(minutes=lead_in)
    return begin + dt.timedelta(minutes=1) if (begin.hour, begin.minute) == (0, 0) else begin, first


def make(adapter: Any, seed: int = 7, day: str = "07-15", lead_in: int = 720, minutes: int = 1440, trouble: bool = True, text: str | None = None, commands: Callable = schedule, plant: Callable = lambda *_: {},
         low: float = 21.0, high: float = 33.0) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    begin, first = window(day, lead_in)
    count = round((first - begin).total_seconds() / 60) + minutes
    weather = make_weather(seed, begin, count, low, high)
    states = simulate(adapter, text or other_building(MODEL.read_text(encoding="utf-8")), adapter.weather(), begin, count, weather, commands, plant)
    return header(), readings(seed, begin, states, weather, commands, trouble), states


def write(path: Path, head: Mapping[str, Any], rows: list[Mapping[str, Any]]) -> None:
    path.write_text("\n".join(json.dumps(x) for x in (head, *rows)) + "\n", encoding="utf-8")


if __name__ == "__main__":
    from twin_server.eplus_adapter import EnergyPlusAdapter
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", type=Path)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--day", default="07-15")
    p.add_argument("--lead-in", type=int, default=720)
    p.add_argument("--minutes", type=int, default=1440)
    p.add_argument("--clean", action="store_true", help="no gaps, repeats or late rows")
    a = p.parse_args()
    head, rows, _ = make(EnergyPlusAdapter(), a.seed, a.day, a.lead_in, a.minutes, not a.clean)
    write(a.out, head, rows)
    print(f"{len(rows)} readings of {len(head['points'])} points; first decision time {window(a.day, a.lead_in)[1].isoformat()}")
