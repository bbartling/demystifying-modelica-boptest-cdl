"""Answers about the physics of one model: per zone, surface, layer and sensor position, each with the lines that prove it.

Four things are kept apart. `declared` is what the text says, None when it says nothing. `valid` is whether the needed companions are there.
`effective` is what EnergyPlus uses; `basis` says whether EnergyPlus reported it in a check of exactly this model, or whether a rule predicts
it. `unknown` lists what neither the text nor the engine can tell, for example where a sensor hangs. An unknown is never filled in.

A choice of solver is not a calibration parameter. The experiments here show how much an answer depends on it; none of them is a fit.
"""
from __future__ import annotations

import math
from typing import Any, Iterable, Mapping

from . import idf, physics
from .physics import CHANGING, CONDFD, CTF, EMPD, FINE, HAMT, HAMT_PARTS, RADIANT, Reading

FORMAT = "twin-advice/v1"
REFERENCE = "EnergyPlus 26.1"
STEPS = (1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30, 60)  # Timestep, "Allowable values" in Energy+.schema.epJSON 26.1
HEAVY = 150.0  # kJ/(m2 K). A limit of this service for calling a surface heavy, not one of EnergyPlus
DAY = 86400.0
LAYERED = ("ThreeNodeDisplacementVentilation", "UnderFloorAirDistributionInterior", "UnderFloorAirDistributionExterior")
THERMOSTAT_HEIGHT = {"RoomAirSettings:ThreeNodeDisplacementVentilation": (3, 1.1), "RoomAirSettings:UnderFloorAirDistributionInterior": (5, 1.2), "RoomAirSettings:UnderFloorAirDistributionExterior": (5, 1.2)}  # field and the default of a blank one, m
BORDER, MIXED = "Room Air Zone Transition Height", "Room Air Zone Is Mixed Status"
SUBZONE = {layer: f"Room Air Zone {layer.title()} Subzone Temperature" for layer in ("floor", "occupied", "mixed")}
FLOOR_TOP = 0.2  # m, the fixed thickness of the floor subzone. Engineering Reference 26.1, section 13.3.3
COMPARE = {"<": float.__lt__, ">": float.__gt__, "==": float.__eq__}
VAV = tuple(f"AirTerminal:{k}" for k in ("SingleDuct:VAV:NoReheat", "SingleDuct:VAV:Reheat", "SingleDuct:VAV:Reheat:VariableSpeedFan", "SingleDuct:VAV:HeatAndCool:NoReheat", "SingleDuct:VAV:HeatAndCool:Reheat",
                                          "SingleDuct:SeriesPIU:Reheat", "SingleDuct:ParallelPIU:Reheat", "DualDuct:VAV", "DualDuct:VAV:OutdoorAir"))
# How EnergyPlus writes a convection model in eplusout.eio.
REPORTED = {"ashraetarp": "TARP", "ashraesimple": "Simple", "user supplied value": "given coefficient", "mixing/well-stirred": "Mixing"}
LIMITS = {
    "ctf": "Constant properties, no moisture. The method is exact for a linear wall; its time step can be longer than the zone step for very heavy or insulated walls.",
    "condfd": "Results depend on the node distance and on 20 or more zone steps per hour. No moisture.",
    "empd": "Moisture is stored in two thin layers at the inside surface only. Heat still uses conduction transfer functions.",
    "hamt": "Needs measured sorption, suction, diffusion and conductivity data of every layer.",
    "mixing": "One temperature for all the air of the zone. Height, drafts and short circuits do not exist in it.",
}
SENSOR_FACTS = {
    "point": "name of the point in the building system, so that the comparison can be repeated", "height_m": "height above the floor", "mounting": "wall, pole, duct or surface",
    "time_constant_s": "response of the sensor, from its data sheet or a step test", "delay_s": "transport and sampling delay", "radiation": "shielded, or exposed to sun, window or lamps",
    "node": "EnergyPlus node of a duct sensor", "mixing": "single point or averaging sensor in a duct",
}


def _proof(item: idf.Item | None, note: str = "", missing: str = "") -> dict[str, Any]:
    if item is None:
        return {"object": missing, "name": None, "line": None, "note": note or "not in the model: the default of EnergyPlus counts"}
    return {"object": item.kind, "name": item.get(0) or None, "line": item.line, "note": note}


def _number(text: str) -> float | None:
    v = idf.number(text)
    return float(v) if v is not None and math.isfinite(v) else None


def _output(variable: str, key: str, layer: str | None = None, use_when: Mapping[str, Any] | None = None) -> dict[str, Any]:
    return {"variable": variable, "key": key, "layer": layer, "use_when": use_when}


def _selection(kind: str, height: float | None = None, candidates: Iterable[dict[str, Any]] = (), depends_on: Iterable[dict[str, Any]] = (), when_mixed: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Which output counts, as data: a program that reads only the answer can choose in every time step."""
    return {"kind": kind, "height_m": height, "candidates": list(candidates), "depends_on": list(depends_on), "when_mixed": when_mixed, "at_boundary": "unknown", "if_missing": "unknown"}


def choose(selection: Mapping[str, Any], values: Mapping[str, float]) -> dict[str, Any]:
    """The value of one time step, {variable name: value}, by the rule of `selection`. Unknown has a reason; no other output stands in."""
    def unknown(reason: str) -> dict[str, Any]:
        return {"value": None, "variable": None, "key": None, "reason": reason}

    def read(name: str) -> float | None:
        try:
            v = float(values[name])
        except (KeyError, TypeError, ValueError):
            return None
        return v if math.isfinite(v) else None

    def take(row: Mapping[str, Any], reason: str) -> dict[str, Any]:
        v = read(row["variable"])
        return unknown(f"there is no value of {row['variable']}") if v is None else {"value": v, "variable": row["variable"], "key": row["key"], "reason": reason}

    kind, rows = selection["kind"], selection["candidates"]
    if kind == "fixed":
        return take(rows[0], "one output in every step")
    if kind != "by_transition_height":
        return unknown("it is not known which output stands for the sensor")
    seen = {d["variable"]: read(d["variable"]) for d in selection["depends_on"]}
    gone = [name for name, v in seen.items() if v is None]
    if gone:
        return unknown(f"there is no value of {', '.join(gone)}")
    mixed = selection["when_mixed"]
    status = seen[mixed["signal"]]
    if COMPARE[mixed["operator"]](status, float(mixed["value"])):
        return take(mixed, "the zone is well mixed in this step")
    if status != mixed["otherwise"]:
        return unknown(f"{mixed['signal']} is {status}: the zone was mixed during a part of the step only")
    border = seen[rows[0]["use_when"]["signal"]]
    if border <= 0:
        return unknown(f"{rows[0]['use_when']['signal']} is {border}, which is no height")
    for row in rows:
        when = row["use_when"]
        if COMPARE[when["operator"]](seen[when["signal"]], float(when["value"])):
            return take(row, f"the border is at {border} m")
    return unknown("the sensor is at the border between two layers")


class Building:
    """The lists of physics.Reading, arranged by zone."""

    def __init__(self, text: str, sch: Any = None, engine: Mapping[str, Any] | None = None):
        self.r = Reading(idf.Model(text, sch))
        self.m, self.engine = self.r.m, engine or None
        self.known = {c.casefold(): c for c in physics.setting("conduction")["choices"]}
        self.by_name = {k: {i.get(0).casefold(): i for i in self.m.all(k)} for k in ("Material", "Material:NoMass", "Material:AirGap", "Construction", *CHANGING, "MaterialProperty:MoisturePenetrationDepth:Settings")}
        self.sources = {i.get(1).casefold(): i for i in self.m.all("ConstructionProperty:InternalHeatSource")}
        self.nodes = {i.get(0).casefold(): [f for f in i.fields[1:] if f] for i in self.m.all("NodeList")}
        self.findings = physics.compatibility(self.r)
        self.coefficients = self._coefficients()
        self.surfaces = [self._surface(row) for row in self.r.surface_rows()]

    # --- surfaces ------------------------------------------------------------------------------
    def layer(self, name: str, position: int, count: int) -> dict[str, Any]:
        key = name.casefold()
        out: dict[str, Any] = {"name": name, "position": position, "side": "outside" if position == 1 else "inside" if position == count else "middle", "type": None, "special": [], "proof": []}
        if item := self.by_name["Material"].get(key):
            d, k, rho, cp = (_number(item.get(i)) for i in (2, 3, 4, 5))
            out |= {"type": "Material", "thickness_m": d, "conductivity_w_mk": k, "density_kg_m3": rho, "specific_heat_j_kgk": cp, "proof": [_proof(item)]}
            if None not in (d, k, rho, cp) and rho * cp > 0:
                reach = math.sqrt(k / (rho * cp) * DAY / math.pi)  # depth at which a daily wave has fallen to 37 %
                out |= {"storage_kj_m2k": round(rho * cp * d / 1000, 1), "daily_depth_m": round(reach, 3)}
        elif item := self.by_name["Material:NoMass"].get(key) or self.by_name["Material:AirGap"].get(key):
            out |= {"type": item.kind, "resistance_m2k_w": _number(item.get(2 if item.kind.casefold() == "material:nomass" else 1)), "storage_kj_m2k": 0.0, "proof": [_proof(item, "has no heat capacity")]}
        else:
            other = next((i for i in self.m.items if i.kind.casefold().startswith(("material", "windowmaterial")) and not i.kind.casefold().startswith("materialproperty") and i.get(0).casefold() == key), None)
            out |= {"type": other.kind if other else None, "proof": [_proof(other)] if other else [{"object": "Material", "name": name, "line": None, "note": "this layer is not defined in the model"}]}
        for kind in CHANGING:
            if item := self.by_name[kind].get(key):
                out["special"].append(kind)
                out["proof"].append(_proof(item))
        return out

    def _coefficients(self) -> dict[tuple[str, str], tuple[str, idf.Item]]:
        """Convection that is set for one surface: (surface, side) -> what is used there."""
        out = {}
        for i in self.m.all("SurfaceProperty:ConvectionCoefficients"):
            for at in (1, 6):
                if i.get(at):
                    kind = i.get(at + 1)
                    out[i.get(0).casefold(), i.get(at).casefold()] = ("given coefficient" if kind.casefold() in ("value", "schedule", "usercurve") else kind, i)
        return out

    def _convection(self, side: str, name: str, zone: str, boundary: str) -> dict[str, Any]:
        base = physics.setting(f"{side}_convection")
        whole, z = self.m.one(base["object"]), next((i for i in self.m.all("Zone") if i.get(0).casefold() == zone.casefold()), None)
        own = z.get(physics.setting(f"zone_{side}_convection")["index"]) if z else ""
        chain = []
        if (name.casefold(), side) in self.coefficients:
            value, item = self.coefficients[name.casefold(), side]
            chain.append({"from": "surface", "value": value, "proof": _proof(item)})
        if own:
            chain.append({"from": "zone", "value": own, "proof": _proof(z)})
        chain.append({"from": "building", "value": self.r.value(base["id"]), "proof": _proof(whole, missing=base["object"])})
        grouped = [i for i in self.m.all("SurfaceProperty:ConvectionCoefficients:MultipleSurface") if side in (i.get(1).casefold(), i.get(6).casefold())]
        used = chain[0]["value"]
        out: dict[str, Any] = {"declared": chain[0]["value"] if chain[0]["proof"]["line"] else None, "from": chain[0]["from"] if chain[0]["proof"]["line"] else "default", "effective": used, "basis": "rule", "chain": chain, "unknown": []}
        if side == "outside" and boundary != "outdoors":
            out |= {"effective": None, "why": f"not used: the other side is {boundary}"}
        elif grouped:
            out["unknown"].append(f"SurfaceProperty:ConvectionCoefficients:MultipleSurface (line {grouped[0].line}) can change this surface; check the model to see what EnergyPlus uses")
        seen = (self.engine or {}).get("surfaces", {}).get(name.upper(), {}).get(f"{side}_convection")
        if seen and not (side == "outside" and boundary != "outdoors"):
            word = REPORTED.get(seen.casefold(), seen)
            word = "SimpleCombined" if side == "outside" and word == "Simple" else word
            out |= {"agrees": word.casefold() == used.casefold(), "effective": word, "basis": "engine", "unknown": []}
        if side == "inside" and str(out["effective"]).casefold() == "adaptiveconvectionalgorithm":
            out["unknown"].append("which correlation the adaptive method picks changes with the air flow in every step")
        return out

    def _surface(self, row: dict[str, Any]) -> dict[str, Any]:
        item, construction = row["item"], self.by_name["Construction"].get(row["construction"])
        names = [f for f in construction.fields[1:] if f] if construction else []
        layers = [self.layer(n, i, len(names)) for i, n in enumerate(names, 1)]
        method = row["chain"][0]
        have = [x for x in self.engine["surfaces"].items() if x[0] == row["name"].upper()] if self.engine and self.engine.get("surfaces") else []
        engine = have[0][1].get("method") if have else None
        missing = self._missing(method["value"], layers, row["construction"])
        by_rule = None if missing else method["value"]
        known = [x["storage_kj_m2k"] for x in layers if x.get("storage_kj_m2k") is not None]
        return {"name": row["name"], "class": row["class"], "zone": row["zone"], "boundary": row["boundary"], "construction": construction.get(0) if construction else row["construction"] or None, "layers": layers,
                "storage_kj_m2k": round(sum(known), 1) if layers and len(known) == len(layers) else None, "heat_source": _proof(self.sources[row["construction"]]) if row["construction"] in self.sources else None,
                "conduction": {"declared": method["value"] if method["proof"]["line"] else None, "from": method["from"], "valid": not missing, "missing": missing, "effective": engine or by_rule, "basis": "engine" if engine else "rule",
                               **({"agrees": engine == method["value"]} if engine else {}), "chain": row["chain"], "unknown": [] if engine or by_rule else ["EnergyPlus stops or crashes without this data, so no method is effective"]},
                "inside_convection": self._convection("inside", row["name"], row["zone"], row["boundary"]), "outside_convection": self._convection("outside", row["name"], row["zone"], row["boundary"]),
                "proof": [_proof(item), _proof(construction, missing="Construction", note="" if construction else "the construction is not defined as layers")]}

    def _missing(self, method: str, layers: list[dict[str, Any]], construction: str) -> list[str]:
        out = []
        if not layers:
            return out
        if method == EMPD and layers[-1]["name"].casefold() not in self.by_name["MaterialProperty:MoisturePenetrationDepth:Settings"]:
            out.append(f"MaterialProperty:MoisturePenetrationDepth:Settings for the inner layer {layers[-1]['name']}")
        if method == HAMT:
            for part in HAMT_PARTS:
                have = self.r.named(f"MaterialProperty:HeatAndMoistureTransfer:{part}")
                lack = [x["name"] for x in layers if x["name"].casefold() not in have]
                if lack:
                    out.append(f"MaterialProperty:HeatAndMoistureTransfer:{part} for {', '.join(lack)}")
        return out

    # --- zones ---------------------------------------------------------------------------------
    def zone_nodes(self, zone: str) -> dict[str, Any]:
        c = next((i for i in self.m.all("ZoneHVAC:EquipmentConnections") if i.get(0).casefold() == zone.casefold()), None)
        if c is None:
            return {"supply": [], "return": [], "air": None, "proof": None}
        many = lambda v: self.nodes.get(v.casefold(), [v]) if v else []
        return {"supply": many(c.get(2)), "return": many(c.get(5)), "air": c.get(4) or None, "proof": _proof(c)}

    def terminals(self, zone: str) -> list[idf.Item]:
        """VAV terminals whose outlet is a supply node of this zone, directly or through an air distribution unit."""
        supply = {n.casefold() for n in self.zone_nodes(zone)["supply"]}
        units = {(i.get(2).casefold(), i.get(3).casefold()) for i in self.m.all("ZoneHVAC:AirDistributionUnit") if i.get(1).casefold() in supply}
        return [i for i in self.m.all(*VAV) if (i.kind.casefold(), i.get(0).casefold()) in units]

    def room_air(self, zone: str) -> dict[str, Any]:
        item = next((i for i in self.m.all("RoomAirModelType") if i.get(1).casefold() == zone.casefold()), None)
        kinds = {x["model"].casefold(): x for x in physics.catalog()["room_air_models"]}
        named = (item.get(2) or "Mixing") if item else "Mixing"
        kind = kinds.get(named.casefold())
        wrong = [f["message"] for f in self.findings if f["section"] == "room_air" and f["severity"] == "error" and f["message"].casefold().startswith(f"zone {zone} uses ".casefold())]
        if kind is None:
            wrong.append(f"{named} is no room air model of {REFERENCE}")
        seen = (self.engine or {}).get("room_air", {}).get(zone.upper())
        seen = REPORTED.get(seen.casefold(), seen) if seen else None
        settings = kind["settings_object"] if kind else None
        own = next((i for i in self.m.all(settings) if zone.casefold() in (i.get(0).casefold(), i.get(1).casefold())), None) if settings else None
        height = None
        if own and settings in THERMOSTAT_HEIGHT:
            field, default = THERMOSTAT_HEIGHT[settings]
            height = _number(own.get(field)) if own.get(field).strip() else default
        return {"declared": named if item else None, "from": "zone" if item else "default", "valid": not wrong, "missing": wrong, "effective": seen or (None if wrong else kind["model"]), "basis": "engine" if seen else "rule",
                "layers": kind["temperatures"] if kind and not wrong else [], "thermostat_height_m": height, "unknown": ["no room air model is effective: EnergyPlus refuses this model"] if wrong and not seen else [],
                "proof": [_proof(item, missing="RoomAirModelType"), *([_proof(own)] if own else [])], "source": kind["source"] if kind else None}

    def windows(self, zone: str) -> list[dict[str, Any]]:
        walls = {s["name"].casefold(): s for s in self.surfaces if s["zone"].casefold() == zone.casefold()}
        out = []
        for i in self.m.all("FenestrationSurface:Detailed", "Window", "GlazedDoor", "Window:Interzone", "GlazedDoor:Interzone"):
            at = 3 if i.kind.casefold() == "fenestrationsurface:detailed" else 2
            if (at == 3 and i.get(1).casefold() not in ("window", "glassdoor")) or i.get(at).casefold() not in walls:
                continue
            wall = walls[i.get(at).casefold()]
            seen = (self.engine or {}).get("surfaces", {}).get(i.get(0).upper(), {})
            out.append({"name": i.get(0), "surface": wall["name"], "exterior": wall["boundary"] == "outdoors" and not i.kind.casefold().endswith(":interzone"), "construction": i.get(at - 1), "inside_convection": self._convection("inside", i.get(0), zone, wall["boundary"]),
                        "conduction": seen.get("method") or "own model for glass; the conduction choices do not apply", "proof": [_proof(i)]})
        return out

    def zone(self, z: idf.Item) -> dict[str, Any]:
        name, key = z.get(0), z.get(0).casefold()
        mine = [s for s in self.surfaces if s["zone"].casefold() == key]
        leaks, vents, mixes = (self.r.per_zone(k).get(key, []) for k in (physics.INFILTRATION, physics.VENTILATION, physics.MIXING))
        network = self.r.airflow_network()
        only_fan = network and self.r.value("afn").casefold() == physics.FAN_ONLY
        factor = next((i for i in self.m.all("ZoneCapacitanceMultiplier:ResearchSpecial") if not i.get(1) or key in (zone.casefold() for _, zone in self.r.places(i.get(1)))), None)
        nodes, room = self.zone_nodes(name), self.room_air(name)
        seen = (self.engine or {}).get("zone_air")
        air = self.m.one("ZoneAirHeatBalanceAlgorithm")
        return {"zone": name, "proof": [_proof(z)], "room_air": room,
                "zone_air": {"declared": air.get(0) or None if air else None, "from": "building" if air and air.get(0) else "default", "effective": seen or self.r.value("zone_air"), "basis": "engine" if seen else "rule",
                             "capacitance_multiplier": _number(factor.get(2)) if factor else 1.0, "proof": [_proof(air, missing="ZoneAirHeatBalanceAlgorithm"), *([_proof(factor)] if factor else [])]},
                "surfaces": mine, "windows": self.windows(name),
                "airflow": {"infiltration": leaks, "ventilation": vents, "mixing": mixes, "network": network,
                            "effective": "network while the fan runs, simple objects while it is off" if only_fan else "network; the simple objects are not simulated" if network else "simple objects, added together" if leaks or vents or mixes else "no outdoor air except from the HVAC system",
                            "unknown": [] if leaks or network else ["the text gives no leakage for this zone; a blower door test would"]},
                "hvac": {"supply_nodes": nodes["supply"], "return_nodes": nodes["return"], "vav_terminals": [i.get(0) for i in self.terminals(name)], "radiant": [i.get(0) for i in self.radiant() if self.radiant_zone(i).casefold() == key], "proof": [nodes["proof"]] if nodes["proof"] else []},
                "sensors": self.sensors(name, room, nodes, mine)}

    # --- sensors -------------------------------------------------------------------------------
    def sensors(self, zone: str, room: Mapping[str, Any], nodes: Mapping[str, Any], surfaces: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [self.sensor(zone, where, {}, room, nodes, surfaces) for where in ("wall", "pole", "supply duct", "return duct", "surface")]

    def sensor(self, zone: str, where: str, told: Mapping[str, Any], room: Mapping[str, Any] | None = None, nodes: Mapping[str, Any] | None = None, surfaces: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """Which simulated value stands for a sensor, and what is not known. told: the facts of SENSOR_FACTS that the caller has."""
        room = room or self.room_air(zone)
        nodes = nodes or self.zone_nodes(zone)
        need = {"wall": ("point", "height_m", "time_constant_s", "delay_s", "radiation"), "pole": ("point", "height_m", "time_constant_s", "delay_s", "radiation"),
                "surface": ("point", "surface", "time_constant_s", "delay_s", "radiation")}.get(where, ("point", "node", "mixing", "time_constant_s", "delay_s"))
        height = _number(str(told.get("height_m") if told.get("height_m") is not None else ""))
        told = {**told, "height_m": height if height is not None and height >= 0 else None}
        missing = [k for k in need if told.get(k) in (None, "")]
        out: dict[str, Any] = {"location": where, "variable": None, "key": None, "comparable": "unknown", "why": "", "missing": missing, "errors_to_expect": [], "source": f"{REFERENCE}, eplusout.rdd and room air models",
                               "selection": _selection("unknown", told.get("height_m"))}
        if where in ("wall", "pole"):
            if not room["valid"] and room["basis"] != "engine":
                return {**out, "why": f"zone {zone} has no working room air model: {'; '.join(room['missing'])}. No simulated temperature stands for a sensor here."}
            kind, height = room["effective"], told.get("height_m")
            out["errors_to_expect"] = (["the wall is warmer or colder than the air, so a wall sensor reads between the two"] if where == "wall" else []) + ["sun, lamps and equipment near the sensor", "response and delay of the sensor"]
            if kind == "Mixing":
                out |= {"variable": "Zone Mean Air Temperature", "key": zone, "comparable": "with corrections" if not missing else "unknown",
                        "why": "This zone has one temperature for all its air. It does not depend on height, so a difference between heights can not be seen in the simulation."}
            elif kind in LAYERED:
                fixed = room["thermostat_height_m"]
                layers = {layer: _output(SUBZONE[layer], zone, layer) for layer in (("floor", "occupied", "mixed") if kind == LAYERED[0] else ("occupied", "mixed"))}
                if height is None:
                    out |= {"why": "This zone has layers. Without the height of the sensor it is not known which layer it is in.", "selection": _selection("unknown", candidates=layers.values())}
                elif fixed is not None and abs(height - fixed) <= 0.05 + 1e-9:
                    out |= {"variable": "Room Air Zone Thermostat Temperature", "key": zone, "why": f"The model has its control point at {fixed} m, the height of the sensor."}
                elif height <= FLOOR_TOP and "floor" in layers:
                    out |= {"variable": SUBZONE["floor"], "key": zone, "why": f"The lowest {FLOOR_TOP} m are a layer of their own."}
                else:
                    rows = [{**layers[layer], "use_when": {"signal": BORDER, "operator": operator, "value": height}} for layer, operator in (("occupied", ">"), ("mixed", "<"))]
                    mixed = {**layers["mixed"], "signal": MIXED, "operator": "==", "value": 1, "otherwise": 0}
                    out |= {"selection": _selection("by_transition_height", height, rows, [{"variable": BORDER, "key": zone, "unit": "m"}, {"variable": MIXED, "key": zone, "unit": ""}], mixed),
                            "why": f"The border between the layers moves. Compare {height} m with {BORDER} in every step, as `selection` says."}
                out["errors_to_expect"].append("the model has one temperature per layer, so a sensor near a border can read in between")
                out["comparable"] = "with corrections" if (out["variable"] or out["selection"]["kind"] == "by_transition_height") and not missing else "unknown"
            elif kind == "OneNodeDisplacementVentilation":
                at = [(i.get(0), _number(i.get(3))) for i in self.m.all("RoomAir:Node") if i.get(2).casefold() == zone.casefold() and i.get(1).casefold() in ("control", "mundtroom") and _number(i.get(3)) is not None]
                best = min(at, key=lambda n: abs(n[1] - height)) if at and height is not None else None
                out |= {"variable": "Room Air Node Air Temperature" if best else None, "key": best[0] if best else None, "comparable": "with corrections" if best and not missing else "unknown",
                        "why": f"The nearest node of the model is at {best[1]} m." if best else "The model has nodes at several heights. Give the height of the sensor."}
            elif kind == "AirflowNetwork":
                out |= {"variable": "RoomAirflowNetwork Node Temperature", "why": "The zone is a network of nodes. Which of them holds the sensor is not in the text."}
            elif kind == "CrossVentilation":
                regions = [_output(f"Room Air Zone {name} Region Temperature", zone, name.lower()) for name in ("Jet", "Recirculation")]
                out |= {"why": "The text does not say in which region the sensor hangs, and the height is not modelled.", "selection": _selection("unknown", height, regions)}
            else:
                out |= {"why": "The temperature pattern is given and does not react to conditions, so it can not explain a sensor."}
        elif where in ("supply duct", "return duct"):
            names = nodes["supply" if where.startswith("supply") else "return"]
            node = told.get("node")
            hit = next((n for n in names if node and n.casefold() == node.casefold()), None)
            out |= {"variable": "System Node Temperature", "key": hit or (names[0] if len(names) == 1 else None), "errors_to_expect": ["air in a duct is not mixed after a coil", "heat gain between node and sensor", "no meaning without air flow"],
                    "why": f"nodes of this zone: {', '.join(names)}" if names else f"zone {zone} has no {where} node in the model"}
            if not names or (node and not hit):
                out |= {"variable": None, "key": None, "why": out["why"] if not names else f"{node} is no {where} node of zone {zone}; it has {', '.join(names)}"}
            out["comparable"] = "with corrections, while air flows" if out["key"] and not missing else "unknown"
        else:
            name = told.get("surface")
            mine = surfaces if surfaces is not None else [s for s in self.surfaces if s["zone"].casefold() == zone.casefold()]
            hit = next((s for s in mine if name and s["name"].casefold() == name.casefold()), None)
            out |= {"variable": "Surface Inside Face Temperature" if hit or not name else None, "key": hit["name"] if hit else None, "errors_to_expect": ["a contact sensor also feels the air", "one point of a wall that EnergyPlus treats as uniform"],
                    "why": "The mean temperature of the whole inside face." if hit or not name else f"zone {zone} has no surface {name}"}
            out["comparable"] = "with corrections" if hit and not missing else "unknown"
        if out["variable"] and out["key"]:
            out["selection"] = _selection("fixed", told.get("height_m"), [_output(out["variable"], out["key"])])
        return out

    # --- radiant -------------------------------------------------------------------------------
    def radiant(self) -> list[idf.Item]:
        return list(self.m.all(*RADIANT))

    @staticmethod
    def radiant_zone(i: idf.Item) -> str:
        return i.get(3 if i.kind.casefold().endswith(("variableflow", "constantflow")) else 2)

    def radiant_surfaces(self, i: idf.Item) -> list[str]:
        name = i.get(4 if i.kind.casefold().endswith(("variableflow", "constantflow")) else 3)
        for group in self.m.all("ZoneHVAC:LowTemperatureRadiant:SurfaceGroup", "ZoneHVAC:VentilatedSlab:SlabGroup"):
            if group.get(0).casefold() == name.casefold():
                names = {s["name"].casefold() for s in self.surfaces}
                return [f for f in group.fields[1:] if f.casefold() in names]
        return [name] if name else []


# --- experiments ---------------------------------------------------------------------------------
def study_steps(r: Reading) -> int:
    """Zone steps per hour of a study: the declared number, rounded by EnergyPlus to a divisor of 60, and raised to 20 for finite differences."""
    n = max(s for s in STEPS if s <= r.steps())
    return FINE if CONDFD in r.methods() and n < FINE else n


def experiments(b: Building, text: str) -> list[dict[str, Any]]:
    """Comparisons that this model can really run, as bodies for POST /api/experiments. The first case is the reference."""
    r, now = b.r, study_steps(b.r)
    special = r.methods() & {CONDFD, HAMT}
    least = FINE if special else 4
    out: list[dict[str, Any]] = []

    def add(key: str, question: str, cases: list[tuple[str, list[dict[str, Any]]]], watch: str, note: str = "", steps: Iterable[int] | None = None) -> None:
        rows, dropped = [], []
        for name, changes in cases:
            try:
                bad = [f["message"] for f in physics.preview(text, changes)["findings"] if f["severity"] == "error"]
            except ValueError as exc:
                bad = [str(exc)]
            (dropped.append({"name": name, "why": bad[0]}) if bad else rows.append({"name": name, "changes": changes}))
        ready = len(rows) > 1 and bool(cases) and rows[0]["name"] == cases[0][0]
        out.append({"id": key, "question": question, "purpose": "solver sensitivity, not a calibration", "runnable": ready, "refused": dropped, "watch": watch, "note": note,
                    "cost": {"zone_steps_compared_with_reference": [round(s / now, 2) for s in steps] if steps else [1.0] * len(rows), "measured": "runtime_s and ms_per_simulated_minute of every case are in the result"},
                    "body": {"title": key, "start": [7, 1], "days": 7, "cases": rows} if ready else None})

    step = lambda n: {"id": "timestep", "value": n}
    finer = [s for s in STEPS if s > now]
    coarser = [s for s in STEPS if least <= s < now]
    picks = ([next((s for s in finer if s >= 2 * now), finer[-1])] if finer else []) + ([max((s for s in coarser if s <= now / 2), default=coarser[-1])] if coarser else [])
    add("timestep", "Does the length of the zone step matter?", [(f"{now} per hour", [step(now)] if now != r.steps() else []), *((f"{s} per hour", [step(s)]) for s in picks)], "zone temperature, peak load, number of starts",
        ("60 per hour is the shortest zone step of EnergyPlus, so there is no finer case. The comparison with a coarser one shows how much the step matters; it can not prove that 60 is enough." if now == 60 else "EnergyPlus accepts only divisors of 60.")
        + (f" {' and '.join(sorted(special))} need at least {FINE}, so nothing coarser is offered." if special else ""), [now, *picks])
    if special == {CONDFD}:
        add("node_distance", "Does the distance of the nodes in the wall matter?", [("as it is", []), ("half the distance", [{"id": "condfd_space", "value": float(r.value("condfd_space")) / 2}])], "surface temperature, time at the melting temperature", "Half the distance needs about twice as many nodes.")
    base = [step(max(now, FINE))] if now < FINE else []
    if not special:
        changing = r.named(*CHANGING) & r.used
        add("conduction", "Does the wall need another method?", [("transfer functions", base), ("finite differences", [*base, {"id": "conduction", "value": CONDFD}])], "inside surface temperature, peak load",
            f"Both cases use {max(now, FINE)} steps, so that only the method differs." + ("" if changing else " No material here changes with temperature, so both should agree; a large difference means a numerical problem."), [max(now, FINE)] * 2)
    here = r.value("inside_convection")
    other = "TARP" if here.casefold() == "adaptiveconvectionalgorithm" else "AdaptiveConvectionAlgorithm"
    add("inside_convection", "Does the air movement at inside surfaces matter?", [("as it is", []), (other, [{"id": "inside_convection", "value": other}]), *([("CeilingDiffuser", [{"id": "inside_convection", "value": "CeilingDiffuser"}])] if any(b.zone_nodes(z)["supply"] for z in r.zones) and here.casefold() != "ceilingdiffuser" else [])],
        "inside surface temperature, peak load, zone temperature after setback", "A zone or surface with its own choice keeps it.")
    out_now = r.value("outside_convection")
    out_other = "TARP" if out_now.casefold() == "doe-2" else "DOE-2"
    add("outside_convection", "Does wind at the outside matter?", [("as it is", []), (out_other, [{"id": "outside_convection", "value": out_other}])], "outside surface temperature, load at night", "Useful with bad insulation or much glass.")
    air = r.value("zone_air")
    add("zone_air", "Does the way the zone air is integrated matter?", [("as it is", []), *((a, [{"id": "zone_air", "value": a}]) for a in ("ThirdOrderBackwardDifference", "AnalyticalSolution", "EulerMethod") if a.casefold() != air.casefold())], "zone temperature within minutes after a switch",
        "The analytical solution is exact only for loads that are constant within a step.")
    sun = r.value("solar")
    sun_other = "FullInteriorAndExterior" if sun.casefold() != "fullinteriorandexterior" else "FullExterior"
    add("solar", "Does it matter which inside surface the sun hits?", [("as it is", []), (sun_other, [{"id": "solar", "value": sun_other}])], "floor temperature, peak cooling load", "Needs closed, convex zones; read the log for zones that are not.")
    return out


# --- questions -----------------------------------------------------------------------------------
def _case(s: Mapping[str, Any], layer: Mapping[str, Any] | None = None) -> dict[str, Any]:
    return {"zone": s["zone"], "surface": s["name"], "construction": s["construction"], "layer": layer["name"] if layer else None, "method": s["conduction"]["effective"], "method_basis": s["conduction"]["basis"], "from": s["conduction"]["from"],
            "inside_convection": s["inside_convection"]["effective"], "outside_convection": s["outside_convection"]["effective"], "proof": [*s["proof"], *(layer["proof"] if layer else []), s["conduction"]["chain"][0]["proof"]]}


def questions(b: Building) -> list[dict[str, Any]]:
    """Six kinds of building that are often modelled wrongly. applies: true, false, or None when the text can not tell."""
    r, out = b.r, []

    def add(key: str, question: str, applies: bool | None, answer: str, **more: Any) -> None:
        row = {"id": key, "question": question, "applies": applies, "answer": answer, "affected": [], "valid": None, "missing": [], "refusal": None, "alternatives": [], "measurements": [], "limits": [], "experiments": [], "cost": "", "uncertainty": "", "source": ""}
        row.update(more)
        row["valid"] = None if applies is not True else not row["missing"]
        out.append(row)

    # 1. heavy walls
    heavy = [s for s in b.surfaces if (s["storage_kj_m2k"] or 0) >= HEAVY]
    unknown = [s["name"] for s in b.surfaces if s["storage_kj_m2k"] is None]
    if heavy:
        shallow = sorted({x["name"] for s in heavy for x in s["layers"] if x.get("daily_depth_m") and x["thickness_m"] > x["daily_depth_m"]})
        add("high_mass", "Which walls store enough heat to shift the load, and is their method right?", True,
            f"{len(heavy)} surface{' stores' if len(heavy) == 1 else 's store'} {HEAVY:g} kJ/(m² K) or more. Conduction transfer functions are right for {'it' if len(heavy) == 1 else 'them'} as long as no property changes with temperature."
            + (f" In {', '.join(shallow[:4])} a daily wave does not reach through the layer, so only a part of the mass takes part in a day." if shallow else ""),
            affected=[_case(s, max(s["layers"], key=lambda x: x.get("storage_kj_m2k") or 0)) for s in heavy], missing=[m for s in heavy for m in s["conduction"]["missing"]], limits=[LIMITS["ctf"]], experiments=["timestep", "conduction", "inside_convection"],
            alternatives=["furniture and inner walls store heat as well and may be missing (InternalMass)", "a wrong inside coefficient looks like wrong mass"], measurements=["inside surface temperature of the wall during a setback", "heat flux plate at the inside face for a week"],
            cost="Finite differences need 20 or more steps per hour and are several times slower.", uncertainty="Density and moisture of real concrete or brick differ by 10 to 20 %; measure or give a range.", source="Engineering Reference, conduction through walls; schema 26.1, HeatBalanceAlgorithm")
    else:
        add("high_mass", "Which walls store enough heat to shift the load, and is their method right?", None if unknown else False,
            f"No surface with known layers stores {HEAVY:g} kJ/(m² K). " + (f"The storage of {len(unknown)} surfaces can not be read from the text: {', '.join(unknown[:4])}." if unknown else "The zone follows the air and thin layers."))
    # 2. phase change
    phase = [k for k in CHANGING[:2]]
    melting = [(s, x) for s in b.surfaces for x in s["layers"] if any(k in phase for k in x["special"])]
    defined = [i for k in phase for i in b.by_name[k].values()]
    if melting:
        bad = [(s, x) for s, x in melting if s["conduction"]["effective"] != CONDFD]
        gaps = [f"ConductionFiniteDifference for {s['name']} (now {s['conduction']['effective'] or s['conduction']['declared']}, from {s['conduction']['from']}); without it {x['name']} is a normal material" for s, x in bad]
        for i in defined:
            if i.kind == phase[0]:
                pairs = [(_number(i.get(k)), _number(i.get(k + 1))) for k in range(2, len(i.fields) - 1, 2)]
                if len(pairs) < 2 or any(None in p for p in pairs) or any(b2[0] <= a[0] or b2[1] < a[1] for a, b2 in zip(pairs, pairs[1:])):
                    gaps.append(f"a rising temperature and enthalpy curve for {i.get(0)} (line {i.line})")
        both = {x["name"] for _, x in melting if set(phase) <= set(x["special"])}
        gaps += [f"one kind of phase-change data for {n}; it has both a curve and hysteresis" for n in sorted(both)]
        add("phase_change", "Do the phase-change layers really melt in this simulation?", True, ("Yes: every surface with such a layer uses finite differences." if not gaps else "Not everywhere: " + "; ".join(gaps) + "."), affected=[_case(s, x) for s, x in melting], missing=gaps,
            limits=[LIMITS["condfd"]], experiments=["timestep", "node_distance", "inside_convection"], alternatives=["the layer never crosses its melting temperature, so it has no effect", "melting and freezing at different temperatures need PhaseChangeHysteresis"],
            measurements=["temperature on both sides of the layer through one melting and freezing day", "enthalpy curve from the producer at slow heating and cooling"], cost="20 or more steps per hour, plus the nodes in each layer.",
            uncertainty="Enthalpy curves depend on the heating rate of the laboratory test.", source="Input Output Reference 26.1, sections 1.9.8 to 1.9.10")
    else:
        add("phase_change", "Do the phase-change layers really melt in this simulation?", False, "No surface has a layer with phase-change data." + (f" {', '.join(i.get(0) for i in defined)} has data and is in no surface." if defined else ""),
            refusal="A product name or a melting temperature is not enough. Give temperature and enthalpy pairs, or the data for hysteresis, then the layer can be simulated.")
    # 3. radiant floors and ceilings
    units = b.radiant()
    if units:
        rows, gaps = [], []
        by_name = {s["name"].casefold(): s for s in b.surfaces}
        for u in units:
            names = b.radiant_surfaces(u)
            if not names:
                gaps.append(f"a surface for {u.get(0)}")
            for n in names:
                s = by_name.get(n.casefold())
                if s is None:
                    gaps.append(f"the surface {n} of {u.get(0)}")
                    continue
                at = int(_number(b.sources[s["construction"].casefold()].get(2)) or 0) if s["heat_source"] else 0
                rows.append({**_case(s, s["layers"][at - 1] if 0 < at <= len(s["layers"]) else None), "unit": u.get(0), "source_after_layer": at or None, "proof": [_proof(u), *([s["heat_source"]] if s["heat_source"] else []), *s["proof"]]})
                if not s["heat_source"]:
                    gaps.append(f"ConstructionProperty:InternalHeatSource for {s['construction']}")
                if s["conduction"]["effective"] not in (CTF, CONDFD):
                    gaps.append(f"a method that was seen to work with a heat source for {s['name']}: transfer functions or finite differences")
        add("radiant_slab", "Where does the heated or cooled floor put its heat, and what does a thermostat feel?", True,
            ("The heat enters inside the construction, after the named layer. " if not gaps else "Not complete: " + "; ".join(gaps) + ". ") + "Air temperature alone does not describe comfort here; use Zone Operative Temperature and the surface temperature.", affected=rows, missing=gaps,
            limits=["One temperature for the whole slab face. Pipe spacing counts only in two dimensions with ConstructionProperty:InternalHeatSource."], experiments=["inside_convection", "timestep", "zone_air"],
            alternatives=["the slab answers hours late, which looks like a control fault", "floor covering that is not in the model"], measurements=["water supply and return temperature with flow", "floor surface temperature at a pipe and between pipes", "globe temperature in the room"],
            cost="Transfer functions with a source cost little; finite differences need 20 or more steps per hour.", uncertainty="The coefficient at a heated floor or chilled ceiling differs much between correlations; run inside_convection.", source="Input Output Reference 26.1, ConstructionProperty:InternalHeatSource and ZoneHVAC:LowTemperatureRadiant")
    else:
        add("radiant_slab", "Where does the heated or cooled floor put its heat, and what does a thermostat feel?", False, "The model has no low temperature radiant unit and no ventilated slab.",
            refusal="To add one, the position of the pipes in the layers, their spacing and length, and water flow and temperature are needed.")
    # 4. air from above in rooms with much glass
    glass = [(z, b.terminals(z), [w for w in b.windows(z) if w["exterior"]]) for z in r.zones]
    both = [(z, t, w) for z, t, w in glass if t and w]
    if both:
        rows = []
        for z, terminals, panes in both:
            rows += [{"zone": z, "surface": w["name"], "construction": w["construction"], "layer": None, "method": w["conduction"], "inside_convection": w["inside_convection"]["effective"], "from": w["inside_convection"]["from"], "room_air": b.room_air(z)["effective"],
                      "terminals": [t.get(0) for t in terminals], "proof": [*w["proof"], *(_proof(t) for t in terminals)]} for w in panes]
        add("overhead_vav", "Can this model show cold or hot glass beside a VAV supply?", True,
            "Partly. The glass has its own temperature and load. The air of a mixing zone is one temperature, so a cold draft at the glass or supply air that leaves without mixing does not appear.", affected=rows,
            limits=[LIMITS["mixing"], "TARP does not know the supply air. CeilingDiffuser depends on the air changes and is meant for a ceiling supply with the fan on."], experiments=["inside_convection", "solar", "timestep"],
            alternatives=["warm supply air at the ceiling that short-circuits to the return", "sun on the sensor", "too little air at minimum flow"], measurements=["whether the supply is at the ceiling, at the floor or at the wall: the text does not say it", "air temperature at 0.1, 1.1 and 1.7 m near the glass and in the core",
                          "supply air temperature and flow of the terminal", "inside glass temperature"], cost="No extra cost for convection choices. FullInteriorAndExterior takes a little longer.",
            uncertainty="The position of the diffusers is unknown, so CeilingDiffuser can not be called right or wrong from the text.", source="Input Output Reference 26.1, sections 1.5.5 and 1.10.3")
    else:
        why = "no VAV terminal" if not any(t for _, t, _ in glass) else "no zone that has both a VAV terminal and an outside window"
        add("overhead_vav", "Can this model show cold or hot glass beside a VAV supply?", False, f"The model has {why}.")
    # 5. moisture in walls
    moist = [s for s in b.surfaces if s["conduction"]["chain"][0]["value"] in (EMPD, HAMT)]
    if moist:
        gaps = [f"{s['name']}: {m}" for s in moist for m in s["conduction"]["missing"]]
        kinds = sorted({s["conduction"]["chain"][0]["value"] for s in moist})
        add("moisture", "Do walls and furniture take up moisture in this simulation?", True, (f"Yes, in {len(moist)} surfaces." if not gaps else "It can not be simulated yet. Missing: " + "; ".join(gaps[:6]) + "."), affected=[_case(s, s["layers"][-1] if s["layers"] else None) for s in moist], missing=gaps,
            limits=[LIMITS["empd" if k == EMPD else "hamt"] for k in kinds], experiments=["timestep"], alternatives=["people, infiltration and the coil change humidity more than walls do", "a coil that dries only while it runs"],
            measurements=["relative humidity of zone and supply air each minute", "infiltration by a blower door test", "sorption data of the inner layer"], cost="EMPD costs little more than transfer functions. HAMT needs 20 or more steps per hour and is slow.",
            uncertainty="Sorption data of the same material differ much between products.", source="Input Output Reference 26.1, sections 1.9.7 and 1.9.12",
            refusal="Values of another material are not filled in." if gaps else None)
    else:
        add("moisture", "Do walls and furniture take up moisture in this simulation?", False, "No. No surface has a method for moisture, so only the air stores it." + (" A capacitance multiplier stands for the rest." if any((_number(i.get(3)) or 1.0) != 1.0 for i in r.m.all("ZoneCapacitanceMultiplier:ResearchSpecial")) else ""),
            refusal="To add it, give penetration depth and sorption data of the inner layers (EMPD), or all six property objects of every layer (HAMT).")
    # 6. rooms with different air models
    rooms = [(z, b.room_air(z)) for z in r.zones]
    layered = [(z, a) for z, a in rooms if (a["declared"] or "Mixing").casefold() != "mixing"]
    if layered:
        gaps = [m for _, a in layered for m in a["missing"]]
        add("room_air", "In which zones does height matter?", True, "; ".join(f"{z}: {a['effective'] or 'nothing works yet'}" + ("" if a["valid"] else f" (declared {a['declared']})") for z, a in rooms) + ". An answer for one zone does not hold for another.",
            affected=[{"zone": z, "surface": None, "construction": None, "layer": None, "room_air": a["effective"], "declared": a["declared"], "from": a["from"], "proof": a["proof"]} for z, a in rooms], missing=gaps, limits=[LIMITS["mixing"], "A layer model fits one kind of air supply and fails for others."],
            experiments=["inside_convection", "timestep"], alternatives=["the supply mixes the room after all, for example in heating"], measurements=["air temperature at 0.1, 0.6, 1.1, 1.7 m and at the return in each such zone"],
            cost="Little.", uncertainty="Plume and diffuser data are inputs, and the layers follow them.", source="Input Output Reference 26.1, section 1.13", refusal="No layer temperature is given for a zone whose settings are missing." if gaps else None)
    else:
        add("room_air", "In which zones does height matter?", False, "In none of them: every zone uses one mean air temperature.", affected=[{"zone": z, "surface": None, "construction": None, "layer": None, "room_air": a["effective"], "declared": a["declared"], "from": a["from"], "proof": a["proof"]} for z, a in rooms],
            refusal="Height can not be simulated without a RoomAirModelType and its settings.")
    return out


def solver(b: Building) -> dict[str, Any]:
    r, n = b.r, study_steps(b.r)
    limits = b.m.one("ConvergenceLimits")
    return {"zone_steps_per_hour": {"declared": r.steps() if b.m.one("Timestep") else None, "study": n, "live": 60, "allowed": list(STEPS), "finer_than_study": [s for s in STEPS if s > n], "proof": [_proof(b.m.one("Timestep"), missing="Timestep")],
                                    "note": "HAMT keeps a shorter request and logs a severe error." if HAMT in r.methods() and r.steps() < FINE else "EnergyPlus raises it to 20 for finite differences." if n != r.steps() and CONDFD in r.methods() else ""},
            "hvac_step": {"declared_minimum_minutes": _number(limits.get(0)) if limits else None, "live": "one minute, the same as the zone step", "study": "variable: EnergyPlus divides a zone step while equipment changes, down to the minimum",
                          "note": "This is not the interval at which values are reported.", "proof": [_proof(limits, missing="ConvergenceLimits")]},
            "observation_interval": "step_seconds of a run, 60 s or more. It reads the simulation and does not change it.",
            "conduction": {"building": r.value("conduction"), "in_use": sorted(r.methods())}, "zone_air": r.value("zone_air"), "warmup": {"most_days": r.value("max_warmup"), "least_days": r.value("min_warmup"), "load_tolerance": r.value("load_tol"), "temperature_tolerance": r.value("temp_tol")},
            "weather": {"sky_temperature": r.value("sky_temp"), "note": "GET /api/model/physics lists every weather input and whether it can be replaced while a run goes on"},
            "never": "Do not choose a solver or a step because it fits measured data better. Fit parameters first with /api/calibration/identifiability, at fixed numerics."}


def answers(text: str, sch: Any = None, engine: Mapping[str, Any] | None = None, zone: str | None = None) -> dict[str, Any]:
    """engine: what EnergyPlus reported in the stored check of exactly this model, weather and build."""
    b = Building(text, sch, engine)
    chosen = [z for z in b.m.all("Zone") if zone is None or z.get(0).casefold() == zone.casefold()]
    if zone is not None and not chosen:
        raise KeyError(f"there is no zone {zone}; the model has {', '.join(b.r.zones)}")
    asked = questions(b)
    if zone is not None:
        for q in asked:
            q["affected"] = [a for a in q["affected"] if a["zone"].casefold() == zone.casefold()]
    return {"schema": FORMAT, "reference": REFERENCE, "engine_evidence": bool(engine), "how_to_read": {"declared": "what the text says; null: nothing", "valid": "the needed companion data is there", "effective": "what EnergyPlus uses; null: nothing, or the model does not run",
            "basis": "engine: EnergyPlus reported it in a check of exactly this model. rule: predicted from the text", "unknown": "neither can tell"}, "zones": [b.zone(z) for z in chosen], "questions": asked, "solver": solver(b), "experiments": experiments(b, text),
            "sensor_facts": SENSOR_FACTS, "findings": b.findings}


def sensor(text: str, zone: str, where: str, told: Mapping[str, Any], sch: Any = None, engine: Mapping[str, Any] | None = None) -> dict[str, Any]:
    b = Building(text, sch, engine)
    name = next((z for z in b.r.zones if z.casefold() == zone.casefold()), None)
    if name is None:
        raise KeyError(f"there is no zone {zone}; the model has {', '.join(b.r.zones)}")
    return {"zone": name, **b.sensor(name, where, told), "told": {k: v for k, v in told.items() if v is not None}, "sensor_facts": SENSOR_FACTS}
