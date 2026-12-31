"""Controlled experiments for forecasts: the measured building is EnergyPlus itself, and exactly one thing is wrong between it and the model.

  python energyplus-twin/examples/forecast/lab.py --set factors --out DIR [--workers 6]      one thing wrong at a time, one minute after the other
  python energyplus-twin/examples/forecast/lab.py --set development --out DIR --ahead        several things wrong, looks ahead of 4 hours with unknown weather

With nothing wrong the forecast has to be right, so whatever error is left belongs to the one thing that was changed. Two buildings: the bundled
house, whose heat pump an on-off thermostat outside of the model switches, and the two-zone VAV example, whose controls run inside of the model.
Everything is made: weather, sensors, faults. Nothing here says how good a forecast of a real building is.

Each case is one JSON file with, for every minute, what the sensor said, what the model computed with the inputs that had arrived, and what the
thermostat asked for. accuracy.py reads the looks ahead and compares them with doing without a model; no EnergyPlus is needed for that.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent), str(HERE.parents[2])]

import synthetic  # noqa: E402
from adapter_contract import RunConfig  # noqa: E402
from twin_server import forecast, horizon, idf, model, telemetry  # noqa: E402

UTC, MINUTE = dt.timezone.utc, dt.timedelta(minutes=1)
HOUSE = HERE.parents[2] / "model" / "house.idf"
WEATHER = {"dry_bulb_c": 0.05, "relative_humidity_pct": 0.5, "direct_w_m2": 2.0, "diffuse_w_m2": 1.0, "wind_speed_m_s": 0.05}
UNIT = {"dry_bulb_c": "degC", "relative_humidity_pct": "%", "direct_w_m2": "W/m2", "diffuse_w_m2": "W/m2", "wind_speed_m_s": "m/s"}
CLIMATE = {"winter": ("01-20", -12, 0), "mild": ("04-15", 5, 19), "summer": ("07-15", 21, 33)}


def vary(text: str, air: float = 1.0, leakage: float = 1.0, gains: float = 1.0, slab: float = 1.0, capacity: float = 1.0) -> str:
    """Another building: capacity of the room air and what stands in it, leakage, internal gains, thickness of the heavy layers, heating and cooling power."""
    m = idf.Model(text)

    def scale(kind: str, wanted: Any, factor: float) -> None:
        nonlocal m
        for n in range(len(list(m.all(kind)))):
            item = list(m.all(kind))[n]
            at = wanted(item) if callable(wanted) else wanted
            v = idf.number(item.fields[at]) if at is not None and at < len(item.fields) else None
            if v is not None and v > 0:
                m = m.set(item, at, round(v * factor, 6))
    first = lambda item: next((i for i, x in enumerate(item.fields[3:], 3) if (idf.number(x) or 0) > 0), None)
    if leakage != 1:
        scale("ZoneInfiltration:DesignFlowRate", first, leakage)
    if gains != 1:
        for kind in ("Lights", "ElectricEquipment", "OtherEquipment"):
            scale(kind, first, gains)
    if slab != 1:
        scale("Material", 2, slab)
    if capacity != 1:
        for kind in ("Coil:Heating:DX:SingleSpeed", "Coil:Heating:Electric", "Coil:Cooling:DX:SingleSpeed"):
            scale(kind, 3 if kind == "Coil:Heating:Electric" else 2, capacity)
    return m.text + (f"\nZoneCapacitanceMultiplier:ResearchSpecial, More Air, , {air}, 1, 1, 1;\n" if air != 1 else "")


FIVE = [f"space{n}_1.temp_c" for n in range(1, 6)]


def text_of(building: str, root: Any) -> str:
    """The model. "five zones" is an example of the EnergyPlus installation: five rooms and a plenum, VAV with reheat, boiler, chiller and economizer."""
    if building == "five zones":
        return (Path(root) / "ExampleFiles" / "5ZoneAirCooled.idf").read_text(encoding="latin-1")
    return (HOUSE if building == "house" else synthetic.MODEL).read_text(encoding="utf-8")


def fronts(weather: list[dict[str, float]], begin: dt.datetime, seed: int) -> list[dict[str, float]]:
    """No day like the one before: the mean moves by a few K from day to day, and some days are overcast."""
    rng, days = random.Random(seed + 500), {}
    out, level = [], 0.0
    for i, w in enumerate(weather):
        t = (begin + i * MINUTE).astimezone(synthetic.STANDARD)
        for d in (t.date(), t.date() + dt.timedelta(days=1)):
            if d not in days:
                level = 0.6 * level + rng.gauss(0, 2.5)
                days[d] = (level, rng.choice((1.0, 0.9, 0.6, 0.25)))
        part = (t.hour * 60 + t.minute) / 1440
        (a, clear), (b, _) = days[t.date()], days[t.date() + dt.timedelta(days=1)]
        out.append({**w, "dry_bulb_c": round(w["dry_bulb_c"] + a + (b - a) * part, 3), "direct_w_m2": round(w["direct_w_m2"] * clear ** 2, 1), "diffuse_w_m2": round(w["diffuse_w_m2"] * (1.6 - 0.6 * clear), 1)})
    return out


def points_of(building: str) -> list[dict[str, Any]]:
    rows = [{"point": f"w_{k}", "kind": "observation", "twin": f"weather.{k}", "unit": UNIT[k]} for k in WEATHER]
    if building == "house":
        return rows + [{"point": "zone_temp", "kind": "observation", "twin": "zone_temp_c", "unit": "degC"}] + [{"point": k, "kind": "command", "twin": k, "unit": u} for k, u in (("heating_setpoint_c", "degC"), ("cooling_setpoint_c", "degC"), ("unit_enable", "1"))]
    if building == "five zones":
        return rows + [{"point": z, "kind": "observation", "twin": z, "unit": "degC"} for z in FIVE]
    return rows + [{"point": f"zone_{z}", "kind": "observation", "twin": f"zone_{z}.temp_c", "unit": "degC"} for z in "ab"] + [{"point": k, "kind": "command", "twin": k, "unit": "1" if "fraction" in k else "degC"} for k in synthetic.schedule(dt.datetime(2026, 1, 1, tzinfo=UTC))]


class Thermostat:
    """On and off with a dead band and a setback at night, as an edge controller does it. It sees the sensor, with its noise."""

    def __init__(self, band: float = 0.5, day: float = 20.5, night: float = 17.5, cool: float = 25.0):
        self.band, self.day, self.night, self.cool, self.heating, self.cooling = band, day, night, cool, False, False

    def __call__(self, t: dt.datetime, zone: float) -> dict[str, float]:
        hour = t.astimezone(synthetic.STANDARD).hour
        heat, cool = (self.day, self.cool) if 6 <= hour < 21 else (self.night, self.cool + 3)
        self.heating = zone < heat - self.band or (self.heating and zone < heat + self.band)
        self.cooling = zone > cool + self.band or (self.cooling and zone > cool - self.band)
        return {"heating_setpoint_c": 30.0 if self.heating else 10.0, "cooling_setpoint_c": 14.0 if self.cooling else 40.0, "unit_enable": float(self.heating or self.cooling)}


def measured(adapter: Any, spec: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], dt.datetime, list[dict[str, float]]]:
    """Run the building that stands for reality, and what its sensors send."""
    day, low, high = CLIMATE[spec["climate"]]
    begin, first = synthetic.window(day, spec.get("history", 720))
    count = round((first - begin) / MINUTE) + spec["minutes"]
    weather = synthetic.make_weather(spec["seed"], begin, count, low, high)
    if spec.get("fronts"):
        weather = fronts(weather, begin, spec["seed"])
    house, asks = spec["building"] == "house", {} if spec["building"] == "five zones" else None
    text = vary(text_of(spec["building"], adapter.root), **spec.get("other", {}))
    local, thermostat = begin.astimezone(synthetic.STANDARD), Thermostat(**spec.get("thermostat", {}))
    files = {"model.idf": text.encode(), "effective.idf": model.live_idf(text, local.date()).encode(), "weather.epw": forecast.made_weather(adapter.weather(), weather[0]), "points.json": json.dumps(forecast.point_table(text, adapter.root)).encode()}
    state = adapter.start(RunConfig("made-building", "synthetic", adapter.engine, adapter.engine_version, 60, config={"start_at": local.strftime("%m-%dT%H:%M")}, artifacts=files))
    rng, noise, rows, targets = random.Random(spec["seed"] + 1), spec.get("noise", 0.05), [], [p for p in points_of(spec["building"]) if not p["twin"].startswith("weather") and p["kind"] == "observation"]
    iso, asked, sent = (lambda t: t.astimezone(UTC).isoformat()), {}, {}
    shift, late = dt.timedelta(seconds=spec.get("shift_s", 0)), dt.timedelta(minutes=spec.get("command_late_min", 0))
    swap = {"zone_a.temp_c": "zone_b.temp_c", "zone_b.temp_c": "zone_a.temp_c"} if spec.get("swapped") else {}
    for n in range(10, 0, -1):  # the weather station was on before
        t = begin - n * MINUTE
        rows += [{"point": f"w_{k}", "event": iso(t + shift), "receipt": iso(t + dt.timedelta(seconds=3)), "value": round(weather[0][k] + (spec.get("outdoor_bias", 0) if k == "dry_bulb_c" else 0), 3)} for k in WEATHER if k not in spec.get("without", ())]
    try:
        now = dict(adapter.read_points(state))
        for i in range(count + 1):
            t = begin + i * MINUTE
            sees = {p["twin"]: now[p["twin"]] + rng.gauss(0, noise) for p in targets if now.get(p["twin"]) is not None}
            for p in targets:
                if (v := sees.get(swap.get(p["twin"], p["twin"]))) is not None:
                    rows.append({"point": p["point"], "event": iso(t + shift), "receipt": iso(t + dt.timedelta(seconds=3)), "value": round(v + spec.get("sensor_bias", 0), 3)})
            for k, spread in WEATHER.items():
                if k in spec.get("without", ()):
                    continue
                hour = i - i % spec["weather_every"] if spec.get("weather_every") else i
                if hour == i:
                    rows.append({"point": f"w_{k}", "event": iso(t + shift), "receipt": iso(t + dt.timedelta(seconds=3)), "value": round(max(weather[i][k] + (rng.gauss(0, spread) if noise else 0) + (spec.get("outdoor_bias", 0) if k == "dry_bulb_c" else 0), 0 if k != "dry_bulb_c" else -90), 3)})
            asked = thermostat(t, sees.get("zone_temp_c", now.get("zone_temp_c") or 20)) if house else synthetic.schedule(t) if asks is None else asks
            for k, v in asked.items():
                if sent.get(k) != v and k not in spec.get("no_commands", ()):
                    sent[k] = v
                    rows.append({"point": k, "event": iso(t + shift), "receipt": iso(t + late), "value": v})
            if i < count:
                now = dict(adapter.advance(state, 60, {**{f"weather.{k}": v for k, v in weather[i + 1].items()}, **asked}).points)
    finally:
        adapter.stop(state)
    header = {"format": telemetry.FORMAT, "origin": "synthetic", "title": spec["name"], "tz": synthetic.TZ, "points": points_of(spec["building"])}
    return header, rows, first, weather


def one(spec: dict[str, Any]) -> dict[str, Any]:
    from twin_server.eplus_adapter import EnergyPlusAdapter
    adapter = EnergyPlusAdapter()
    header, rows, first, _ = measured(adapter, spec)
    text = text_of(spec["building"], adapter.root)
    if spec.get("model"):  # the model that forecasts, where it is not the bundled one
        text = vary(text, **spec["model"])
    if spec.get("no_commands"):
        header["points"] = [p for p in header["points"] if p["point"] not in spec["no_commands"]]
    lead, kept = spec.get("lead_in", 720), []
    body = {"first_issue_at": first.isoformat(), "lead_in_minutes": lead, "intervals": min(spec["minutes"], forecast.MAX_INTERVALS)}
    f = forecast.Forecaster(adapter, text, adapter.weather(), telemetry.MemorySource(header, rows), body)
    f.run(lambda k, r, c, ms: kept.append(r))
    out = {"spec": spec, "lead_in": f.lead_in, "targets": {}}
    for name in f.plan["targets"]:
        truth = [None] + forecast.measured(kept, f.known, name)
        out["targets"][name] = {"measured": truth, "simulated": [None if v is None else round(v, 5) for v in f.simulated[name]], "issued": [None if r["predictions"][name]["value"] is None else r["predictions"][name]["value"] for r in kept], "last": [r["predictions"][name]["last"] for r in kept], "age_s": [r["predictions"][name]["last_age_s"] for r in kept]}
    out["on"] = [r["commands"].get("unit_enable", {}).get("used") for r in kept]
    return out


HISTORY, AHEAD, EVERY = 2880, 240, 180


def ahead(spec: dict[str, Any]) -> dict[str, Any]:
    """Looks ahead from moments of two days, 3 hours apart, each with only what had arrived by then. The future weather is assumed. The setpoints of
    the coming hours are known, as the controller has them in its schedule; when the heat pump goes on and off is not."""
    from twin_server.eplus_adapter import EnergyPlusAdapter
    adapter = EnergyPlusAdapter()
    spec = {**spec, "history": HISTORY, "fronts": True}
    header, rows, first, weather = measured(adapter, spec)
    text, epw, begin = text_of(spec["building"], adapter.root), adapter.weather(), first - HISTORY * MINUTE
    begin += MINUTE * (begin.astimezone(synthetic.STANDARD).minute == 0 and begin.astimezone(synthetic.STANDARD).hour == 0)
    seen: dict[str, dict[int, float]] = {}
    for r in rows:
        seen.setdefault(r["point"], {})[round((dt.datetime.fromisoformat(r["event"]) - begin) / MINUTE)] = r["value"]
    out = {"spec": spec, "looks": []}
    hours = [first + i * dt.timedelta(minutes=30) for i in range(-4, 2 * (spec["minutes"] // 60 + 10))]
    if spec["building"] == "house":
        t0 = Thermostat(**spec.get("thermostat", {}))
        steps = [(t, t.astimezone(synthetic.STANDARD).hour) for t in hours]
        commands: Any = {"point": "zone_temp", "band": t0.band, "setpoints": [{"at": t.isoformat(), "heat": t0.day if 6 <= h < 21 else t0.night, "cool": t0.cool if 6 <= h < 21 else t0.cool + 3} for t, h in steps]}
    elif spec["building"] == "two zones":
        commands = [{"at": t.isoformat(), "twin": k, "value": v} for t in hours for k, v in synthetic.schedule(t).items()]
    else:
        commands = "held"
    for n in range(37, spec["minutes"] - AHEAD, EVERY):
        issue = first + n * MINUTE
        i, said = round((issue - begin) / MINUTE), {}
        for how, more in {"twin": {}, **({"weather stays": {"weather": "persistence"}, "commands held": {"commands": "held"}} if spec.get("variants") else {})}.items():
            run = horizon.Ahead(adapter, text, epw, telemetry.MemorySource(header, rows), issue, AHEAD, **{"lead_in": spec.get("lead_in", HISTORY), "commands": commands, **more})
            got = horizon.look_ahead(run)
            said[how] = {name: {"value": [a["value"] for a in t["ahead"]], "simulated": [a["simulated"] for a in t["ahead"]], "last": t["last"]} for name, t in got["targets"].items()}
        look = {"at": i, "local_hour": issue.astimezone(synthetic.STANDARD).hour, "said": said, "truth": {}, "mean5": {}, "yesterday": {}, "on": None}
        for name in said["twin"]:
            v = seen[name]
            look["truth"][name] = [v.get(i + h) for h in horizon.HORIZONS]
            recent = [v[m] for m in range(i - 5, i) if m in v]
            look["mean5"][name] = sum(recent) / len(recent)
            look["yesterday"][name] = [v.get(i + h - 1440) for h in horizon.HORIZONS]
        if "unit_enable" in seen:
            look["on"] = seen["unit_enable"][max(m for m in seen["unit_enable"] if m <= i)]
        look["outdoor_moves"] = [round(weather[i + h]["dry_bulb_c"] - weather[i]["dry_bulb_c"], 2) for h in horizon.HORIZONS]
        look["sun"] = [weather[i + h]["direct_w_m2"] for h in horizon.HORIZONS]
        out["looks"].append(look)
    return out


FACTORS: dict[str, dict[str, Any]] = {
    "nothing wrong, no noise": {"noise": 0.0}, "sensor noise": {}, "sensor reads 1 K high": {"sensor_bias": 1.0},
    "start: no lead-in": {"noise": 0.0, "lead_in": 1}, "start: 2 hours": {"noise": 0.0, "lead_in": 120},
    "weather: no sun measured": {"noise": 0.0, "without": ("direct_w_m2", "diffuse_w_m2")}, "weather: outdoor 2 K high": {"noise": 0.0, "outdoor_bias": 2.0}, "weather: once an hour": {"noise": 0.0, "weather_every": 60},
    "commands: 5 minutes late": {"noise": 0.0, "command_late_min": 5}, "timing: stamps 1 minute late": {"noise": 0.0, "shift_s": -60}, "timing: stamps 5 minutes old": {"noise": 0.0, "shift_s": -300},
    "building: leaks 40 % more": {"noise": 0.0, "other": {"leakage": 1.4}}, "building: gains 25 % more": {"noise": 0.0, "other": {"gains": 1.25}}, "building: slab half as thick": {"noise": 0.0, "other": {"slab": 0.5}},
    "building: room holds 6 times the heat": {"noise": 0.0, "other": {"air": 6.0}}, "building: 30 % less heating": {"noise": 0.0, "other": {"capacity": 0.7}},
}


def factors() -> list[dict[str, Any]]:
    out = []
    for building in ("house", "two zones"):
        for climate in ("winter", "summer"):
            for name, spec in FACTORS.items():
                if building == "two zones" and "capacity" in spec.get("other", {}):
                    continue
                out.append({"name": name, "building": building, "climate": climate, "seed": 7, "minutes": 1440, **spec})
            if building == "two zones":
                out.append({"name": "mapping: the two zones swapped", "building": building, "climate": climate, "seed": 7, "minutes": 1440, "noise": 0.0, "swapped": True})
            else:
                out.append({"name": "mapping: unit on and off not connected", "building": building, "climate": climate, "seed": 7, "minutes": 1440, "noise": 0.0, "no_commands": ("unit_enable", "heating_setpoint_c", "cooling_setpoint_c")})
    return out


def mixes(seeds: tuple[int, ...], buildings: tuple[str, ...] = ("house", "two zones")) -> list[dict[str, Any]]:
    """Buildings that differ from the model in several ways at once, drawn at random: for comparing corrections, not for finding causes."""
    out = []
    for seed in seeds:
        rng = random.Random(9000 + seed)
        for building in buildings:
            for climate in CLIMATE:
                other = {"air": round(rng.uniform(1, 8), 2), "leakage": round(rng.uniform(0.6, 1.6), 2), "gains": round(rng.uniform(0.6, 1.5), 2), "slab": round(rng.uniform(0.5, 1.5), 2)}
                if building == "house":
                    other["capacity"] = round(rng.uniform(0.7, 1.3), 2)
                out.append({"name": f"mix {seed}", "building": building, "climate": climate, "seed": seed, "minutes": 2880, "other": other, "noise": round(rng.uniform(0.02, 0.1), 3), "command_late_min": rng.choice((0, 0, 1, 3)), "outdoor_bias": round(rng.uniform(-1, 1), 2)})
    return out


SETS = {"factors": factors, "development": lambda: mixes((1, 2, 3)), "holdout": lambda: mixes((101, 102, 103, 104, 105)), "other structure": lambda: mixes((201, 202), ("five zones",))}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", choices=SETS, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--ahead", action="store_true")
    ap.add_argument("--variants", action="store_true", help="with --ahead: also with weather that stays and commands that are held")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    specs = [{**s, "variants": args.variants} for s in SETS[args.set]()]
    with ProcessPoolExecutor(args.workers) as pool:
        for n, got in enumerate(pool.map(ahead if args.ahead else one, specs)):
            (args.out / f"{n:03d}.json").write_text(json.dumps(got), encoding="utf-8")
            print(n, got["spec"]["building"], got["spec"]["climate"], got["spec"]["name"], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
