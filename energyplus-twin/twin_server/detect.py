"""Does a building still behave like its model? Finding a deviation and naming its cause are two separate steps here.

Finding: the difference between a sensor and EnergyPlus alone, averaged over 15 minutes, is compared with what healthy reference days
showed. The corrected forecast is not used, because its correction follows a faulty sensor.
Healthy is learned for each mode of operation, which is the set of commands in force, and the first half hour after a change is a mode of
its own. A mode that the reference days did not have, or not at such an outdoor temperature, is not judged, because the model may err differently there.
A minute is judged only with a reading, a simulated value, a mode and weather that the reference days had, and a forecast that was not
withheld. Any other minute, and any jump in the time, ends the stretch: the mean, the count of minutes outside, the onset and an open
event never reach across it.
Events are online: what is said at a minute uses nothing later. retrospective_diagnosis reads the whole day.
Naming: a cause is named only if an independent measurement supports it. Otherwise the answer lists what remains possible and what to measure.
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any, Iterable, Mapping, Sequence

from . import forecast

WINDOW, ENOUGH, HOLD = 15, 10, 15  # minutes in one mean, readings it needs, minutes it must stay outside
MARGIN = 1.3  # limit = this times the largest deviation of the healthy days
STILL = 60  # minutes without any change before a sensor may be called stuck
LAG_WINDOW, MOST_LAG, LEAST_LAG = 360, 45, 5
SETTLE = 30  # minutes after a change of commands
WEATHER_ROOM = 1.0  # degrees outside the range of the reference days that are still judged

Day = dict[str, Any]


def day(records: Iterable[Mapping[str, Any]], known: Any, bindings: Iterable[Mapping[str, Any]]) -> Day:
    """The minutes of one forecast: time, mode of operation, outdoor temperature, and for each point the simulated and the measured value."""
    modes, before, since = [], None, SETTLE
    kept = []
    for r in records:
        now = ", ".join(f"{n}={c['used']:g}" for n, c in sorted(r["commands"].items()) if c["used"] is not None)
        since = 1 if before is not None and now != before else since + 1
        before = now
        if r["status"] != "lead-in":
            kept.append(r)
            modes.append(("change to " if since <= SETTLE else "") + (now or "own controls"))
    bound = {b["point"]: b for b in bindings if b["status"] == "ok" and b["kind"] in ("observation", "feedback") and not str(b["twin"]).startswith("weather.")}
    points = {}
    for n, b in bound.items():
        if any(n in r["predictions"] for r in kept):
            rows = [known.newest(n, t, t - forecast.STEP) for t in (dt.datetime.fromisoformat(r["target"]) for r in kept)]
            points[n] = {"twin": b["twin"], "simulated": [(r["predictions"].get(n) or {}).get("simulated") for r in kept], "measured": [r["value"] if r else None for r in rows], "arrived": [forecast.iso(r["receipt"]) if r else None for r in rows],
                         "assumed": [bool(r and r.get("receipt_assumed")) for r in rows]}
    return {"targets": [r["target"] for r in kept], "withheld": [r["status"] == "withheld" for r in kept], "modes": modes, "outdoor": [(r["weather"].get("dry_bulb_c") or {}).get("value") for r in kept], "points": points}


def _means(d: Day, name: str) -> list[float | None]:
    """Mean of measured minus simulated over the last 15 minutes of an unbroken stretch, as detect() takes it. None where it has too few."""
    p, starts, withheld = d["points"][name], _starts(d), _withheld(d)
    gaps: list[float] = []
    out: list[float | None] = []
    for i, (m, s) in enumerate(zip(p["measured"], p["simulated"])):
        whole = m is not None and s is not None and not withheld[i]
        gaps = [*([] if starts[i] == i or not whole else gaps[1 - WINDOW:]), *([m - s] if whole else [])]
        out.append(math.fsum(gaps) / len(gaps) if len(gaps) >= ENOUGH else None)
    return out


def _withheld(d: Day) -> Sequence[bool]:
    return d.get("withheld") or [False] * len(d["targets"])


def _starts(d: Day) -> list[int]:
    """For every minute, the first minute of its run without a jump in the time."""
    out: list[int] = []
    times = [dt.datetime.fromisoformat(t) for t in d["targets"]]
    for i, t in enumerate(times):
        out.append(out[-1] if i and t - times[i - 1] == forecast.STEP else i)
    return out


def _still(d: Day, name: str) -> list[int]:
    """Readings since the value last changed. A few missing ones neither end nor lengthen it; WINDOW minutes without one and a jump in the time end it."""
    out, last, run, silent, starts = [], None, 0, 0, _starts(d)
    for i, v in enumerate(d["points"][name]["measured"]):
        if starts[i] == i:
            last, run, silent = None, 0, 0
        silent = silent + 1 if v is None else 0
        if silent >= WINDOW:
            last, run = None, 0
        if v is not None:
            run, last = (run + 1, last) if v == last else (0, v)
        out.append(run)
    return out


def learn(days: Sequence[Day]) -> dict[str, Any]:
    """What is normal, from days that somebody checked and found healthy."""
    if len(days) < 2:
        raise ValueError("at least two healthy days are needed, or the limits only describe one day")
    out = {}
    for name in days[0]["points"]:
        rows: dict[str, list[tuple[float, float | None]]] = {}
        still = 0
        for d in days:
            if name not in d["points"]:
                continue
            for part, m, out_c in zip(d["modes"], _means(d, name), d["outdoor"]):
                if m is not None:
                    rows.setdefault(part, []).append((m, out_c))
            still = max(still, *_still(d, name))
        parts = {}
        for part, values in rows.items():
            if len(values) >= WINDOW:
                middle = math.fsum(v for v, _ in values) / len(values)
                outdoor = [c for _, c in values if c is not None]
                parts[part] = {"usual": middle, "limit": MARGIN * max(abs(v - middle) for v, _ in values), "outdoor": [min(outdoor), max(outdoor)] if outdoor else None}
        out[name] = {"parts": parts, "longest_still": still}
    return {"points": out, "days": len(days)}


def lag(p: Mapping[str, Sequence[float | None]], end: int, first: int = 0) -> tuple[int, float, float, float] | None:
    """How many minutes the sensor runs behind the model, how much of the difference that explains, and how far the model moved,
    and what difference stays after the shift. Nothing before the minute `first` is used."""
    begin = max(first, end - LAG_WINDOW)
    sim = p["simulated"]
    seen = [(i, v) for i, v in enumerate(p["measured"][begin:end], begin) if v is not None]
    inside = [s for s in sim[begin:end] if s is not None]
    if len(seen) < LAG_WINDOW / 2 or not inside:
        return None

    def spread(gaps: Sequence[float]) -> tuple[float, float]:
        middle = math.fsum(gaps) / len(gaps)
        return math.sqrt(math.fsum((g - middle) ** 2 for g in gaps) / len(gaps)), middle

    def left(shift: int) -> tuple[float, float]:
        """The part of the difference that is left with this shift, from the readings that can be compared with and without it.
        Otherwise a shift that only leaves out the worst readings would look like an explanation."""
        both = [(v - sim[i], v - sim[i - shift]) for i, v in seen if first <= i - shift < end and sim[i - shift] is not None and sim[i] is not None]
        if len(both) < len(seen) * 0.7:
            return math.inf, 0.0
        now, (after, middle) = spread([g for g, _ in both])[0], spread([g for _, g in both])
        return after / now if now > 0 else 1.0, middle
    best = min(range(-MOST_LAG, MOST_LAG + 1), key=lambda s: (left(s)[0], abs(s)))
    part, stays = left(best)
    return best, 1 - part if math.isfinite(part) else 0.0, max(inside) - min(inside), stays


def detect(d: Day, normal: Mapping[str, Any]) -> dict[str, Any]:
    """Events, each as known at the last minute given. id, point, kind, sign, limit, from, alarm and alarm_at never change with later data;
    end, largest and closed follow an event until it closes. alarm is the minute that shows the deviation, alarm_at the time at which every
    reading it was drawn from had arrived, so a late or corrected reading makes the alarm later, never earlier. judged and limits sum up
    the data given."""
    events, judged = [], {}
    starts, withheld = _starts(d), _withheld(d)

    def fits(limits: Mapping[str, Any], c: float | None) -> bool:
        return limits["outdoor"] is None or (c is not None and limits["outdoor"][0] - WEATHER_ROOM <= c <= limits["outdoor"][1] + WEATHER_ROOM)

    def close(event: dict[str, Any] | None, i: int, why: str) -> None:
        if event and event["closed"] is None:
            event["closed"], event["closed_at"] = why, i

    def began(event: dict[str, Any]) -> dict[str, Any]:
        event["id"] = f"{event['point']}/{event['kind']}/{d['targets'][event['alarm']]}"
        events.append(event)
        return event

    def known(name: str, i: int) -> dict[str, Any] | None:
        """The limits of this minute, or None where the reference days say nothing about it."""
        limits = normal["points"].get(name, {"parts": {}})["parts"].get(d["modes"][i])
        return limits if limits is not None and fits(limits, d["outdoor"][i]) and not withheld[i] else None
    for name, p in d["points"].items():
        ref = normal["points"].get(name)
        if not ref:
            continue
        gaps: list[float] = []  # measured minus simulated, the last minutes of this stretch only
        outside, open_, count, since, first = 0, None, 0, 0, 0
        for i, (measured, simulated) in enumerate(zip(p["measured"], p["simulated"])):
            limits = known(name, i)
            usable_ = measured is not None and simulated is not None and limits is not None
            if not usable_ or starts[i] == i:
                close(open_, i, f"gap in the time before {d['targets'][i]}" if usable_ else f"not judged from {d['targets'][i]}")
                gaps, outside, open_, first = [], 0, None, i
                if not usable_:
                    first = i + 1
                    continue
            gaps = [*gaps[1 - WINDOW:], measured - simulated]
            if len(gaps) < ENOUGH:
                continue
            count += 1
            off = math.fsum(gaps) / len(gaps) - limits["usual"]
            if abs(off) > limits["limit"]:
                side = 1 if off > 0 else -1
                outside, since = (outside + side, since) if outside * side > 0 else (side, i)
                if open_ and open_["sign"] != side:
                    close(open_, i, "deviation of the other sign")
                    open_ = None
                if abs(outside) >= HOLD and open_ is None:
                    open_ = began({"kind": "deviation", "point": name, "alarm": i, "sign": side, "largest": off, "limit": limits["limit"], "end": i, "from": max(first, since - WINDOW + 1), "since": since, "closed": None, "closed_at": None})
                elif open_:
                    open_["end"] = i
                    if abs(off) > abs(open_["largest"]):
                        open_["largest"] = off
            else:
                outside = 0
                if open_ and i - open_["end"] > HOLD:
                    close(open_, i, f"back inside the limit for more than {HOLD} minutes")
                    open_ = None
        judged[name] = round(count / max(1, len(p["measured"])), 4)
        need = max(STILL, 3 * ref["longest_still"])
        run, last, stuck, moved, silent = 0, None, None, 0, 0
        for i, v in enumerate(p["measured"]):
            if starts[i] == i:
                if stuck:
                    close(stuck, i, f"gap in the time before {d['targets'][i]}")
                    break
                run, last, moved, silent = 0, None, i, 0
            silent = silent + 1 if v is None else 0
            if silent >= WINDOW:
                if stuck:
                    close(stuck, i, f"no reading for {WINDOW} minutes")
                    break
                run, last = 0, None
            if known(name, i) is None and not stuck:
                run, last = 0, None  # healthy days say nothing about this minute
                continue
            if stuck:
                if v is not None and v != last:
                    close(stuck, i, "the value moved again")
                    break
                stuck["end"] = i
                continue
            if v is not None:
                if v != last:
                    moved = i
                run, last = (run + 1, last) if v == last else (0, v)
            if run >= need:  # one event for a point is enough
                stuck = began({"kind": "still", "point": name, "alarm": i, "sign": 0, "largest": 0.0, "limit": need, "end": i, "from": moved, "since": moved, "closed": None, "closed_at": None})
    for group in _devices(d).values():
        # Both values of a minute that is not judged are left out, so lag() asks for half a window of judged minutes.
        judged_only = {n: {key: [v if known(n, j) else None for j, v in enumerate(d["points"][n][key])] for key in ("measured", "simulated")} for n in group}
        for i in range(120, len(d["targets"]) + 1, 30):
            first = starts[i - 1]
            found = {n: lag(judged_only[n], i, first) for n in group}
            clear = {}
            for n, v in found.items():
                own = normal["points"].get(n, {"parts": {}})["parts"].values()
                most, usual = max((q["limit"] for q in own), default=math.inf), max((abs(q["usual"]) + q["limit"] for q in own), default=0.0)
                # A slow clock leaves nothing behind once it is corrected. A real lack of air or cooling does.
                if v and LEAST_LAG <= abs(v[0]) < MOST_LAG and v[1] > 0.5 and v[2] > 3 * most and abs(v[3]) <= usual:
                    clear[n] = v
            shifts = [v[0] for v in clear.values()]
            if len(shifts) >= 2 and max(shifts) - min(shifts) <= 3:
                began({"kind": "lag", "point": ", ".join(sorted(clear)), "alarm": i - 1, "sign": 1 if shifts[0] > 0 else -1, "largest": sorted(shifts)[len(shifts) // 2], "limit": LEAST_LAG, "end": i - 1, "from": max(first, i - LAG_WINDOW), "since": max(first, i - LAG_WINDOW), "closed": None, "closed_at": None})
                break
    for e in events:
        came = [dt.datetime.fromisoformat(a) for n in e["point"].split(", ") for a in d["points"][n].get("arrived", ())[e["from"]:e["alarm"] + 1] if a]
        e["alarm_at"] = max([dt.datetime.fromisoformat(d["targets"][e["alarm"]]), *came]).isoformat()
        if any(a for n in e["point"].split(", ") for a in d["points"][n].get("assumed", ())[e["from"]:e["alarm"] + 1]):
            e["receipt_assumed"] = True  # then alarm_at is no recorded time
        for key in ("largest", "limit"):
            e[key] = round(e[key], 4)
    return {"events": sorted(events, key=lambda e: e["alarm"]), "judged": judged, "limits": {n: max((q["limit"] for m, q in v["parts"].items() if m in d["modes"]), default=math.inf) for n, v in normal["points"].items()}}


def _part_of(twin: str) -> str:
    return twin.rsplit(".", 1)[0]


def _zone_of(owner: str, zones: Iterable[str]) -> str | None:
    return next((z for z in sorted(zones, key=len, reverse=True) if owner == z or owner.startswith(z + "_")), None)


def _devices(d: Day) -> dict[str, list[str]]:
    """Points that one controller reads and stamps: those of a zone and its terminal."""
    zones = {_part_of(p["twin"]) for p in d["points"].values() if p["twin"].endswith(".temp_c")}
    out: dict[str, list[str]] = {}
    for n, p in d["points"].items():
        if z := _zone_of(_part_of(p["twin"]), zones):
            out.setdefault(z, []).append(n)
    return out


def retrospective_diagnosis(d: Day, found: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Causes that the measurements support, or what they can not tell apart. Reads the whole day, so it is a review and no alarm:
    decided_at is when the last reading of the day had arrived."""
    events = found["events"]
    if not events:
        return []
    by = {}
    for e in events:
        if e["kind"] == "deviation" and (e["point"] not in by or abs(e["largest"]) > abs(by[e["point"]]["largest"])):
            by[e["point"]] = e
    names = {p["twin"]: n for n, p in d["points"].items()}
    seen = lambda twin: twin in names and found["judged"].get(names[twin], 0) > 0.5
    sign = lambda twin: by[names[twin]]["sign"] if twin in names and names[twin] in by else 0
    out: list[dict[str, Any]] = []
    explained: set[str] = set()
    decided = max(dt.datetime.fromisoformat(t) for t in [d["targets"][-1], *(a for p in d["points"].values() for a in p.get("arrived", ()) if a)]).isoformat()

    def say(cause: str | None, points: Iterable[str], why: str, possible: Sequence[str] = (), measure: str = "", agree: Iterable[str | None] = ()) -> None:
        points = sorted(points)
        linked = [e for e in events if set(e["point"].split(", ")) & set(points)]
        way = {n: "deviates upwards" if e["sign"] > 0 else "deviates downwards" for n, e in by.items()}
        other = {"still": "does not change", "lag": "runs late or early"}
        evidence = {n: way.get(n) or next((other[e["kind"]] for e in linked if n in e["point"].split(", ") and e["kind"] in other), "no event") for n in points}
        evidence.update({n: "as expected" for n in agree if n and n not in by})
        out.append({"cause": cause, "points": points, "event_ids": [e["id"] for e in linked], "evidence": evidence, "decided_at": decided, "why": why, "possible": list(possible) or [cause], "measure": measure})
        explained.update(points)
    for e in events:
        if e["kind"] == "still":
            say("stuck sensor", [e["point"]], f"{e['point']} did not change for {e['limit']} minutes. On healthy days it always moved sooner.")
        elif e["kind"] == "lag":
            group = next(g for g in _devices(d).values() if e["point"].split(", ")[0] in g)
            if set(by) - set(group):
                continue  # sensors with another clock deviate as well, so the clock is not the reason
            say("clock of the controller", group, f"{e['point']} all run {abs(e['largest'])} minutes {'behind' if e['largest'] > 0 else 'ahead of'} the model, and with that shift most of the difference is gone.")
    supplies = [t for t in names if t.endswith(".supply_temp_c")]
    outlets = [t for t in names if t.endswith(".outlet_temp_c")]
    for t in supplies:
        if not sign(t) or names[t] in explained:
            continue
        # A terminal can only be a witness if its own usual error is smaller than what it should confirm.
        both = [o for o in outlets if seen(o) and found["limits"].get(names[o], math.inf) < abs(by[names[t]]["largest"]) / 2]
        same = [o for o in both if sign(o) == sign(t)]
        warm = [names[x] for x in names if x.endswith(".temp_c") and sign(x) == sign(t)]
        if both and len(same) == len(both):
            if sign(t) > 0:
                say("less cooling from the coil", [names[t], *(names[o] for o in same), *warm], "The supply air is warmer than it should be, and the sensors at every terminal say the same.")
            else:
                say(None, [names[t], *(names[o] for o in same)], "The supply air is colder than it should be at every sensor.", ["controls of the coil", "setpoint not as recorded"], "The valve or stage of the coil.")
        elif both and not same:
            say("supply air sensor", [names[t]], "Only this sensor deviates. The air at every terminal has the temperature it should have.", agree=[names[o] for o in both])
        else:
            say(None, [names[t], *warm], "The supply air sensor deviates, and no second sensor sees the same air.", ["supply air sensor", "less cooling from the coil"], "The air temperature at a terminal, or a hand-held thermometer in the duct.")
    zones = {_part_of(t) for t in names if t.endswith(".temp_c")}
    fans = [t for t in names if t.endswith(".supply_flow_kg_s")]
    for z in sorted(zones):
        temp = f"{z}.temp_c"
        flow = next((t for t in names if t.endswith(".outlet_flow_kg_s") and _zone_of(_part_of(t), zones) == z), None)
        damper = next((t for t in names if t.endswith(".damper_fraction") and _zone_of(_part_of(t), zones) == z), None)
        if flow and sign(flow) and names[flow] not in explained:
            fan = [names[f] for f in fans if sign(f) == sign(flow)]
            if sign(flow) < 0 and (not damper or sign(damper) >= 0) and (fan or sign(temp) > 0):
                say("air flow restriction", [names[flow], *fan, *([names[damper]] if damper and sign(damper) else []), *([names[temp]] if sign(temp) else [])], "Less air arrives although the damper is as open as it should be, and " + ("the flow of the fan is lower as well." if fan else "the zone gets warmer."))
            else:
                say(None, [names[flow]], "The air flow deviates, and nothing else supports one cause.", ["air flow sensor", "another load in the zone", "damper", *([] if sign(temp) else ["zone air sensor"])], "A flow hood at the terminal, and a second thermometer beside the sensor.")
        if sign(temp) and names[temp] not in explained:
            own = [e for e in events if e["kind"] == "deviation" and e["point"] == names[temp] and e["sign"] == sign(temp)]
            i = sorted({k for e in own for k in range(e["alarm"], e["end"] + 1)})
            opening = [d["points"][names[damper]]["simulated"][k] for k in i] if damper else []
            opening = [v for v in opening if v is not None]
            floor = min((v for v in d["points"][names[damper]]["simulated"] if v), default=0.0) if damper else 0.0
            controls = sum(1 for v in opening if floor * 1.2 < v < 0.95)
            if opening and controls >= 30 and flow and seen(flow) and not sign(flow) and not sign(damper):
                say("zone air sensor", [names[temp]], f"For {controls} minutes the damper was free to answer to a real change of temperature, and the air flow stayed as it should be.", agree=[names[flow], names.get(damper)])
            else:
                say(None, [names[temp]], "The zone temperature deviates while the terminal could not answer, so a real change would look the same.", ["zone air sensor", "another load in the zone"], "A second thermometer beside the sensor.")
    rest = sorted(set(by) - explained)
    if rest:
        say(None, rest, "These deviate and no rule explains them.", ["unknown"], "")
    return out


def usable(d: Day, found: Mapping[str, Any], before: int = 180) -> list[bool]:
    """Minutes that may be used to fit the model: none from three hours before a deviation was noticed until the day ends."""
    first = min((e["alarm"] for e in found["events"]), default=None)
    return [first is None or i < first - before for i in range(len(d["targets"]))]
