"""Why the outlet of a reheat coil was wrong by up to 78 K for one minute: the minutes around the start of a day, side by side.

  python energyplus-twin/examples/forecast/reheat_start.py --write energyplus-twin/examples/forecast/REHEAT.md

Two buildings get the same weather and commands: the model, and the made building with more leakage and load. Then the same again with the
limit of the outlet temperature that the terminal of the example lacks. Everything here is synthetic.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path
from typing import Any, Mapping

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent), str(HERE.parents[2])]

import synthetic  # noqa: E402
from twin_server import airside, idf  # noqa: E402

DAY, SEED, LOW, HIGH = "04-15", 7, 8, 22
LEAD_IN, MINUTES = 720, 420
LIMIT_C = 35.0  # recommended by the Input Output Reference where the real limit is not known
TERMINAL = "AirTerminal:SingleDuct:VAV:Reheat"
T, OUT, IN, FLOW, POWER, DAMPER = "zone_a.temp_c", "zone_a_vav_reheat.outlet_temp_c", "zone_a_vav_reheat.inlet_temp_c", "zone_a_vav_reheat.outlet_flow_kg_s", "zone_a_reheat_coil.power_w", "zone_a_vav_reheat.damper_fraction"
SETPOINT = "zone_a.heating_setpoint_sensed_c"


def limited(text: str) -> str:
    """The same building whose terminals stop at LIMIT_C and open the damper when that is not enough."""
    m = idf.Model(text)
    for n in range(len(list(m.all(TERMINAL)))):
        item = list(m.all(TERMINAL))[n]
        m = m.set(item, 15, "Reverse")  # damper heating action
        m = m.set(list(m.all(TERMINAL))[n], 18, f"{LIMIT_C:g}")  # maximum reheat air temperature
    return m.text


def pair(adapter: Any, text: str) -> tuple[list[dict], list[dict], dt.datetime]:
    begin, first = synthetic.window(DAY, LEAD_IN)
    count = round((first - begin).total_seconds() / 60) + MINUTES
    weather = synthetic.make_weather(SEED, begin, count, LOW, HIGH)
    return (*(synthetic.simulate(adapter, t, adapter.weather(), begin, count, weather, synthetic.schedule) for t in (text, synthetic.other_building(text))), begin)


def balance(row: Mapping[str, Any]) -> float:
    """Heat of the air minus power of the coil in W, on the dry-air basis of EnergyPlus. The humidity ratio does not change in this coil."""
    w = 0.008
    return row[FLOW] * (airside.enthalpy(row[OUT], w) - airside.enthalpy(row[IN], w)) - row[POWER]


def study(adapter: Any) -> dict[str, Any]:
    base, out = synthetic.MODEL.read_text(encoding="utf-8"), {}
    for name, text in (("as it is", base), ("with a limit", limited(base))):
        ours, theirs, begin = pair(adapter, text)
        span = range(LEAD_IN, len(ours))
        off = [abs(ours[i][OUT] - theirs[i][OUT]) for i in span]
        still = [abs(theirs[i - 1][OUT] - theirs[i][OUT]) for i in span]
        worst = max(span, key=lambda i: abs(ours[i][OUT] - theirs[i][OUT]))
        out[name] = {"ours": ours, "theirs": theirs, "begin": begin, "worst": worst, "largest": max(off), "over_10": sum(v > 10 for v in off), "last_largest": max(still), "last_over_10": sum(v > 10 for v in still),
                     "hottest": max(r[OUT] for s in (ours, theirs) for r in s[LEAD_IN:]), "balance": max(abs(balance(r)) for s in (ours, theirs) for r in s[LEAD_IN:]), "coldest": min(theirs[i][T] - theirs[i][SETPOINT] for i in range(LEAD_IN + 420, len(theirs)))}
    return out


def report(s: Mapping[str, Any], build: str) -> str:
    out = ["# The start of a reheat coil", "", f"Written by `reheat_start.py` with EnergyPlus {build}. Synthetic, {DAY}, {LOW} to {HIGH} °C, first {MINUTES // 60} hours of the day.", "",
           "| Zone A, supply air after the reheat coil | " + " | ".join(s) + " |", "| --- |" + " ---: |" * len(s)]
    for label, key, form in (("Hottest, °C", "hottest", ".1f"), ("Largest difference between model and made building in one minute, K", "largest", ".1f"), ("Minutes with more than 10 K", "over_10", "d"),
                             ("Largest change from one minute to the next (error of \"nothing changes\"), K", "last_largest", ".1f"), ("Minutes in which that is more than 10 K", "last_over_10", "d"),
                             ("Air side minus coil power, largest, W", "balance", ".2f"), ("Zone below its setpoint after 07:00, at most, K", "coldest", ".2f")):
        out.append(f"| {label} | " + " | ".join(format(abs(v[key]) if key == "coldest" else v[key], form) for v in s.values()) + " |")
    for name, v in s.items():
        out += ["", f"## Minutes around the largest difference, {name}", "", "Model / made building. Values are the state at the end of the minute, UTC.", "", "| Minute | Zone, °C | Setpoint, °C | Before the coil, °C | After it, °C | Flow, kg/s | Coil, W | Damper |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for i in range(max(LEAD_IN, v["worst"] - 5), min(len(v["ours"]), v["worst"] + 4)):
            a, b = v["ours"][i], v["theirs"][i]
            both = lambda n, f: f"{a[n]:{f}} / {b[n]:{f}}"
            t = (v["begin"] + dt.timedelta(minutes=i)).astimezone(dt.timezone.utc).strftime("%H:%M")
            out.append(f"| {t}{' **' if i == v['worst'] else ''} | {both(T, '.2f')} | {both(SETPOINT, '.1f')} | {both(IN, '.1f')} | {both(OUT, '.1f')} | {both(FLOW, '.3f')} | {both(POWER, '.0f')} | {both(DAMPER, '.2f')} |")
    return "\n".join(out) + """

## What it means

- The heat given to the air equals the power of the coil within 11 W in every minute, with an assumed humidity ratio of 0.008. No node is wrong, the flow is far above zero, and moist or dry air makes no difference of this size.
- The terminal of the example has no **Maximum Reheat Air Temperature**. EnergyPlus then puts the whole power of the coil into the smallest air flow. The air reaches 147 °C. A real electric coil has a safety switch that opens long before.
- Both buildings heat up after the setpoint rises and switch the coil off once the zone is warm. They do this one or two minutes apart, because leakage and load differ. In between one coil is on and the other is off, and the whole rise in temperature counts as an error. "Nothing changes" fails in the same way.
- So the error is one of timing, made large by a missing limit. With the limit it can not be larger than the limit minus the supply air temperature, here 22 K. In these seven hours both terminals were at the limit in the same minutes, so the difference was zero.
- The limit also changes the sizes that EnergyPlus chooses: the terminal gets three times the air flow, and the zone warms up more slowly. It is another building, not a corrected number.
- **Do not use the outlet of a reheat coil in the minutes after a start for a decision, and do not call such a difference a fault.** Zone temperatures are not affected in this way.
- The example keeps its terminals, so that earlier results can be repeated. For a real building, enter the limit of the installed coil.
"""


def main() -> None:
    from twin_server.eplus_adapter import EnergyPlusAdapter
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--write", type=Path)
    a = p.parse_args()
    adapter = EnergyPlusAdapter()
    text = report(study(adapter), adapter.build()["version"])
    if a.write:
        a.write.write_text(text, encoding="utf-8", newline="\n")
    print(text)


if __name__ == "__main__":
    main()
