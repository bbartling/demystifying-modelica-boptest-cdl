"""Is the HVAC of a model plausible? Each answer says what was read, where, what could excuse it, and what to measure next.

Two kinds of evidence are kept apart. `design` is what the text says. `run` is what a simulation did, with all values of one comparison
taken at the same minute. The state is `attention`, `fine` or `unknown`; a missing value is unknown and never fine. Nothing here changes
a model, proposes a size or says that a code is violated: the text does not hold what that would need.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from . import graph, schedules
from .idf import Item, Model, number

FORMAT = "twin-plausibility/v1"
AUTO = ("autosize", "autocalculate")
HEATERS = ("coil:heating", "zonehvac:baseboard", "zonehvac:lowtemperatureradiant", "zonehvac:hightemperatureradiant", "zonehvac:ventilatedslab", "coilsystem:heating", "coil:userdefined")
WARMEST = ("setpointmanager:warmest", "setpointmanager:warmesttemperatureflow", "setpointmanager:multizone:cooling:average", "setpointmanager:singlezone:cooling", "setpointmanager:singlezone:reheat", "setpointmanager:coldest", "setpointmanager:followoutdoorairtemperature", "setpointmanager:outdoorairpretreat")
CURVE_TOLERANCE = 0.10  # EnergyPlus itself warns outside 10 % for most of these
HOT_C = 45.0  # as in airside.py: hotter air stays at the ceiling in most rooms
COLD_K, FLOW_KG_S, HEAT_W, SAMPLES_MIN = 1.0, 0.01, 50.0, 60


def value(m: Model, item: Item | None, key: str) -> float | None:
    """A number that is written in the text. A size that EnergyPlus finds by itself is None."""
    text = m.value(item, key) if item is not None else ""
    return None if not text or text.casefold() in AUTO else number(text)


def percent(parts: Sequence[float]) -> str:
    return f"{min(parts) * 100:g} %" if min(parts) == max(parts) else f"{min(parts) * 100:g} to {max(parts) * 100:g} %"


def shown(m: Model, item: Item, key: str, note: str = "") -> dict[str, Any]:
    return {"object": item.kind, "name": item.get(0) or None, "field": m.sch.label(item.kind, key) if m.sch else key, "value": m.value(item, key) or "blank", "line": item.line, "note": note}


def evaluate(m: Model, name: str, x: float, y: float = 0.0) -> float | None:
    """A performance curve at one point, within its limits as EnergyPlus applies them."""
    curve = next((i for i in m.items if i.kind.casefold().startswith("curve:") and i.get(0).casefold() == name.casefold()), None)
    if curve is None:
        return None
    kind, row = curve.kind.casefold().removeprefix("curve:"), m.row(curve)
    terms = {"linear": ("1", "x"), "quadratic": ("1", "x", "x2"), "cubic": ("1", "x", "x2", "x3"), "quartic": ("1", "x", "x2", "x3", "x4"), "biquadratic": ("1", "x", "x2", "y", "y2", "xy"),
             "quadraticlinear": ("1", "x", "x2", "y", "xy", "x2y"), "bicubic": ("1", "x", "x2", "y", "y2", "xy", "x3", "y3", "x2y", "xy2")}.get(kind)
    if terms is None:
        return None
    c = [number(curve.get(1 + n)) for n in range(len(terms))]
    if None in c:
        return None
    for axis in "xy":
        low, high = (number(str(row.get(f"{side}_value_of_{axis}", ""))) for side in ("minimum", "maximum"))
        at = x if axis == "x" else y
        at = max(at, low) if low is not None else at
        at = min(at, high) if high is not None else at
        x, y = (at, y) if axis == "x" else (x, at)
    known = {"1": 1.0, "x": x, "x2": x * x, "x3": x ** 3, "x4": x ** 4, "y": y, "y2": y * y, "y3": y ** 3, "xy": x * y, "x2y": x * x * y, "xy2": x * y * y}
    out = sum(a * known[t] for a, t in zip(c, terms))
    low, high = (number(str(row.get(f"{side}_curve_output", ""))) for side in ("minimum", "maximum"))
    return max(low if low is not None else out, min(high if high is not None else out, out))


@dataclass
class Least:
    """The least air flow of a terminal at the sampled times. What is not known stays None, with the reason in `missing`."""
    top: float | None  # m3/s
    key: str = ""
    share: list[float] | None = None
    available: list[float] | None = None
    missing: list[str] = field(default_factory=list)
    more: str = ""
    proof: list[dict[str, Any]] = field(default_factory=list)

    def low(self, n: int) -> float:
        """What it takes for certain."""
        return self.share[n] * self.top if self.share and self.top and self.available and self.available[n] > 0 else 0.0

    def high(self, n: int) -> float:
        """What its least flow can be at most, with everything that is not known at its worst."""
        if self.available and self.available[n] <= 0:
            return 0.0
        if self.top is None:
            return math.inf
        return self.top if self.share is None or self.more else self.share[n] * self.top


class _Reader:
    def __init__(self, m: Model):
        self.m, self.doc = m, graph.build(m, [])
        self.items = {(i.kind.casefold(), i.get(0).casefold()): i for i in m.items}
        self.equipment = {e["id"]: e for e in self.doc["equipment"]}
        self.zones = {z["id"]: z for z in self.doc["zones"]}
        self.weeks: dict[str, list[float] | None] = {}
        self.found: list[dict[str, Any]] = []

    def item(self, e: Mapping[str, Any]) -> Item:
        return self.items[e["type"].casefold(), e["name"].casefold()]

    def week(self, name: str) -> list[float] | None:
        """EnergyPlus takes a blank availability schedule as always on."""
        if not name:
            return [1.0] * len(schedules.SAMPLES)
        if name.casefold() not in self.weeks:
            self.weeks[name.casefold()] = schedules.week(self.m, name)
        return self.weeks[name.casefold()]

    def add(self, check: str, subject: str, state: str, claim: str, evidence: Iterable[dict[str, Any]] = (), exceptions: Sequence[str] = (), uncertainty: str = "", measure: str = "", zones: Sequence[str] = (), **more: Any) -> None:
        self.found.append({"id": f"{check}/{subject}", "check": check, "subject": subject, "name": (self.equipment.get(subject) or self.zones.get(subject) or {}).get("name", subject), "state": state, "claim": claim,
                           "evidence": list(evidence), "exceptions": list(exceptions), "uncertainty": uncertainty, "next_measurement": measure, "zones": list(zones), "basis": "design", **more})

    # --- what belongs together -----------------------------------------------------------------
    def loops(self) -> list[dict[str, Any]]:
        return [e for e in self.equipment.values() if e["category"] == "air loop"]

    def inside(self, ident: str) -> list[dict[str, Any]]:
        out = []
        for e in self.equipment.values():
            up = e.get("parent")
            while up:
                if up == ident:
                    out.append(e)
                    break
                up = self.equipment[up].get("parent")
        return out

    def fans(self, loop: Mapping[str, Any]) -> list[Item]:
        return [self.item(e) for e in self.inside(loop["id"]) if e["category"] == "fan"]

    def terminals(self, zone: str) -> list[dict[str, Any]]:
        return [e for e in self.equipment.values() if e["category"] == "air terminal" and zone in e.get("serves", ())]

    def least(self, item: Item) -> Least:
        """The least flow of a terminal as EnergyPlus 26.1 uses it. Only the field of the chosen method counts: a run with every combination showed that, also
        where the text of the IDD says that the larger of two counts. A blank or autosized field of that method is found during sizing."""
        kind, row, out = item.kind.casefold(), self.m.row(item), Least(top=value(self.m, item, "maximum_air_flow_rate"))
        ones = [1.0] * len(schedules.SAMPLES)

        def times(key: str, what: str) -> list[float] | None:
            got = self.week(row.get(key, ""))
            if row.get(key):
                out.proof.append(shown(self.m, item, key))
            if got is None:
                out.missing.append(f"{what} {row[key]} can not be read here")
            return got

        if "maximum_air_flow_rate" in row:
            out.proof.append(shown(self.m, item, "maximum_air_flow_rate"))
        out.available = times("availability_schedule_name", "the schedule")
        share: list[float] | None = None
        if kind in ("airterminal:singleduct:vav:reheat", "airterminal:singleduct:vav:noreheat"):
            method = (row.get("zone_minimum_air_flow_input_method") or "Constant").casefold()
            key = {"constant": "constant_minimum_air_flow_fraction", "fixedflowrate": "fixed_minimum_air_flow_rate", "scheduled": "minimum_air_flow_fraction_schedule_name"}.get(method)
            out.key = key or "zone_minimum_air_flow_input_method"
            if key is None:
                out.missing.append(f"the method {row['zone_minimum_air_flow_input_method']} is not known here")
            elif method == "scheduled":
                if row.get(key):
                    share = times(key, "the schedule")
                else:
                    out.missing.append("it takes its least flow from a schedule and names none")
            else:
                out.proof.append(shown(self.m, item, key))
                number_ = value(self.m, item, key)
                if number_ is None:
                    out.missing.append(f"{self.m.sch.label(item.kind, key)} is {row.get(key) or 'blank'}, so EnergyPlus finds it during sizing")
                elif method == "constant":
                    share = [number_ * x for x in ones]
                elif out.top:
                    share = [number_ / out.top for _ in ones]
                else:
                    out.missing.append("the largest flow is found during sizing")
            if share and method != "constant":
                out.proof.append(shown(self.m, item, "zone_minimum_air_flow_input_method"))
            if row.get("minimum_air_flow_turndown_schedule_name"):
                down = times("minimum_air_flow_turndown_schedule_name", "the turndown schedule")
                share = [a * b for a, b in zip(share, down)] if share and down else None
            if row.get("design_specification_outdoor_air_object_name"):
                out.more = f"it opens further when {row['design_specification_outdoor_air_object_name']} asks for outdoor air"
        elif kind.startswith("airterminal:singleduct:vav:heatandcool:"):
            out.key = "zone_minimum_air_flow_fraction"
            out.proof.append(shown(self.m, item, out.key))
            number_ = value(self.m, item, out.key)
            share = None if number_ is None else [number_ * x for x in ones]
            if share is None:
                out.missing.append(f"{self.m.sch.label(item.kind, out.key)} is {row.get(out.key) or 'blank'}")
        elif kind.startswith("airterminal:singleduct:constantvolume:"):
            share = ones
        else:
            out.missing.append(f"the least flow of {item.kind} is not read here")
        out.share = share
        if out.top is None:
            out.missing.append("the largest flow is found during sizing")
        out.missing = list(dict.fromkeys(out.missing))
        return out

    def shares(self, items: Iterable[Item]) -> tuple[list[float], int]:
        """Lowest and highest least flow, as a share of the largest one, of the terminals where it is known, and for how many it is not."""
        got = [self.least(i) for i in items]
        return [f for x in got if x.share for f in (min(x.share), max(x.share))], sum(x.share is None for x in got)

    def heaters(self, zone: str, loop: str) -> list[dict[str, Any]]:
        """Everything that can warm this room after the air left the air loop."""
        central = {e["id"] for e in self.inside(loop)}
        return [e for e in self.equipment.values() if zone in e.get("serves", ()) and e["id"] not in central and e["id"] != loop and (e["type"].casefold().startswith(HEATERS) or e["category"] == "heating coil")]

    def supply(self, loop: Mapping[str, Any]) -> tuple[tuple[float, float] | None, list[dict[str, Any]], str]:
        """(lowest, highest) supply temperature that is asked for at the outlet of the loop, its evidence, and why it is not known."""
        nodes = {n.casefold() for n in loop.get("outlets", ())}
        lists = {i.get(0).casefold(): {f.casefold() for f in i.fields[1:] if f} for i in self.m.all("NodeList")}
        for item in (i for i in self.m.items if i.kind.casefold().startswith("setpointmanager:") and "mixedair" not in i.kind.casefold()):
            row = self.m.row(item)
            place = next((v for k, v in row.items() if k.startswith("setpoint_node") and isinstance(v, str)), "").casefold()
            if not ({place} | lists.get(place, set())) & nodes or row.get("control_variable", "Temperature").casefold() != "temperature":
                continue
            kind = item.kind.casefold()
            if kind == "setpointmanager:scheduled":
                values = self.week(row["schedule_name"])
                proof = [shown(self.m, item, "schedule_name")]
                return ((min(values), max(values)), proof, "") if values else (None, proof, "its schedule can not be read here")
            limits = [number(str(v)) for k, v in row.items() if ("setpoint_at_outdoor" in k or k in ("minimum_supply_air_temperature", "maximum_supply_air_temperature", "minimum_setpoint_temperature", "maximum_setpoint_temperature")) and isinstance(v, str)]
            limits = [v for v in limits if v is not None]
            proof = [{"object": item.kind, "name": item.get(0), "field": "temperature limits", "value": ", ".join(f"{v:g}" for v in limits) or "blank", "line": item.line, "note": ""}]
            return ((min(limits), max(limits)), proof, "") if limits else (None, proof, f"{item.kind} without limits in the text")
        return None, [], "no manager sets a temperature at the outlet of this air system"

    def setpoints(self, zone: str) -> dict[str, tuple[list[float], dict[str, Any]]]:
        """Heating and cooling setpoint of a zone at the sampled times, with the evidence."""
        name, out = self.zones[zone]["name"].casefold(), {}
        lists = {i.get(0).casefold(): {f.casefold() for f in i.fields[1:] if f} for i in self.m.all("ZoneList")}
        for control in self.m.all("ZoneControl:Thermostat"):
            row = self.m.row(control)
            if name not in {row["zone_or_zonelist_name"].casefold(), *lists.get(row["zone_or_zonelist_name"].casefold(), ())}:
                continue
            for n in range(1, 5):
                item = self.items.get((row.get(f"control_{n}_object_type", "").casefold(), row.get(f"control_{n}_name", "").casefold()))
                if item is None:
                    continue
                for key, schedule in self.m.row(item).items():
                    mode = "heating" if key.startswith("heating") else "cooling" if key.startswith("cooling") else "heating" if "singleheating" in item.kind.casefold() and "schedule" in key else "cooling" if "singlecooling" in item.kind.casefold() and "schedule" in key else None
                    if mode and "schedule" in key and (values := self.week(schedule) if schedule else None):
                        out.setdefault(mode, (values, shown(self.m, item, key)))
        return out

    def people(self, zones: Iterable[str]) -> tuple[list[bool] | None, list[dict[str, Any]], str]:
        """Whether somebody is there at the sampled times, in any of these zones."""
        names = {self.zones[z]["name"].casefold() for z in zones}
        groups = {i.get(0).casefold(): {f.casefold() for f in i.fields[1:] if f} for i in (*self.m.all("ZoneList"), *self.m.all("SpaceList"))}
        spaces = {i.get(0).casefold(): i.get(1).casefold() for i in self.m.all("Space")}
        there, proof = None, []
        for item in self.m.all("People"):
            place = self.m.value(item, "zone_or_zonelist_or_space_or_spacelist_name").casefold()
            rooms = {spaces.get(p, p) for p in groups.get(place, {place})}
            if not rooms & names:
                continue
            values = self.week(self.m.value(item, "number_of_people_schedule_name"))
            if values is None:
                return None, [shown(self.m, item, "number_of_people_schedule_name")], "a schedule of people can not be read here"
            there = [a or v > 0 for a, v in zip(there or [False] * len(values), values)]
            proof.append(shown(self.m, item, "number_of_people_schedule_name"))
        return there, proof[:3], "" if there else "the model has no people in these zones"

    # --- checks --------------------------------------------------------------------------------
    def cold_supply(self) -> None:
        for loop in self.loops():
            zones = [z for z in loop.get("serves", ()) if self.terminals(z)]
            if not zones:
                continue
            supply, proof, why = self.supply(loop)
            bare, unknown = [], []
            for z in zones:
                heat = self.setpoints(z).get("heating")
                if heat is None:
                    unknown.append(z)
                elif not self.heaters(z, loop["id"]) and supply and supply[1] < max(heat[0]):
                    bare.append((z, heat))
            if supply is None:
                self.add("cold_supply", loop["id"], "unknown", f"It is not known how warm the supply air can get: {why}.", proof, measure="Supply air temperature on a cold morning", zones=zones)
            elif bare:
                minimum, _ = self.shares(self.item(t) for z, _ in bare for t in self.terminals(z))
                self.add("cold_supply", loop["id"], "attention",
                         f"{len(bare)} of {len(zones)} zones ask for up to {max(max(h[0]) for _, h in bare):g} °C and only get air of at most {supply[1]:g} °C. Nothing after the air system can warm them."
                         + (f" Their terminals still pass {percent(minimum)} of the design flow, so the air cools them while they ask for heat." if minimum and max(minimum) > 0 else ""),
                         [*proof, bare[0][1][1], *[{"object": self.item(t).kind, "name": t["name"], "field": "heating after the air system", "value": "none", "line": self.item(t).line, "note": self.zones[z]["name"]} for z, _ in bare[:5] for t in self.terminals(z)[:1]]],
                         ["Rooms in the middle of a building can be warmed by people and machines alone", "A program (EnergyManagementSystem) or a client can raise the supply temperature"],
                         "The text does not say whether these zones ever ask for heat. A run does.", "On a cold morning, in the same minute: temperature of the room, of the supply air, and position of the damper", [z for z, _ in bare], unknown_zones=unknown)
            else:
                self.add("cold_supply", loop["id"], "unknown" if len(unknown) == len(zones) else "fine",
                         "No zone of it has a heating setpoint that can be read." if len(unknown) == len(zones) else "Every zone with a heating setpoint has a heater after the air system, or air that can be warm enough.", proof, zones=zones, unknown_zones=unknown)

    def hours(self) -> None:
        for loop in self.loops():
            fans = self.fans(loop)
            if not fans:
                self.add("operating_hours", loop["id"], "unknown", "No fan with an availability schedule was found in this air system.")
                continue
            names = {self.m.value(f, "availability_schedule_name") for f in fans}
            weeks = [self.week(n) for n in names]
            proof = [shown(self.m, f, "availability_schedule_name", "blank means always" if not self.m.value(f, "availability_schedule_name") else "") for f in fans]
            if None in weeks:
                self.add("operating_hours", loop["id"], "unknown", "The schedule of the fan can not be read here.", proof, measure="Status of the fan over one week")
                continue
            on = [any(w[n] > 0 for w in weeks) for n in range(len(schedules.SAMPLES))]
            there, more, why = self.people(loop.get("serves", ()))
            low = min(min(w) for w in weeks)
            trap = f" The schedule goes down to {low:g}, and EnergyPlus takes every value above zero as on." if all(on) and 0 < low < max(max(w) for w in weeks) else ""
            managers = [i.kind for i in self.m.all("AvailabilityManager:NightCycle", "AvailabilityManager:NightVentilation", "AvailabilityManager:OptimumStart")]
            excuse = ["Laboratories, hospitals, data rooms and pressure control need air at all hours", "Available is not the same as running: a manager can still switch the fan"]
            share = sum(on) / len(on)
            if there is None or not any(there):
                self.add("operating_hours", loop["id"], "attention" if all(on) and trap else "unknown", f"The fan is available in {share:.0%} of the hours of a week, and {why or 'nobody is ever there'}, so nothing says when it is needed.{trap}", [*proof, *more], excuse,
                         "Without people in the model the hours of use are not known.", "Status of the fan and use of the rooms over one week", managers=sorted(set(managers)))
                continue
            empty = sum(o and not t for o, t in zip(on, there)) / len(on)
            closed = sum(t and not o for o, t in zip(on, there)) / len(on)
            self.add("operating_hours", loop["id"], "attention" if all(on) and not all(there) else "fine", f"The fan is available in {share:.0%} of the hours of a week, in {empty:.0%} while nobody is there.{trap}", [*proof, *more], excuse if all(on) else (),
                     "Available hours are not operating hours." if all(on) else "", "Status of the fan and use of the rooms over one week" if all(on) else "", managers=sorted(set(managers)))
            self.add("occupied_without_air", loop["id"], "attention" if closed > 0.02 else "fine", f"In {closed:.0%} of the hours of a week somebody is there and the fan is not available.", [*proof, *more],
                     ["Cleaning and guards are often in the schedule of people and need no full operation", "Windows or another system can bring the air"] if closed > 0.02 else (), measure="CO2 or temperature of a room in these hours" if closed > 0.02 else "")

    def both_ways(self) -> None:
        for loop in self.loops():
            cooling = [e for e in self.inside(loop["id"]) if e["category"].startswith("cooling coil")]
            warm = [z for z in loop.get("serves", ()) if any(e["category"] == "heating coil" for e in self.heaters(z, loop["id"]))]
            if not cooling or not warm:
                self.add("heating_and_cooling", loop["id"], "fine", "It has no cooling coil with a heating coil after it, so air is not cooled and warmed again.", zones=warm)
                continue
            supply, proof, why = self.supply(loop)
            parts, blind = self.shares(self.item(t) for z in warm for t in self.terminals(z))
            self.add("heating_and_cooling", loop["id"], "unknown", f"{len(warm)} zones can warm air that the central coil has cooled" + (f" to {supply[0]:g} °C" if supply else "") + (f", with at least {percent(parts)} of the design flow" if parts else "") + (f" (of {blind} terminals the least flow is not known)" if blind else "") + ". Whether both happen in the same minute only a run shows.",
                     proof, ["Drying the air needs both for a while", "The outdoor air can be cold enough, so that the central coil is off"], "A design that allows it does not prove it." + (f" {why.capitalize()}." if why else ""), "In the same minute: valve or stage of the central coil and of the reheat coils", warm)

    def reheat(self) -> None:
        """A coil in a terminal without a highest air temperature can blow very hot air at a small flow."""
        for loop in self.loops():
            rows = [self.item(t) for z in loop.get("serves", ()) for t in self.terminals(z)]
            rows = [i for i in rows if "maximum_reheat_air_temperature" in self.m.sch.props(i.kind)]
            open_, hot = [i for i in rows if value(self.m, i, "maximum_reheat_air_temperature") is None], [i for i in rows if (value(self.m, i, "maximum_reheat_air_temperature") or 0) > HOT_C]
            if not rows:
                continue
            bad = open_ + hot
            self.add("reheat_limit", loop["id"], "attention" if bad else "fine", f"{len(open_)} of {len(rows)} terminals have no limit for the temperature after their coil" + (f", and {len(hot)} allow more than {HOT_C:g} °C" if hot else "") + ". At a small flow the coil can then make air that no room gets." if bad
                     else f"All {len(rows)} terminals limit the temperature after their coil.", [shown(self.m, i, "maximum_reheat_air_temperature", "blank means no limit") for i in (bad or rows)[:5]], ["A small coil, or its control, can keep the air cool enough"] if bad else (),
                     "The text does not hold the size of the coil in every model." if bad else "", "Air temperature after the coil at the least flow" if bad else "")

    def flows(self) -> None:
        for e in (e for e in self.equipment.values() if e["category"] == "air terminal"):
            item = self.item(e)
            low = self.least(item)
            if low.share and max(low.share) > 1.0001:
                self.add("air_flow_limits", e["id"], "attention", f"Its least flow is {max(low.share):g} times its largest flow.", low.proof, measure="Air flow of the terminal with the damper at its least position", zones=e.get("serves", ()))
        for loop in self.loops():
            rows = [self.item(t) for z in loop.get("serves", ()) for t in self.terminals(z)]
            each = [self.least(i) for i in rows]
            tops = [x.top for x in each]
            fans = [value(self.m, f, "maximum_flow_rate") for f in self.fans(loop)]
            fan, proof = min((f for f in fans if f is not None), default=None), [shown(self.m, f, "maximum_flow_rate") for f in self.fans(loop) if "maximum_flow_rate" in self.m.row(f)]
            control = [self.items[k] for k in self.items if k[0] == "controller:outdoorair" and self.m.value(self.items[k], "mixed_air_node_name").casefold() in {n.casefold() for x in self.inside(loop["id"]) for n in x.get("outlets", ())}]
            outside = value(self.m, control[0], "minimum_outdoor_air_flow_rate") if control else None
            asked = self.m.value(control[0], "minimum_outdoor_air_schedule_name") if control else ""
            fresh = self.week(asked)
            on = [self.week(self.m.value(f, "availability_schedule_name")) for f in self.fans(loop)]
            certain = [n for n in range(len(schedules.SAMPLES)) if all(w is not None and w[n] > 0 for w in on)]
            possible = [n for n in range(len(schedules.SAMPLES)) if all(w is None or w[n] > 0 for w in on)]
            missing = [f"{i.get(0)}: {why}" for i, x in zip(rows, each) for why in (*x.missing, *([x.more] if x.more else ()))]
            if fan is None:
                missing.insert(0, "the largest flow of the fan is found during sizing")
            if None in on:
                missing.append("the schedule of the fan can not be read here")
            if outside is not None and fresh is None:
                missing.append(f"the schedule {asked} of the least outdoor air can not be read here")
            if not rows:
                missing.append("no air terminal was found")
            low, when = max(((sum(x.low(n) for x in each), -n) for n in certain), default=(0.0, 0))
            high = max((sum(x.high(n) for x in each) for n in possible), default=0.0)
            air = None if outside is None else outside * max((fresh[n] for n in possible), default=0.0) if fresh else outside
            sums = {"fan_m3_s": fan, "terminals_least_m3_s": round(low, 4), "terminals_least_is_complete": not any(x.missing or x.more for x in each), "terminals_largest_not_coincident_m3_s": None if None in tops else round(sum(tops), 4), "outdoor_least_m3_s": air, "at": schedules.SAMPLES[-when].strftime("%A %H:%M, month %m") if low else None}
            bad = fan is not None and (low > fan * 1.001 or (air is not None and fresh is not None and air > fan * 1.001))
            fine = fan is not None and bool(rows) and high <= fan * 1.001 and (air is None or air <= fan * 1.001)
            proof += [shown(self.m, c, "minimum_outdoor_air_flow_rate") for c in control[:1]]
            if not bad and not fine:
                known = f" At least {low:g} m³/s are certain." if low else ""
                few = "; ".join(missing[:3]) + (f"; and {len(missing) - 3} more" if len(missing) > 3 else "")
                self.add("air_flow_balance", loop["id"], "unknown", f"Whether the fan can bring the least flow of all terminals can not be told from the text: {few}.{known}", proof + [p for x in each if x.missing or x.more for p in x.proof[-1:]][:5],
                         measure="The sizing table of a check has the flows that EnergyPlus finds. A schedule from a file needs a run", missing=missing, sums=sums)
                continue
            total = sum(tops) if None not in tops else None
            self.add("air_flow_balance", loop["id"], "attention" if bad else "fine", f"The fan moves at most {fan:g} m³/s. The terminals take at least {low:g} m³/s at the same time" + (f" ({sums['at']})" if bad and low > fan else "") + (f", and their largest flows add up to {total:g} m³/s." if total is not None else ".")
                     + (f" Outdoor air is at least {air:g} m³/s." if air is not None else "") + (" The sum of the largest flows may be more than the fan: rooms do not all peak in the same hour." if total is not None and total > fan else ""),
                     proof + ([p for x in each for p in x.proof if p["field"] != "Maximum Air Flow Rate"][:6] if bad else []), measure="Air flow of the fan and of the terminals in the same minute" if bad else "", missing=missing, sums=sums)

    def economizer(self) -> None:
        for item in self.m.all("Controller:OutdoorAir"):
            nodes = {n.casefold() for n in (self.m.value(item, "mixed_air_node_name"), self.m.value(item, "return_air_node_name")) if n}
            loop = next((l for l in self.loops() if nodes & {n.casefold() for x in self.inside(l["id"]) for n in (*x.get("outlets", ()), *x.get("inlets", ()))}), None)
            if loop is None:
                continue
            cooled = any(e["category"].startswith("cooling coil") for e in self.inside(loop["id"]))
            kind = self.m.value(item, "economizer_control_type") or "NoEconomizer"
            none = kind.casefold() == "noeconomizer"
            self.add("free_cooling", loop["id"], "attention" if none and cooled else "fine", "It cools with a coil and never takes more outdoor air than needed, also when that is cool." if none and cooled else "It uses cool outdoor air." if not none else "It has no cooling coil.",
                     [shown(self.m, item, "economizer_control_type")], ["Small systems, humid climates and rooms with dry or clean air often go without", "Water-side free cooling can do the same"] if none and cooled else (),
                     "Whether it pays depends on the climate and the hours of use." if none and cooled else "", "Outdoor and return air temperature while the coil runs" if none and cooled else "")

    def enable(self) -> None:
        owners: dict[str, list[str]] = {}
        for loop in self.loops():
            for f in self.fans(loop):
                owners.setdefault(self.m.value(f, "availability_schedule_name").casefold(), []).append(loop["id"])
        for loop in self.loops():
            for f in self.fans(loop)[:1]:
                name = self.m.value(f, "availability_schedule_name")
                shared = [self.equipment[o]["name"] for o in dict.fromkeys(owners[name.casefold()]) if o != loop["id"]] if name else []
                writable = any(p["object"] == loop["id"] and p["name"].endswith(".enable") for p in self.doc["points"])
                users = sorted({i.kind for i in self.m.items if name and any(v.casefold() == name.casefold() for v in i.fields[1:]) and not i.kind.casefold().startswith(graph.HVAC_USERS)})
                self.add("enable_schedule", loop["id"], "fine" if writable and not shared else "attention",
                         "A schedule of its own switches this air system." if writable and not shared else "It has no schedule, so it is always available and nothing can switch it from outside." if not name
                         else f"Its schedule {name} also belongs to {', '.join(shared or users) or 'other objects'}. Switching it would switch those too, so this service gives no enable point.",
                         [shown(self.m, f, "availability_schedule_name")], measure="" if writable and not shared else "Ask who else uses this schedule in the real controls")

    def plant(self) -> None:
        for item in self.m.all("PlantLoop", "CondenserLoop"):
            row = self.m.row(item)
            prefix = "condenser_side" if item.kind.casefold() == "condenserloop" else "plant_side"
            top, name = value(self.m, item, "maximum_loop_flow_rate"), item.get(0)
            parts = {side: [self.items[k] for k in _branch_parts(self.m, row.get(f"{p}_branch_list_name", ""))if k in self.items] for side, p in (("supply", prefix), ("demand", "demand_side" if prefix == "plant_side" else "condenser_demand_side"))}
            size = lambda rows, keys: [(i, k, v) for i in rows for k in keys if k in self.m.row(i) and (v := value(self.m, i, k)) is not None][:200]
            coils = size(parts["demand"], ("design_water_flow_rate", "maximum_water_flow_rate"))
            pumps = size(parts["supply"], ("design_maximum_flow_rate", "design_flow_rate"))
            makers = size(parts["supply"], ("reference_capacity", "nominal_capacity"))
            subject = f"plant:{graph.slug(name)}"
            too_big = [(i, k, v) for i, k, v in coils if top is not None and v > top * 1.001]
            weak = [(i, k, v) for i, k, v in pumps if top is not None and v < top * 0.999]
            if top is None or (not coils and not pumps):
                self.add("plant_flow", subject, "unknown", f"{name}: the flow of the loop or of its coils is found by EnergyPlus during sizing. The text can not be checked.", [shown(self.m, item, "maximum_loop_flow_rate")])
            elif too_big or weak:
                self.add("plant_flow", subject, "attention", f"{name} moves at most {top:g} m³/s. " + (f"{too_big[0][0].get(0)} alone asks for {too_big[0][2]:g} m³/s." if too_big else f"Its pump {weak[0][0].get(0)} gives {weak[0][2]:g} m³/s."), [shown(self.m, item, "maximum_loop_flow_rate"), *[shown(self.m, i, k) for i, k, _ in (too_big or weak)[:5]]],
                         measure="Flow of the loop with all valves open")
            else:
                self.add("plant_flow", subject, "fine", f"{name} moves at most {top:g} m³/s, and no coil alone asks for more. Together the coils could ask for {sum(v for _, _, v in coils):g} m³/s, but they do not all peak in the same hour.", [shown(self.m, item, "maximum_loop_flow_rate")])
            if makers:
                self.add("plant_capacity", subject, "unknown", f"{name} has {sum(v for _, _, v in makers) / 1000:g} kW of nominal capacity. Whether that is enough depends on the load in the same hour, which the text does not hold.", [shown(self.m, i, k) for i, k, _ in makers[:5]],
                         ["Two machines can be there so that one is spare"], "Nominal capacity holds at rated temperatures only.", "Supply temperature of the loop in the hottest hour")

    def curves(self) -> None:
        for item in self.m.items:
            kind = item.kind.casefold()
            row = self.m.row(item) if kind in RATED or kind in POLYNOMIALS else {}
            wrong, seen, dark = [], 0, []
            for key, at in RATED.get(kind, {}).items():
                if not row.get(key):
                    continue
                point = at(self.m, item) if callable(at) else at
                got = evaluate(self.m, row[key], *point) if point else None
                if got is None:
                    dark.append(row[key])
                    continue
                seen += 1
                if abs(got - 1) > CURVE_TOLERANCE:
                    wrong.append((key, row[key], point, got))
            if kind in POLYNOMIALS:
                c = [number(str(row.get(k, ""))) for k in POLYNOMIALS[kind]]
                if any(v is not None for v in c):
                    seen += 1
                    if abs(sum(v or 0 for v in c) - 1) > CURVE_TOLERANCE:
                        wrong.append((POLYNOMIALS[kind][0], "its own coefficients", (1.0,), sum(v or 0 for v in c)))
            if not seen and not dark:
                continue
            subject = f"{graph.slug(item.kind)}:{graph.slug(item.get(0))}"
            if wrong:
                self.add("curve_at_rating", subject, "attention", f"{item.get(0)}: " + "; ".join(f"{n} gives {v:.2f} at the rated point ({', '.join(f'{x:g}' for x in p)}) and should give about 1" for _, n, p, v in wrong) + ". Capacity or power is then wrong by that factor in all hours.",
                         [shown(self.m, item, k) for k, *_ in wrong], ["A curve can be normal to another point than the one that is entered"], "", "Capacity and power at a known condition, or the data sheet")
            else:
                self.add("curve_at_rating", subject, "fine" if seen else "unknown", f"{item.get(0)}: {seen} {'curve gives' if seen == 1 else 'curves give'} about 1 at the rated point." + (f" {len(dark)} can not be read here." if dark else ""))


def _branch_parts(m: Model, name: str) -> list[tuple[str, str]]:
    found = m.one("BranchList", name) if name else None
    out = []
    for branch in (m.one("Branch", b) for b in (found.fields[1:] if found else ()) if b):
        for group in (v for v in (m.row(branch) if branch else {}).values() if isinstance(v, list)):
            out += [(line.get("component_object_type", "").casefold(), line.get("component_name", "").casefold()) for line in group]
    return out


def _chiller(m: Model, i: Item) -> tuple[float, float] | None:
    a, b = (value(m, i, k) for k in ("reference_leaving_chilled_water_temperature", "reference_entering_condenser_fluid_temperature"))
    return (a if a is not None else 6.67, b if b is not None else 29.4)


# Rating points of EnergyPlus: indoor wet bulb and outdoor dry bulb for cooling, outdoor or indoor and outdoor dry bulb for heating, fraction 1 for the rest.
RATED: dict[str, dict[str, Any]] = {
    "coil:cooling:dx:singlespeed": {"total_cooling_capacity_function_of_temperature_curve_name": (19.44, 35.0), "energy_input_ratio_function_of_temperature_curve_name": (19.44, 35.0),
                                    "total_cooling_capacity_function_of_flow_fraction_curve_name": (1.0,), "energy_input_ratio_function_of_flow_fraction_curve_name": (1.0,), "part_load_fraction_correlation_curve_name": (1.0,)},
    "chiller:electric:eir": {"cooling_capacity_function_of_temperature_curve_name": _chiller, "electric_input_to_cooling_output_ratio_function_of_temperature_curve_name": _chiller,
                             "electric_input_to_cooling_output_ratio_function_of_part_load_ratio_curve_name": (1.0,)},
    "coil:heating:dx:singlespeed": {"heating_capacity_function_of_flow_fraction_curve_name": (1.0,), "energy_input_ratio_function_of_flow_fraction_curve_name": (1.0,), "part_load_fraction_correlation_curve_name": (1.0,)},
}
POLYNOMIALS = {"fan:variablevolume": [f"fan_power_coefficient_{n}" for n in range(1, 6)], "pump:variablespeed": [f"coefficient_{n}_of_the_part_load_performance_curve" for n in range(1, 5)]}


def design(m: Model) -> dict[str, Any]:
    r = _Reader(m)
    for step in (r.cold_supply, r.hours, r.both_ways, r.reheat, r.flows, r.economizer, r.enable, r.plant, r.curves):
        step()
    order = {"attention": 0, "unknown": 1, "fine": 2}
    r.found.sort(key=lambda f: order[f["state"]])
    return {"format": FORMAT, "findings": r.found, "counts": {s: sum(f["state"] == s for f in r.found) for s in order}, "samples": "schedules were read every half hour of one week in each month, without holidays",
            "note": "These are questions for an engineer, not verdicts. Nothing was changed, and no size or control was tuned."}


def observed(doc: Mapping[str, Any], samples: Sequence[Mapping[str, float | None]], minutes: float = 1.0) -> list[dict[str, Any]]:
    """What a run did. Every comparison takes its values from one and the same sample. doc: the building graph of the same model."""
    equipment = {e["id"]: e for e in doc["equipment"]}
    points = {(p["object"], p["name"].rpartition(".")[2]): p["name"] for p in doc["points"] if p["direction"] == "output"}
    out = []

    def under(e: Mapping[str, Any], loop: str) -> bool:
        up = e.get("parent")
        while up:
            if up == loop:
                return True
            up = equipment.get(up, {}).get("parent")
        return False

    for loop in (e for e in equipment.values() if e["category"] == "air loop"):
        zones = [z for z in doc["zones"] if z["id"] in loop.get("serves", ())]
        central = [points[e["id"], "total_cooling_w"] for e in equipment.values() if e["category"] == "cooling coil" and under(e, loop["id"]) and (e["id"], "total_cooling_w") in points]
        reheat = {z["id"]: [points[e["id"], "heating_w"] for e in equipment.values() if e["category"] == "heating coil" and z["id"] in e.get("serves", ()) and not under(e, loop["id"]) and (e["id"], "heating_w") in points] for z in zones}
        fans = [points[e["id"], "flow_kg_s"] for e in equipment.values() if e["category"] == "fan" and under(e, loop["id"]) and (e["id"], "flow_kg_s") in points]
        supplies = {z["id"]: [(points.get((e["id"], "outlet_temp_c")), points.get((e["id"], "outlet_flow_kg_s"))) for e in equipment.values() if e["category"] == "air terminal" and z["id"] in e.get("serves", ())] for z in zones}
        cold, judged, both, both_j, air, air_judged = {}, 0, 0, 0, 0, 0
        each: dict[str, float] = {}
        together = 0.0
        for s in samples:
            asked = 0.0
            whole = True
            for z in zones:
                t, h = s.get(points.get((z["id"], "temp_c"))), s.get(points.get((z["id"], "heating_setpoint_sensed_c")))
                c = s.get(points.get((z["id"], "cooling_rate_w")))
                if c is None:
                    whole = False
                else:
                    asked += c
                    each[z["id"]] = max(each.get(z["id"], 0.0), c)
                pairs = [(s.get(a), s.get(b)) for a, b in supplies[z["id"]]]
                if t is None or h is None or not pairs or any(None in p for p in pairs):
                    continue
                judged += 1
                if t < h - COLD_K and any(b > FLOW_KG_S and a < t for a, b in pairs):
                    cold[z["id"]] = cold.get(z["id"], 0) + 1
            together = max(together, asked) if whole else together
            cooled, warmed = [s.get(n) for n in central], [s.get(n) for names in reheat.values() for n in names]
            if central and warmed and None not in cooled and None not in warmed:
                both_j += 1
                if sum(cooled) > HEAT_W and sum(warmed) > HEAT_W:
                    both += 1
                    each["_overlap"] = each.get("_overlap", 0.0) + min(sum(cooled), sum(warmed)) * minutes / 60000
            flow = [s.get(n) for n in fans]
            if flow and None not in flow:
                air_judged += 1
                air += sum(flow) > FLOW_KG_S
        overlap = each.pop("_overlap", 0.0)
        enough = len(samples) >= SAMPLES_MIN
        name = {z["id"]: z["name"] for z in zones}
        row = lambda check, state, claim, **more: out.append({"id": f"{check}/{loop['id']}", "check": check, "subject": loop["id"], "name": loop["name"], "basis": "run", "state": state if enough else "unknown", "claim": claim if enough else f"Only {len(samples)} minutes are stored. At least {SAMPLES_MIN} are needed.", **more})
        row("cold_supply", "unknown" if not judged else "attention" if cold else "fine", "No minute has all values that this needs." if not judged else f"In {sum(cold.values())} zone minutes of {judged} a room was more than {COLD_K:g} K below its heating setpoint and got air colder than itself." if cold else "No room below its heating setpoint got air colder than itself.",
            zones=sorted(cold, key=lambda z: -cold[z]), minutes_by_zone={name[z]: n for z, n in sorted(cold.items(), key=lambda kv: -kv[1])[:20]})
        if central and any(reheat.values()):
            row("heating_and_cooling", "unknown" if not both_j else "attention" if both > 0.05 * both_j else "fine", "No minute has all values that this needs." if not both_j else f"In {both} of {both_j} minutes the central coil cooled while reheat coils warmed. The smaller of the two adds up to {overlap:.1f} kWh.", overlap_kwh=round(overlap, 2))
        if fans:
            row("operating_hours", "unknown" if not air_judged else "fine", f"The fan moved air in {air} of {air_judged} minutes. That is operation, not availability.", running_share=round(air / air_judged, 3) if air_judged else None)
        if each and together:
            row("peaks", "fine", f"The largest cooling of the rooms in one minute was {together / 1000:.1f} kW. The largest values of each room add up to {sum(each.values()) / 1000:.1f} kW" + (", but they were not at the same time." if sum(each.values()) > together * 1.001 else ", all in the same minute."), coincident_w=round(together), not_coincident_w=round(sum(each.values())))
    return out


def join(text: Mapping[str, Any], run: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The design beside what a run did. A run can answer a question of the design for its own hours only."""
    seen = {r["id"]: r for r in run}
    rows = [{**f, "run": seen.pop(f["id"], None)} for f in text["findings"]]
    return {**text, "findings": rows, "run_only": list(seen.values())}
