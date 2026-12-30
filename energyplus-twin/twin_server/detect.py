"""Does a building still behave like its model? Finding a deviation and naming its cause are two separate steps here.

Finding: the difference between a sensor and EnergyPlus alone, averaged over 15 minutes, is compared with what healthy reference days
showed. The corrected forecast is not used, because its correction follows a faulty sensor. Compared are:
- the difference itself, apart for what the model controls at that minute. Where it holds a setpoint it errs by little, where a room or the
  supply air floats by much, and one limit for both would hide small faults in the first.
- how far the difference moved in half an hour. A model of a building is wrong by about the same amount all day, a sensor fails at a minute.
- the supply air sensor against the air at the terminals, and the air flow for the opening of the damper. Errors in the loads cancel there.
A limit is the range in which every healthy day stayed, and room beyond it for the next day. A case that fewer than FEW healthy days had, or not in
such weather, has no limit and is not judged, so more healthy days in more kinds of weather make more of the year judgeable.
A mode of operation is the set of commands in force. A minute is judged only with a reading, a simulated value, a mode and weather that the
reference days had, and a forecast that was not withheld. Any other minute, and any jump in the time, ends the stretch: the mean, the count of
minutes outside, the onset and an open event never reach across it. The healthy days are read by the same rule.
Events are online: what is said at a minute uses nothing later. retrospective_diagnosis reads the whole day.
Naming: a cause is named only if an independent measurement supports it. Otherwise the answer lists what remains possible and what to measure.
"""
from __future__ import annotations

import datetime as dt
import itertools
import math
import statistics
from typing import Any, Iterable, Mapping, Sequence

from . import forecast

WINDOW, ENOUGH, HOLD = 15, 10, 15  # minutes in one mean, readings it needs, minutes it must stay outside
MARGIN = 1.3  # a limit is this much wider than the spread that was seen
STILL = 60  # minutes without any change before a sensor may be called stuck
LAG_WINDOW, MOST_LAG, LEAST_LAG = 360, 45, 5
SETTLE = 30  # minutes after a change of commands, or of what the model controls
WEATHER_ROOM = 1.0  # degrees outside the range of the reference days that are still judged
AT_SETPOINT = 0.1  # K from the setpoint within which the model is taken to hold it
BACK = 2 * WINDOW  # a jump compares two means that share no reading, with one more window for the reading to settle
FEW = 5  # healthy days that a case needs, at such an outdoor temperature as well, before it has limits of its own
ROOM = 2.0  # standard deviations between days that a limit lies beyond the most extreme healthy day
OPENING, BALANCE = "for the opening", "balance"
TEMPERATURES = (".temp_c", ".supply_temp_c", ".outlet_temp_c")
SHORT, MOST = 5, 0.8  # minutes in a short mean; the part of a change that must come at once, or of the minutes that must agree
CLEAR = 5.0  # standard deviations of the day by which a step must stand out
LEAST_OPENING = 0.05  # below this the noise of the position is as large as the position

Day = dict[str, Any]


def states_of(kept: Sequence[Mapping[str, Any]], twins: Mapping[str, str]) -> dict[str, list[str]]:
    """What the model controls at each minute, for every point: does it hold a setpoint of the zone and of the supply air, or does the
    temperature float? The model errs by little where a setpoint is held and by much where nothing is controlled."""
    point_of = {t: n for n, t in twins.items()}
    zones = sorted({_part_of(t) for t in point_of if t.endswith(".temp_c")})
    supplies = sorted(_part_of(t) for t in point_of if t.endswith(".supply_temp_c"))

    def series(point: str, cooling: str, heating: str | None) -> list[str]:
        out, before, since = [], None, SETTLE
        for r in kept:
            v = (r["predictions"].get(point) or {}).get("simulated")
            cool, heat = ((r["commands"].get(c) or {}).get("used") if c else None for c in (cooling, heating))
            if v is None or cool is None and heat is None:
                now = "?"
            elif cool is not None and v >= cool - AT_SETPOINT:
                now = "cooling" if v <= cool + AT_SETPOINT else "too warm"
            else:
                now = "heating" if heat is not None and v <= heat + AT_SETPOINT else "free"
            since = 1 if before is not None and now != before else since + 1
            before = now
            out.append("turning" if since <= SETTLE else now)
        return out
    zone = {z: series(point_of[f"{z}.temp_c"], f"{z}.cooling_setpoint_c", f"{z}.heating_setpoint_c") for z in zones}
    supply = {a: series(point_of[f"{a}.supply_temp_c"], f"{a}.cooling_supply_setpoint_c", None) for a in supplies}
    out = {}
    for n, t in twins.items():
        z = _zone_of(_part_of(t), zones)
        own = [zone[z]] if z else [] if t.endswith(".supply_temp_c") else list(zone.values())
        air = supply.values() if t.endswith((".supply_temp_c", ".outlet_temp_c")) else ()
        out[n] = ["turning" if "turning" in x else " / ".join(x) for x in zip(*own, *air)] or ["?"] * len(kept)
    return out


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
    return {"targets": [r["target"] for r in kept], "withheld": [r["status"] == "withheld" for r in kept], "modes": modes, "states": states_of(kept, {n: p["twin"] for n, p in points.items()}),
            "outdoor": [(r["weather"].get("dry_bulb_c") or {}).get("value") for r in kept], "points": points}


def _starts(d: Day, judged: Sequence[bool]) -> list[int]:
    """For every minute, the first minute of its stretch: no jump in the time and no minute that is not judged. A minute that is not judged gives the next one."""
    out: list[int] = []
    times = [dt.datetime.fromisoformat(t) for t in d["targets"]]
    for i, t in enumerate(times):
        out.append(i + 1 if not judged[i] else out[-1] if i and judged[i - 1] and t - times[i - 1] == forecast.STEP else i)
    return out


def _means(gap: Sequence[float | None], starts: Sequence[int]) -> list[float | None]:
    """Mean over the last 15 minutes of the stretch, or None where it has too few. A missing value begins a new stretch."""
    out: list[float | None] = []
    seen: list[float] = []
    for i, g in enumerate(gap):
        if g is None or starts[i] >= i:
            seen = []
        if g is not None and starts[i] <= i:
            seen = [*seen[1 - WINDOW:], g]
        out.append(math.fsum(seen) / len(seen) if len(seen) >= ENOUGH else None)
    return out


def _jumps(means: Sequence[float | None], starts: Sequence[int]) -> list[float | None]:
    """How far the mean moved in half an hour, inside one stretch. The size of a model error does not matter here, only a sudden change of it."""
    run, out = 0, []
    for i, m in enumerate(means):
        run = run + 1 if m is not None and starts[i] < i else 1 if m is not None else 0
        out.append(m - means[i - BACK] if run > BACK else None)
    return out


def _opening(d: Day, flow: str) -> str | None:
    """The point with the position of the damper that this air flow goes through."""
    return next((n for n, q in d["points"].items() if q["twin"] == _part_of(d["points"][flow]["twin"]) + ".damper_fraction"), None)


def _tests(d: Day, name: str) -> dict[str, tuple[list[float | None], list[str]]]:
    """What is compared with the healthy days for one point: for each test the differences, minute by minute, and the case they belong to.
    level: measured minus simulated. "against X": this sensor and one that sees the same air, without what the model says of the difference.
    OPENING: the air flow for each percent of damper opening, which no error in the loads can change. BALANCE: the air flow of the fan less that of all terminals."""
    p, points = d["points"][name], d["points"]
    states = d.get("states", {}).get(name) or ["?"] * len(d["targets"])
    minus = lambda a, b: [x - y if x is not None and y is not None else None for x, y in zip(a, b)]
    level = minus(p["measured"], p["simulated"])
    out = {"level": (level, ["after a change" if m.startswith("change to ") else s for m, s in zip(d["modes"], states)])}
    if p["twin"].endswith(".supply_temp_c"):
        for other, q in points.items():
            if q["twin"].endswith(".outlet_temp_c"):
                apart = minus(q["simulated"], p["simulated"])  # with the coil of the terminal on, they do not see the same air
                gap = minus(level, minus(q["measured"], q["simulated"]))
                out[f"against {other}"] = ([g if a is not None and abs(a) < AT_SETPOINT else None for g, a in zip(gap, apart)], d.get("states", {}).get(other) or states)
    if p["twin"].endswith(".outlet_flow_kg_s"):
        if damper := _opening(d, name):
            opening = points[damper]
            log = lambda flow, part: math.log(flow / part) if flow is not None and part is not None and flow > 0 and part > LEAST_OPENING else None
            out[OPENING] = (minus(map(log, p["measured"], opening["measured"]), map(log, p["simulated"], opening["simulated"])), ["after a change" if m.startswith("change to ") or "turning" in s else "any" for m, s in zip(d["modes"], states)])
    if p["twin"].endswith(".supply_flow_kg_s") and sum(q["twin"].endswith(".supply_flow_kg_s") for q in points.values()) == 1:
        rest = level
        for q in points.values():
            if q["twin"].endswith(".outlet_flow_kg_s"):
                rest = minus(rest, minus(q["measured"], q["simulated"]))
        out[BALANCE] = (rest, ["any"] * len(level))
    return out


def _sudden(gap: Sequence[float | None], first: int, i: int, size: float) -> bool:
    """Did most of a change of this size come at once, at a minute from `first` to i? The temperature of a room or of the supply air takes longer."""
    side = 1 if size > 0 else -1
    for k in range(first + SHORT, i - SHORT + 2):
        old, new = gap[k - SHORT:k], gap[k:k + SHORT]
        if None not in old and None not in new and side * (math.fsum(new) - math.fsum(old)) / SHORT >= MOST * abs(size):
            return True
    return False


def _still(values: Sequence[float | None], starts: Sequence[int]) -> list[tuple[int, int]]:
    """Readings since the value last changed, and the minute where that began. A few missing readings neither end nor lengthen it; WINDOW minutes without one and another stretch do."""
    out, last, run, began, stretch, silent = [], None, 0, 0, None, 0
    for i, v in enumerate(values):
        if starts[i] != stretch:
            last, run, began, stretch, silent = None, 0, i, starts[i], 0
        silent = silent + 1 if v is None else 0
        if silent >= WINDOW:
            last, run, began = None, 0, i
        if v is not None and starts[i] <= i:
            run, last, began = (run + 1, last, began) if v == last else (0, v, i)
        out.append((run, began))
    return out


def _learnable(d: Day) -> list[bool]:
    weather = any(c is not None for c in d["outdoor"])
    return [not w and (c is not None or not weather) for w, c in zip(d.get("withheld") or [False] * len(d["targets"]), d["outdoor"])]


def habits(d: Day) -> dict[str, Any]:
    """What one healthy day showed, apart for each point, test and case: smallest and largest value. learn puts days together."""
    starts, out = _starts(d, _learnable(d)), {}
    for name in d["points"]:
        rows: dict[str, list[tuple[float, float | None]]] = {}
        cases: dict[tuple[str, str], list[float]] = {}
        weather: dict[tuple[str, str], list[float]] = {}
        for test, (gap, case) in _tests(d, name).items():
            means = _means(gap, starts)
            for c, m, t in zip(case, means, d["outdoor"]):
                if m is not None:
                    cases.setdefault((test, c), []).append(m)
                    if t is not None:
                        weather.setdefault((test, c), []).append(t)
            if test == "level":
                for mode, m, c in zip(d["modes"], means, d["outdoor"]):
                    if m is not None:
                        rows.setdefault(mode, []).append((m, c))
                for c, j in zip(_jump_cases(d, name), _jumps(means, starts)):
                    if j is not None:
                        cases.setdefault(("jump", c), []).append(j)
        out[name] = {"modes": rows, "cases": {k: (min(v), max(v), (min(weather[k]), max(weather[k])) if weather.get(k) else None) for k, v in cases.items() if len(v) >= WINDOW}, "still": max((r for r, _ in _still(d["points"][name]["measured"], starts)), default=0)}
    return out


def _jump_cases(d: Day, name: str) -> list[str]:
    """A jump is judged by what is controlled, and apart from it as long as its older mean may still be from before a change."""
    states = d.get("states", {}).get(name) or ["?"] * len(d["targets"])
    out, quiet = [], BACK + WINDOW
    for i, (mode, state) in enumerate(zip(d["modes"], states)):
        quiet = 0 if mode.startswith("change to ") or "turning" in state else quiet + 1
        out.append("after a change" if quiet < BACK + WINDOW else state)
    return out


def _held(twin: str, case: str) -> bool:
    """Is this supply air that the coil of the model holds at its setpoint? Then the error does not depend on the weather. In a room it still
    does, because the real room may not reach the setpoint on such a day."""
    *zone, supply = case.split(" / ")
    return supply == "cooling" and twin.endswith((".supply_temp_c", ".outlet_temp_c")) and "heating" not in zone


def _common(ranges: Sequence[tuple[float, float] | None], few: int) -> list[list[float]] | None:
    """The outdoor temperatures that at least `few` of the days had, with the usual room, or None if no weather was recorded."""
    known = [(a - WEATHER_ROOM, b + WEATHER_ROOM) for a, b in filter(None, ranges)]
    if not known:
        return None
    out: list[list[float]] = []
    for low, high in itertools.pairwise(sorted({x for ends in known for x in ends})):
        if sum(a <= low and high <= b for a, b in known) >= few:
            if out and out[-1][1] == low:
                out[-1][1] = high
            else:
                out.append([low, high])
    return out


def _limits(days: Sequence[tuple], few: int) -> dict[str, Any]:
    """The range in which every healthy day stayed, and beyond it on each side the usual distance between days, so that the next day fits as well.
    That distance is taken from the median, so one unusual day widens the range by itself but not the room beyond it."""
    def end(values: list[float]) -> float:
        middle, (second, most) = statistics.median(values), sorted(values)[-2:]
        return most + max(ROOM * 1.4826 * statistics.median(abs(v - middle) for v in values), most - second) + (MARGIN - 1) * inside
    inside = statistics.median(b - a for a, b, _ in days)
    low, high = -end([-a for a, _, _ in days]), end([b for _, b, _ in days])
    return {"usual": (low + high) / 2, "limit": (high - low) / 2, "weather": _common([w for _, _, w in days], few)}


def learn(days: Sequence[Day]) -> dict[str, Any]:
    """What is normal, from days that somebody checked and found healthy."""
    if len(days) < 2:
        raise ValueError("at least two healthy days are needed, or the limits only describe one day")
    return combine([habits(d) for d in days])


def combine(days: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """learn, from the habits of the days. "parts" say for each mode and weather whether a minute is judged at all, "tests" hold the limits."""
    out, few = {}, min(FEW, len(days))
    for name in dict.fromkeys(n for d in days for n in d):
        rows: dict[str, list[tuple[float, float | None]]] = {}
        cases: dict[tuple[str, str], list[tuple]] = {}
        for own in (d[name] for d in days if name in d):
            for mode, values in own["modes"].items():
                rows.setdefault(mode, []).extend(values)
            for key, ends in own["cases"].items():
                cases.setdefault(key, []).append(ends)
        parts = {}
        for part, values in rows.items():
            if len(values) >= WINDOW:
                middle = math.fsum(v for v, _ in values) / len(values)
                outdoor = [c for _, c in values if c is not None]
                parts[part] = {"usual": middle, "limit": MARGIN * max(abs(v - middle) for v, _ in values), "outdoor": [min(outdoor), max(outdoor)] if outdoor else None}
        tests: dict[str, dict[str, Any]] = {}
        for (test, case), ends in sorted(cases.items()):
            if len(ends) >= few:
                tests.setdefault(test, {})[case] = _limits(ends, few)
        out[name] = {"parts": parts, "tests": tests, "longest_still": max(d[name]["still"] for d in days if name in d)}
    return {"points": out, "days": len(days)}


def lag(p: Mapping[str, Sequence[float | None]], end: int, first: int = 0, sums: dict[int, tuple] | None = None) -> tuple[int, float, float, float] | None:
    """How many minutes the sensor runs behind the model, how much of the difference that explains, and how far the model moved,
    and what difference stays after the shift. Nothing before the minute `first` is used. sums keeps running totals between calls for one point."""
    begin = max(first, end - LAG_WINDOW)
    sim, seen = p["simulated"], sum(v is not None for v in p["measured"][begin:end])
    inside = [s for s in sim[begin:end] if s is not None]
    if seen < LAG_WINDOW / 2 or not inside:
        return None
    sums = {} if sums is None else sums

    def left(shift: int) -> tuple[float, float]:
        """The part of the difference that is left with this shift, from the readings that can be compared with and without it.
        Otherwise a shift that only leaves out the worst readings would look like an explanation."""
        if shift not in sums:
            other = [None] * shift + list(sim[:len(sim) - shift]) if shift >= 0 else list(sim[-shift:]) + [None] * -shift
            both = [(1, m - s, m - o) if m is not None and s is not None and o is not None else (0, 0.0, 0.0) for m, s, o in zip(p["measured"], sim, other)]
            sums[shift] = tuple([0, *itertools.accumulate(x)] for x in ((n for n, _, _ in both), (g for _, g, _ in both), (g * g for _, g, _ in both), (g for _, _, g in both), (g * g for _, _, g in both)))
        a, b = max(begin, first + shift), min(end, end + shift)
        if a >= b:
            return math.inf, 0.0
        count, *totals = (x[b] - x[a] for x in sums[shift])
        if count < seen * 0.7 or not count:
            return math.inf, 0.0
        now, after = (math.sqrt(max(0.0, square / count - (total / count) ** 2)) for total, square in (totals[:2], totals[2:]))
        return after / now if now > 0 else 1.0, totals[2] / count
    best = min(range(-MOST_LAG, MOST_LAG + 1), key=lambda s: (left(s)[0], abs(s)))
    part, stays = left(best)
    return best, 1 - part if math.isfinite(part) else 0.0, max(inside) - min(inside), stays


class _Watch:
    """One test of one point: how long it has been outside its limits, and on which side."""

    def __init__(self) -> None:
        self.outside, self.since = 0, 0

    def see(self, i: int, off: float | None, limit: float) -> int:
        """-1 or 1 when it was outside for long enough, else 0."""
        if off is None or abs(off) <= limit:
            self.outside = 0
            return 0
        side = 1 if off > 0 else -1
        self.outside, self.since = (self.outside + side, self.since) if self.outside * side > 0 else (side, i)
        return side if abs(self.outside) >= HOLD else 0


def detect(d: Day, normal: Mapping[str, Any]) -> dict[str, Any]:
    """Events, each as known at the last minute given. id, point, kind, test, sign, limit, from, since, alarm and alarm_at never change with
    later data; end, largest and closed follow an event until it closes. from is the first minute whose reading was used, since the first minute
    outside the limit, alarm the minute that shows the deviation, alarm_at the time at which every reading it was drawn from had arrived, so a
    late or corrected reading makes the alarm later, never earlier. test says what was compared (see _tests). judged and limits sum up the data given."""
    events, judged, signs = [], {}, {}
    size, withheld = len(d["targets"]), d.get("withheld") or [False] * len(d["targets"])
    can, stretch, means_of = {}, {}, {}

    def fits(limits: Mapping[str, Any] | None, c: float | None) -> bool:
        return limits is not None and (limits["outdoor"] is None or (c is not None and limits["outdoor"][0] - WEATHER_ROOM <= c <= limits["outdoor"][1] + WEATHER_ROOM))

    def close(event: dict[str, Any] | None, i: int, why: str) -> None:
        if event and event["closed"] is None:
            event["closed"], event["closed_at"] = why, i

    def began(event: dict[str, Any]) -> dict[str, Any]:
        event["id"] = f"{event['point']}/{event['kind']}/{d['targets'][event['alarm']]}"
        events.append({**event, "closed": None, "closed_at": None})
        return events[-1]
    tests = {}
    for name in d["points"]:
        ref = normal["points"].get(name)
        if ref:
            can[name] = [not w and fits(ref["parts"].get(m), c) for w, m, c in zip(withheld, d["modes"], d["outdoor"])]
            stretch[name] = _starts(d, can[name])
            tests[name] = _tests(d, name)
            means_of[name] = _means(tests[name]["level"][0], stretch[name])

    def moved(name: str, i: int, since: int) -> float | None:
        """How far the level of a point went since before the first minute outside, in the same stretch."""
        old = since - WINDOW
        m = means_of.get(name)
        return m[i] - m[old] if m and old >= stretch[name][i] and m[i] is not None and m[old] is not None else None
    for name, p in d["points"].items():
        ref = normal["points"].get(name)
        if not ref:
            continue
        starts, means, learned = stretch[name], means_of[name], ref.get("tests", {})
        signs[name] = {}
        rows = []  # test, its means, its cases, its limits
        for test, (gap, case) in tests[name].items():
            if test == "level" or test in learned:
                signs[name][test] = ["."] * size
                rows.append((test, means if test == "level" else _means(gap, starts), case, learned.get(test, {}), _Watch()))
        if "jump" in learned and p["twin"].endswith(TEMPERATURES):
            signs[name]["jump"] = ["."] * size
            rows.append(("jump", _jumps(means, starts), _jump_cases(d, name), learned["jump"], _Watch()))
        open_, count, first = None, 0, 0
        gap, unmoved = tests[name]["level"][0], _still(p["measured"], starts)
        for i in range(size):
            usable_ = can[name][i] and gap[i] is not None
            if not usable_ or starts[i] == i:
                close(open_, i, f"gap in the time before {d['targets'][i]}" if usable_ else f"not judged from {d['targets'][i]}")
                open_, first = None, i if usable_ else i + 1
                for row in rows:
                    row[4].outside = 0
                if not usable_:
                    continue
            if means[i] is None:
                continue
            fired, beyond, told = [], False, False
            for test, values, case, limits, watch in rows:
                use = limits.get(case[i])  # none for a case that too few healthy days had
                use = use if use and use["limit"] > 0 else None  # a difference that was always the same says nothing about how much is normal
                if use and use.get("weather") is not None and test == "level" and not _held(p["twin"], case[i]) and not any(a <= d["outdoor"][i] <= b for a, b in use["weather"]):
                    use = None  # too few healthy days had this case in such weather
                off = values[i] - use["usual"] if use and values[i] is not None else None
                if off is not None:
                    signs[name][test][i] = "0" if abs(off) <= use["limit"] else "+" if off > 0 else "-"
                    told = True
                if test == BALANCE:
                    continue  # it says which flow sensor to believe, and raises no alarm
                side = watch.see(i, off, use["limit"] if use else math.inf)
                beyond = beyond or watch.outside != 0 and open_ is not None and watch.outside * open_["sign"] > 0
                if side and test.startswith("against "):
                    # Two sensors disagree. The one that moved when it began is the one that deviates; if that can not be told, nothing is said.
                    mine, theirs = moved(name, i, watch.since), moved(test[8:], i, watch.since)
                    if mine is None or theirs is None or mine * side < abs(off) / 2 or abs(theirs) > abs(off) / 2:
                        side = 0
                elif side and test == "jump":
                    whole = max((v for v in values[watch.since:i + 1] if v is not None), key=abs)
                    side = side if whole * side > 0 and _sudden(gap, max(first, watch.since - BACK - WINDOW + 1), i, whole) else 0
                if side:
                    fired.append((test, side, off, use["limit"], watch.since))
            count += told
            if fired and open_ is None and unmoved[i][0] > max(WINDOW, ref["longest_still"]):
                fired = []  # longer without a change than on any healthy day: that is a sensor that stands still, once it has lasted
            if fired:
                test, side, off, limit, since = fired[0]
                if open_ and open_["sign"] != side:
                    close(open_, i, "deviation of the other sign")
                    open_ = None
                if open_ is None:
                    back = WINDOW - 1 + (BACK if test == "jump" else WINDOW if test.startswith("against ") else 0)
                    open_ = began({"kind": "deviation", "test": test, "point": name, "alarm": i, "sign": side, "largest": off, "limit": limit, "end": i, "from": max(first, since - back), "since": since})
                open_["end"] = i
                if test == open_["test"] and abs(off) > abs(open_["largest"]):
                    open_["largest"] = off
            elif open_:
                if beyond:
                    open_["end"] = i
                elif i - open_["end"] > HOLD:
                    close(open_, i, f"back inside the limit for {HOLD} minutes")
                    open_ = None
        judged[name] = round(count / max(1, size), 4)
        need = max(STILL, 3 * ref["longest_still"])
        stuck = None
        for i, (run, since) in enumerate(unmoved):
            if stuck:
                if starts[i] > stuck["from"]:
                    close(stuck, i, f"gap in the time before {d['targets'][i]}" if can[name][i] else f"not judged from {d['targets'][i]}")
                    break
                if p["measured"][i] is not None and run == 0:
                    close(stuck, i, "the value moved again")
                    break
                if run == 0:
                    close(stuck, i, f"no reading for {WINDOW} minutes")
                    break
                stuck["end"] = i
            elif run >= need:  # one event for a point is enough
                stuck = began({"kind": "still", "test": "still", "point": name, "alarm": i, "sign": 0, "largest": 0.0, "limit": need, "end": i, "from": since, "since": since})
    for group in _devices(d).values():
        group = [n for n in group if n in can]
        own = {n: normal["points"][n]["parts"].values() for n in group}
        most, usual = {n: max((q["limit"] for q in own[n]), default=math.inf) for n in group}, {n: max((abs(q["usual"]) + q["limit"] for q in own[n]), default=0.0) for n in group}
        clean = {n: {"measured": [v if c else None for v, c in zip(d["points"][n]["measured"], can[n])], "simulated": [v if c else None for v, c in zip(d["points"][n]["simulated"], can[n])]} for n in group}
        sums: dict[str, dict] = {n: {} for n in group}
        for i in range(120, size + 1, 30):
            clear = {}
            for n in group:
                first = stretch[n][i - 1]
                inside = [s for s in clean[n]["simulated"][max(first, i - LAG_WINDOW):i] if s is not None]
                if not inside or max(inside) - min(inside) <= 3 * most[n]:
                    continue  # the model moved too little to tell an earlier value from a later one
                v = lag(clean[n], i, first, sums[n])
                # A slow clock leaves nothing behind once it is corrected. A real lack of air or cooling does.
                if v and LEAST_LAG <= abs(v[0]) < MOST_LAG and v[1] > 0.5 and abs(v[3]) <= usual[n]:
                    clear[n] = v, first
            shifts = [v[0] for v, _ in clear.values()]
            if len(shifts) >= 2 and max(shifts) - min(shifts) <= 3:
                since = max(min(f for _, f in clear.values()), i - LAG_WINDOW)
                began({"kind": "lag", "test": "lag", "point": ", ".join(sorted(clear)), "alarm": i - 1, "sign": 1 if shifts[0] > 0 else -1, "largest": sorted(shifts)[len(shifts) // 2], "limit": LEAST_LAG, "end": i - 1, "from": since, "since": since})
                break
    room = {n: {t: max((q["limit"] for c, q in cases.items() if c in set(_jump_cases(d, n) if t == "jump" else tests[n][t][1])), default=math.inf) for t, cases in normal["points"][n].get("tests", {}).items() if t == "jump" or t in tests[n]} for n in tests}
    for e in events:
        used = e["point"].split(", ")
        if e["test"].startswith("against "):
            used.append(e["test"][8:])
        elif e["test"] == OPENING:
            used.append(_opening(d, e["point"]))
        came = [dt.datetime.fromisoformat(a) for n in used for a in d["points"][n].get("arrived", ())[e["from"]:e["alarm"] + 1] if a]
        e["alarm_at"] = max([dt.datetime.fromisoformat(d["targets"][e["alarm"]]), *came]).isoformat()
        if any(a for n in used for a in d["points"][n].get("assumed", ())[e["from"]:e["alarm"] + 1]):
            e["receipt_assumed"] = True  # then alarm_at is no recorded time
        for key in ("largest", "limit"):
            e[key] = round(e[key], 4)
    return {"events": sorted(events, key=lambda e: e["alarm"]), "judged": judged, "signs": {n: {t: "".join(x) for t, x in v.items()} for n, v in signs.items()}, "room": room, "limits": {n: max((q["limit"] for m, q in v["parts"].items() if m in d["modes"]), default=math.inf) for n, v in normal["points"].items()}}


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
    names, size = {p["twin"]: n for n, p in d["points"].items()}, len(d["targets"])
    out: list[dict[str, Any]] = []
    explained: set[str] = set()
    decided = max(dt.datetime.fromisoformat(t) for t in [d["targets"][-1], *(a for p in d["points"].values() for a in p.get("arrived", ()) if a)]).isoformat()

    def ways(point: str | None) -> set[int]:
        """The directions in which a point deviates. A jump back to where it was is no second direction."""
        own = [e for e in events if e["kind"] == "deviation" and e["point"] == point]
        return {e["sign"] for e in own if e["test"] != "jump" or all(x["test"] == "jump" for x in own)}

    def minutes(point: str) -> list[int]:
        return sorted({k for e in events if e["kind"] == "deviation" and e["point"] == point for k in range(e["alarm"], min(size, e["end"] + 1))})

    def share(point: str | None, test: str, at: Sequence[int], what: str) -> float | None:
        """Of these minutes, the part in which a test gave this sign; None if it was judged in less than half of them."""
        line = found["signs"].get(point, {}).get(test)
        seen = [line[k] for k in at if line[k] != "."] if line else []
        return seen.count(what) / len(seen) if seen and len(seen) >= len(at) / 2 else None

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
    outlets = [n for t, n in names.items() if t.endswith(".outlet_temp_c")]
    zones = {_part_of(t) for t in names if t.endswith(".temp_c")}
    warmer = [n for t, n in names.items() if t.endswith((".temp_c", ".outlet_flow_kg_s", ".supply_flow_kg_s", ".damper_fraction")) and ways(n) == {1}]  # what warm supply air leads to
    for s in (n for t, n in names.items() if t.endswith(".supply_temp_c")):
        if not ways(s) or s in explained:
            continue
        at, side = minutes(s), by[s]["sign"]
        # That a terminal agrees only says something where its usual distance from the supply air is much smaller than the deviation.
        apart = {o: v for o in outlets if (v := share(s, f"against {o}", at, "+" if side > 0 else "-")) is not None and (v > MOST or found["room"][s][f"against {o}"] < abs(by[s]["largest"]) / 2)}
        if len(ways(s)) == 1 and apart and all(v > MOST for v in apart.values()):
            say("supply air sensor", [s], "Only this sensor deviates. The air at " + " and ".join(apart) + " has the temperature it should have.", agree=apart)
        elif len(ways(s)) == 1 and apart and all(v < 1 - MOST for v in apart.values()):
            same = [o for o in outlets if ways(o) == {side}]
            if side > 0:
                say("less cooling from the coil", [s, *same, *warmer], "The supply air is warmer than it should be, and " + " and ".join(apart) + " measured the same.")
            else:
                say(None, [s, *same], "The supply air is colder than it should be at every sensor.", ["controls of the coil", "setpoint not as recorded"], "The valve or stage of the coil.")
        else:
            say(None, [s, *warmer], "The supply air sensor deviates, and no second sensor settles whether the air does.", ["supply air sensor", "less cooling from the coil"], "The air temperature at a terminal, or a hand-held thermometer in the duct.")
    fans = [n for t, n in names.items() if t.endswith(".supply_flow_kg_s")]
    for z in sorted(zones):
        group = [n for t, n in names.items() if _zone_of(_part_of(t), zones) == z]
        of = lambda end: next((n for n in group if d["points"][n]["twin"].endswith(end)), None)
        temp, flow, damper, outlet = names[f"{z}.temp_c"], of(".outlet_flow_kg_s"), of(".damper_fraction"), of(".outlet_temp_c")
        moved = [n for n in group if n in by and n not in explained]
        if -1 in ways(flow) and flow not in explained:
            at = minutes(flow)
            less, agrees = share(flow, OPENING, at, "-"), [f for f in fans if (share(f, BALANCE, at, "0") or 0) > MOST]
            fan = [f for f in fans if ways(f) == {-1}]
            if less is not None and less > MOST and agrees:
                say("air flow restriction", {*moved, *fan}, "Less air arrives than this opening of the damper lets through on healthy days, and the flow of the fan is lower by the same amount.", agree=agrees)
            elif less is None and damper in found["signs"] and 1 not in ways(damper) and -1 not in ways(damper) and fan:
                say("air flow restriction", {*moved, *fan}, "Less air arrives although the damper is as open as it should be, and the flow of the fan is lower as well.", agree=[damper])
        if ways(temp) and temp not in explained:
            step, why = _step(d, found, temp, flow, outlet, damper)
            if step:
                say("zone air sensor", moved, why, agree=[flow, outlet])
            elif (free := _answering(d, found, temp, damper, minutes(temp))) >= SETTLE and flow in found["signs"] and not ways(flow) and not ways(damper):
                say("zone air sensor", [temp], f"For {free} minutes the damper was free to answer to a real change of temperature and did not, and the air flow stayed as it should be.", agree=[flow, damper])
            else:
                say(None, [temp], "The zone temperature deviates, and nothing else shows whether the air does.", ["zone air sensor", "another load in the zone", *(["air flow restriction"] if 1 in ways(temp) else [])], "A second thermometer beside the sensor.")
        if ways(flow) and flow not in explained:
            say(None, [flow], "The air flow deviates, and nothing else supports one cause.", ["air flow sensor", "another load in the zone", "damper", *([] if ways(temp) else ["zone air sensor"])], "A flow hood at the terminal, and a second thermometer beside the sensor.")
    rest = sorted(set(by) - explained)
    if rest:
        say(None, rest, "These deviate and no rule explains them.", ["unknown"], "")
    return out


def _step(d: Day, found: Mapping[str, Any], temp: str, flow: str | None, outlet: str | None, damper: str | None) -> tuple[bool, str]:
    """Did the reading of a room jump from one minute to the next, while the supply of the terminal did nothing that could be the reason?
    What the terminal does afterwards against the jump is the answer of a controller that reads the same sensor."""
    gap = {n: [m - s if m is not None and s is not None else None for m, s in zip(d["points"][n]["measured"], d["points"][n]["simulated"])] for n in (temp, flow, outlet) if n}
    if damper is None or len(gap) < 3:
        return False, ""  # what the terminal did is only known with its flow, its air temperature and its damper
    first = min((e for e in found["events"] if e["point"] == temp and e["kind"] == "deviation"), key=lambda e: e["alarm"])

    def change(n: str, k: int, over: int = SHORT) -> float | None:
        old, new = gap[n][max(0, k - over):k], gap[n][k:k + over]
        return None if len(old) < over or len(new) < over or None in old or None in new else (math.fsum(new) - math.fsum(old)) / over
    usual = [abs(c) for k in range(len(gap[temp])) if (c := change(temp, k)) is not None]
    near = [(c * first["sign"], k) for k in range(max(0, first["from"] - 2 * SHORT), first["alarm"]) if (c := change(temp, k)) is not None]
    if not near:
        return False, ""
    size, k = max(near)
    whole = change(temp, k, WINDOW)
    if size < CLEAR * 1.4826 * statistics.median(usual) or whole is None or not MOST * abs(whole) <= size or whole * first["sign"] <= MOST * size:
        return False, ""  # not sudden, or it did not last
    if None in d["points"][damper]["measured"][k - SHORT:k + SHORT]:
        return False, ""
    for n, way in ((flow, -1), (outlet, 1)):
        c = change(n, k)
        if c is None or c * way * first["sign"] > found["room"].get(n, {}).get("jump", 0.0):
            return False, ""
    return True, f"The reading changed by {change(temp, k):.1f} K from one minute to the next, faster than the air of a room can. The air supplied did not change in a way that could explain it."


def _answering(d: Day, found: Mapping[str, Any], temp: str, damper: str | None, at: Sequence[int]) -> int:
    """For how many of these minutes the damper could have answered: between its stops in the building and in the model. 0 if the temperature had
    not been as expected before, in the same case, because then the controller may simply hold another setpoint."""
    if not damper or not at:
        return 0
    level, states = found["signs"][temp]["level"], d.get("states", {}).get(temp) or d["modes"]
    if sum(level[k] == "0" and states[k] == states[at[0]] for k in range(at[0])) < WINDOW:
        return 0
    p, stops = d["points"][damper], []
    for key in ("simulated", "measured"):
        floor = min((v for v in p[key] if v), default=0.0)
        stops.append({k for k in at if p[key][k] is not None and floor * 1.2 < p[key][k] < 0.95})
    return len(stops[0] & stops[1])


def usable(d: Day, found: Mapping[str, Any], before: int = 180) -> list[bool]:
    """Minutes that may be used to fit the model: none from three hours before a deviation was noticed until the day ends."""
    first = min((e["alarm"] for e in found["events"]), default=None)
    return [first is None or i < first - before for i in range(len(d["targets"]))]
