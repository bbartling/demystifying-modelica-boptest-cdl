"""Physics settings of a model: what is set, what counts, what does not fit together, and how to try something else.

The knowledge is data/physics_catalog.json. This module reads a model with it, writes changed copies and never touches the active one.
"""
from __future__ import annotations

import difflib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping

from . import idf, model

CATALOG = Path(__file__).resolve().parents[1] / "data" / "physics_catalog.json"
CTF, EMPD, CONDFD, HAMT = "ConductionTransferFunction", "MoisturePenetrationDepthConductionTransferFunction", "ConductionFiniteDifference", "CombinedHeatAndMoistureFiniteElement"
FINE = 20  # zone timesteps per hour that CondFD and HAMT need
HAMT_PARTS = ("Settings", "SorptionIsotherm", "Suction", "Redistribution", "Diffusion", "ThermalConductivity")
OVERRIDES = ("SurfaceProperty:HeatTransferAlgorithm", "SurfaceProperty:HeatTransferAlgorithm:MultipleSurface", "SurfaceProperty:HeatTransferAlgorithm:SurfaceList",
             "SurfaceProperty:HeatTransferAlgorithm:Construction")
INFILTRATION = ("ZoneInfiltration:DesignFlowRate", "ZoneInfiltration:EffectiveLeakageArea", "ZoneInfiltration:FlowCoefficient")
VENTILATION = ("ZoneVentilation:DesignFlowRate", "ZoneVentilation:WindandStackOpenArea")
CHANGING = ("MaterialProperty:PhaseChange", "MaterialProperty:PhaseChangeHysteresis", "MaterialProperty:VariableThermalConductivity")
MIXING = ("ZoneMixing", "ZoneCrossMixing", "ZoneRefrigerationDoorMixing")
RADIANT = ("ZoneHVAC:LowTemperatureRadiant:VariableFlow", "ZoneHVAC:LowTemperatureRadiant:ConstantFlow", "ZoneHVAC:LowTemperatureRadiant:Electric", "ZoneHVAC:VentilatedSlab")
# Kinds of surface that can store heat, with the position of the construction name.
SURFACES = {"BuildingSurface:Detailed": 2, "Wall:Detailed": 1, "RoofCeiling:Detailed": 1, "Floor:Detailed": 1, "Wall:Exterior": 1, "Wall:Adiabatic": 1, "Wall:Underground": 1, "Wall:Interzone": 1,
            "Roof": 1, "Ceiling:Adiabatic": 1, "Ceiling:Interzone": 1, "Floor:GroundContact": 1, "Floor:Adiabatic": 1, "Floor:Interzone": 1, "InternalMass": 1, "Door": 1, "Door:Interzone": 1, "FenestrationSurface:Detailed": 2}
FAN_ONLY = "multizonewithdistributiononlyduringfanoperation"
AUTOSIZE = ("autosize", "autocalculate")


@lru_cache(maxsize=1)
def catalog() -> dict[str, Any]:
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def setting(setting_id: str) -> dict[str, Any]:
    for s in catalog()["settings"]:
        if s["id"] == setting_id:
            return s
    raise ValueError(f"there is no physics setting {setting_id}")


def _groups(kind: str, item: idf.Item) -> set[str]:
    """Names of SurfaceProperty:HeatTransferAlgorithm:MultipleSurface that include this surface."""
    if kind == "BuildingSurface:Detailed":
        part, outside = item.get(1).casefold(), item.get(5).casefold()
    elif kind == "FenestrationSurface:Detailed":  # a door: it has a partner when it leads to another zone
        part, outside = "door", "surface" if item.get(4) else "outdoors"
    else:
        part = next((p for p in ("wall", "roof", "ceiling", "floor") if kind.casefold().startswith(p)), "")
        outside = "outdoors" if kind in ("Wall:Exterior", "Roof") else "ground" if kind in ("Wall:Underground", "Floor:GroundContact") else "outdoors" if kind == "Door" else item.get(4).casefold() if kind.endswith(":Detailed") else "surface"
    if outside in ("surface", "zone", "space", "adiabatic"):
        return {"allinteriorsurfaces", f"allinterior{part}s"}
    # EnergyPlus counts everything else as exterior: ground, foundation and other side conditions as well.
    return {"allexteriorsurfaces", f"allexterior{part}s"} | ({"allgroundcontactsurfaces"} if outside == "ground" else set())


class Reading:
    """One model with the lists that several rules need."""

    def __init__(self, m: idf.Model):
        self.m = m
        self.layers = {c.get(0).casefold(): [f.casefold() for f in c.fields[1:] if f] for c in m.all("Construction")}
        self.materials = {i.get(0).casefold(): i.get(0) for i in m.all("Material")}
        self.used = {layer for layers in self.layers.values() for layer in layers}
        self.zones = [z.get(0) for z in m.all("Zone")]
        spaces = {i.get(0).casefold(): (i.get(0), i.get(1)) for i in m.all("Space")}
        self.lists = {i.get(0).casefold(): [(f, f) for f in i.fields[1:] if f] for i in m.all("ZoneList")}
        self.lists |= {i.get(0).casefold(): [spaces.get(f.casefold(), (f, "")) for f in i.fields[1:] if f] for i in m.all("SpaceList")}
        self.spaces = spaces

    def places(self, name: str) -> list[tuple[str | None, str]]:
        """What a field for a zone, space or list of them means: a prefix that EnergyPlus gives to the copy for this entry, and the zone."""
        key = name.casefold()
        if key in self.lists:
            return [(entry, zone) for entry, zone in self.lists[key]]
        return [(None, self.spaces[key][1] if key in self.spaces and key not in (z.casefold() for z in self.zones) else name)]

    def value(self, setting_id: str) -> str:
        s = setting(setting_id)
        item = self.m.one(s["object"])
        return (item.get(s["index"]) if item else "") or ("" if s["default"] is None else str(s["default"]))

    def steps(self) -> int:
        n = idf.number(self.value("timestep"))
        if n is None or not 1 <= n <= 60:
            raise ValueError(f"Timestep is {self.value('timestep')}, and EnergyPlus needs 1 to 60 per hour")
        return int(n)

    def named(self, *kinds: str) -> set[str]:
        return {i.get(0).casefold() for i in self.m.all(*kinds)}

    def conduction(self) -> list[dict[str, str]]:
        """Every place where a conduction method is chosen for less than the whole building."""
        out = []
        for i in self.m.all(OVERRIDES[0]):
            out.append({"object": i.kind, "applies_to": i.get(0), "algorithm": i.get(1) or CTF})
        for i in self.m.all(OVERRIDES[1]):
            out.append({"object": i.kind, "applies_to": i.get(1), "algorithm": i.get(2) or CTF})
        for i in self.m.all(OVERRIDES[2]):
            out += [{"object": i.kind, "applies_to": name, "algorithm": i.get(1) or CTF} for name in i.fields[2:] if name]
        for i in self.m.all(OVERRIDES[3]):
            out.append({"object": i.kind, "applies_to": "construction " + i.get(2), "algorithm": i.get(1) or CTF})
        return out

    def methods(self) -> set[str]:
        """Conduction methods in use anywhere, with the spelling of the catalog."""
        known = {c.casefold(): c for c in setting("conduction")["choices"]}
        return {known.get(v.casefold(), v) for v in (self.value("conduction"), *(o["algorithm"] for o in self.conduction()))}

    def surface_rows(self, whole: str | None = None) -> list[dict[str, Any]]:
        """Every opaque surface with all the places that choose its conduction method; the first of `chain` counts."""
        known = {c.casefold(): c for c in setting("conduction")["choices"]}
        spell = lambda v: known.get(v.casefold(), v)
        one, listed, built = {}, {}, {}
        groups = [(i.get(1).casefold(), spell(i.get(2) or CTF), i) for i in self.m.all(OVERRIDES[1])]
        for i in self.m.all(OVERRIDES[0]):
            one[i.get(0).casefold()] = (spell(i.get(1) or CTF), i)
        for i in self.m.all(OVERRIDES[2]):
            listed.update((name.casefold(), (spell(i.get(1) or CTF), i)) for name in i.fields[2:] if name)
        for i in self.m.all(OVERRIDES[3]):
            built[i.get(2).casefold()] = (spell(i.get(1) or CTF), i)
        base = self.m.one("HeatBalanceAlgorithm")
        proof = lambda item: {"object": item.kind, "name": item.get(0) or None, "line": item.line, "note": ""}
        default = {"from": "building" if base and base.get(0) else "default", "value": spell(whole or self.value("conduction")),
                   "proof": proof(base) if base else {"object": "HeatBalanceAlgorithm", "name": None, "line": None, "note": "not in the model: the default of EnergyPlus counts"}}
        out, parents = [], {}
        for kind, index in SURFACES.items():
            for i in self.m.all(kind):
                if kind == "FenestrationSurface:Detailed" and i.get(1).casefold() != "door":
                    continue  # glass has its own model
                construction, groups_of = i.get(index).casefold(), _groups(kind, i)
                for name, place in ([(f"{entry} {i.get(0)}" if entry else i.get(0), zone) for entry, zone in self.places(i.get(2) or i.get(3))] if kind == "InternalMass" else [(i.get(0), None)]):
                    # Later kinds win in EnergyPlus 26.1: one surface, group, list, construction.
                    grouped = next(((method, item) for group, method, item in reversed(groups) if group in groups_of), None)
                    found = [("construction", built.get(construction)), ("surface list", listed.get(name.casefold())), ("surface group", grouped), ("surface", one.get(name.casefold()))]
                    chain = [{"from": where, "value": hit[0], "proof": proof(hit[1])} for where, hit in found if hit] + [default]
                    door = kind in ("Door", "Door:Interzone", "FenestrationSurface:Detailed")
                    parent = parents.get(i.get(3 if kind == "FenestrationSurface:Detailed" else 2).casefold()) if door else None
                    side = ("inside the zone" if kind == "InternalMass" else (parent or {}).get("boundary", "unknown") if door else "ground" if "ground" in groups_of or any("ground" in g for g in groups_of)
                            else (i.get(5 if kind == "BuildingSurface:Detailed" else 4).casefold() or "unknown") if kind.endswith(":Detailed") else "outdoors" if any("exterior" in g for g in groups_of) else "adiabatic" if kind.endswith("Adiabatic") else "surface")
                    row = {"name": name, "item": i, "construction": construction, "zone": place if place is not None else parent["zone"] if parent else i.get(3 if kind == "BuildingSurface:Detailed" else 2), "boundary": side, "chain": chain,
                           "class": i.get(1) if kind in ("BuildingSurface:Detailed", "FenestrationSurface:Detailed") else kind.split(":")[0]}
                    parents[name.casefold()] = row
                    out.append(row)
        return out

    def surfaces(self, whole: str | None = None) -> list[tuple[str, str, set[str]]]:
        """Name, construction and conduction methods of every opaque surface. whole: another choice for the building."""
        return [(row["name"], row["construction"], {row["chain"][0]["value"]}) for row in self.surface_rows(whole)]

    def layers_with(self, method: str, whole: str | None = None) -> set[tuple[str, ...]]:
        return {tuple(self.layers[c]) for _, c, methods in self.surfaces(whole) if method in methods and self.layers.get(c)}

    def bare_inner_layers(self, whole: str | None = None) -> list[str]:
        """Inner layers of surfaces with the moisture penetration method that lack its data. EnergyPlus 26.1 stops or crashes on them."""
        have = self.named("MaterialProperty:MoisturePenetrationDepth:Settings")
        return sorted({layers[-1] for layers in self.layers_with(EMPD, whole)} - have)

    def ignored_changes(self) -> list[str]:
        """Materials that change with temperature in a surface whose method takes them as constant."""
        changing = self.named(*CHANGING)
        return sorted({x for _, c, methods in self.surfaces() if CONDFD not in methods for x in self.layers.get(c, ()) if x in changing})

    def airflow_network(self) -> bool:
        return self.value("afn").casefold() not in ("nomultizoneordistribution", "") and self.m.one("AirflowNetwork:SimulationControl") is not None

    def per_zone(self, kinds: Iterable[str], index: int = 1) -> dict[str, list[str]]:
        """Names of the objects in each zone. One that reaches a zone through two of its spaces is there once."""
        out: dict[str, list[str]] = {}
        for i in self.m.all(*kinds):
            for zone in {zone.casefold() for _, zone in self.places(i.get(index))}:
                out.setdefault(zone, []).append(i.get(0) or i.kind)
        return out

    def radiant(self) -> bool:
        return any(True for _ in self.m.all(*RADIANT))

    def room_models(self) -> dict[str, str]:
        return {i.get(1): i.get(2) or "Mixing" for i in self.m.all("RoomAirModelType")}


# --- rules -------------------------------------------------------------------------------------------
def finding(severity: str, code: str, section: str, message: str, advice: str, source: str) -> dict[str, str]:
    return {"severity": severity, "code": code, "section": section, "message": message, "recommendation": advice, "source": source}


def compatibility(r: Reading) -> list[dict[str, str]]:
    """What does not fit together. error: do not simulate this. warning: an engineer has to decide."""
    out: list[dict[str, str]] = []
    add = lambda *args: out.append(finding(*args))
    methods, steps = r.methods(), r.steps()
    changing, ignored = r.named(*CHANGING) & r.used, r.ignored_changes()
    if ignored:
        add("warning", "phase-change-ignored", "conduction", f"{len(ignored)} materials change with temperature in surfaces that do not use finite differences, so that is ignored there: {', '.join(r.materials.get(x, x) for x in ignored[:4])}",
            "Choose ConductionFiniteDifference for the constructions with these materials.", "Input Output Reference 26.1, sections 1.9.8 and 1.9.10")
    if CONDFD in methods and not changing:
        add("info", "condfd-without-need", "conduction", "finite differences are used although no material changes with temperature",
            "Compare with conduction transfer functions. In the two bundled models they gave nearly the same result in less time.", "Input Output Reference 26.1, section 1.5.7")
    if CONDFD in methods and steps < FINE:
        add("warning", "timestep-too-long", "conduction", f"finite differences need at least {FINE} timesteps per hour and the model asks for {steps}; EnergyPlus raises it", f"Set {FINE} or more, so that the text says what runs.",
            "Input Output Reference 26.1, section 1.5.2, page 46")
    elif HAMT in methods and steps < FINE:
        add("warning", "timestep-too-long", "conduction", f"heat and moisture transfer needs at least {FINE} timesteps per hour and the model asks for {steps}; EnergyPlus keeps {steps} and logs a severe error", f"Set {FINE} or more.",
            "Input Output Reference 26.1, section 1.5.2, page 46")
    bare = r.bare_inner_layers()
    if bare:
        add("error", "moisture-data-missing", "conduction", f"{len(bare)} inner layers have no moisture penetration data: {', '.join(r.materials.get(b, b) for b in bare[:4])}. EnergyPlus fails or crashes on this",
            "Add MaterialProperty:MoisturePenetrationDepth:Settings with measured or published values, or choose the method only for surfaces that have the data.", "Input Output Reference 26.1, section 1.9.7")
    moist = {x for layers in r.layers_with(HAMT) for x in layers}
    missing = {part for part in HAMT_PARTS if (moist & r.materials.keys()) - r.named(f"MaterialProperty:HeatAndMoistureTransfer:{part}")}
    other = sorted(moist - r.materials.keys())
    if missing or other:
        add("error", "hamt-data-missing", "conduction", "every material of a surface with this method needs all six moisture property objects" + (f"; missing for some: {', '.join(sorted(missing))}" if missing else "")
            + (f"; not of type Material: {', '.join(other[:4])}" if other else ""), "Add the property objects, or choose the method only for surfaces that have the data.", "Input Output Reference 26.1, section 1.9.12")
    inside = r.value("inside_convection").casefold()
    if inside == "astmc1340":
        add("warning", "attic-only", "inside", "ASTMC1340 is meant for attics and is set for the whole building", "Set it for the attic zone and keep another choice for the building.", "Input Output Reference 26.1, section 1.10.3, page 265")
    chosen = [("the building", inside, r.value("outside_convection").casefold())]
    places = [setting(k)["index"] for k in ("zone_inside_convection", "zone_outside_convection")]
    chosen += [(f"zone {z.get(0)}", *(z.get(p).casefold() for p in places)) for z in r.m.all("Zone")]
    supplied = {i.get(0).casefold() for i in r.m.all("ZoneHVAC:EquipmentConnections")}
    for place, within, without in chosen:
        if within == "ceilingdiffuser" and not (supplied if place == "the building" else place[5:].casefold() in supplied):
            add("warning", "no-supply", "inside", f"CeilingDiffuser depends on supply air, and there is no HVAC equipment for {place}", "Use TARP.", "Input Output Reference 26.1, section 1.10.3, page 265")
        if within == "ceilingdiffuser" and r.radiant():
            add("warning", "radiant-with-diffuser", "inside", f"a radiant floor or ceiling is combined with the ceiling diffuser correlation in {place}", "Compare with AdaptiveConvectionAlgorithm.", "Input Output Reference 26.1, section 1.10.3, page 265")
        if without == "simplecombined":
            add("warning", "combined-coefficient", "outside", f"SimpleCombined for {place} holds long-wave radiation as well, so sky and ground radiation are not separate", "Use DOE-2 or TARP when sky temperature matters.", "Input Output Reference 26.1, section 1.5.6")
    for i in r.m.all("ZoneCapacitanceMultiplier:ResearchSpecial"):
        if any(f and float(f) != 1 for f in i.fields[2:6]):
            add("warning", "capacitance-multiplier", "zone_air", f"{i.get(0)} multiplies the storage of the zone air", "Give the physical or experimental reason, or model furniture as InternalMass.", "Input Output Reference 26.1, section 1.5.15")
    needs = {x["model"].casefold(): x["settings_object"] for x in catalog()["room_air_models"]}
    for zone, kind in r.room_models().items():
        wanted = needs.get(kind.casefold())
        if wanted and zone.casefold() not in {i.get(1 if wanted.endswith(("AirflowNetwork", "UserDefined")) else 0).casefold() for i in r.m.all(wanted)}:
            add("error", "room-air-settings-missing", "room_air", f"zone {zone} uses {kind} without {wanted}", f"Add {wanted} for this zone, or use Mixing.", "Input Output Reference 26.1, section 1.13.2")
        if kind.casefold() == "crossventilation" and not r.airflow_network():
            add("error", "cross-ventilation-without-network", "room_air", f"zone {zone} uses cross ventilation, and no airflow network computes the flow through its openings", "Add an AirflowNetwork.", "Input Output Reference 26.1, section 1.13.11")
    leaks, vents, mixes = r.per_zone(INFILTRATION), r.per_zone(VENTILATION), r.per_zone(MIXING)
    if r.airflow_network() and (leaks or vents or mixes) and r.value("afn").casefold() == FAN_ONLY:
        add("info", "simple-flows-fan-off", "airflow", "the airflow network works only while the fan runs; ZoneInfiltration, ZoneVentilation and ZoneMixing objects count while it is off", "Keep both, and check that they describe the same leaks.",
            "Input Output Reference 26.1, section 1.27.5, page 1171")
    elif r.airflow_network() and (leaks or vents or mixes):
        add("warning", "simple-flows-ignored", "airflow", "the airflow network is active, so ZoneInfiltration, ZoneVentilation, ZoneMixing and ZoneCrossMixing objects are not simulated", "Move these flows into the network and remove the objects.",
            "Input Output Reference 26.1, section 1.27.5, page 1171")
    outdoor = any(True for _ in r.m.all("OutdoorAir:Mixer", "OutdoorAir:NodeList", "OutdoorAir:Node")) and any(True for _ in r.m.all("Controller:OutdoorAir"))
    for zone, names in leaks.items():
        if len(names) > 1:
            add("warning", "infiltration-twice", "airflow", f"zone {zone} has {len(names)} infiltration objects, and their flows add up", "Keep one unless each stands for its own leak.", "Input Output Reference 26.1, section 1.17.1")
        if zone in vents and outdoor:
            add("warning", "outdoor-air-three-ways", "airflow", f"zone {zone} gets outdoor air from infiltration, from ZoneVentilation and possibly from the air handler", "Check that the same air is not counted twice.", "Input Output Reference 26.1, section 1.17.4")
    if r.value("solar").casefold().startswith("fullinterior"):
        add("info", "closed-convex-zones", "solar", "tracing the sun to inside surfaces needs closed, convex zones", "Read the EnergyPlus log for zones that are not enclosed.", "Input Output Reference 26.1, section 1.5.4, page 51")
    return out


# --- description -------------------------------------------------------------------------------------
def _effective(s: Mapping[str, Any], value: str, r: Reading, item: idf.Item | None = None) -> tuple[Any, str | None]:
    """Value that counts in a live run, with the reason when it is not the one in the text."""
    live = 3600 // model.STEPS_PER_HOUR
    if s["id"] == "timestep":
        return model.STEPS_PER_HOUR, None if float(value) == model.STEPS_PER_HOUR else f"live runs always use {live} s; a yearly study uses the value of the model"
    if s["id"] == "min_system_step":
        return 1, None if value == "1" else "one minute: a live zone step is one minute, and nothing shorter is allowed"
    if s["object"] == "HeatBalanceSettings:ConductionFiniteDifference" and CONDFD not in r.methods():
        return None, "not used: no surface uses finite differences"
    if s["id"] == "infil_ach" and item is not None and item.get(3).casefold() != "airchanges/hour":
        return None, f"not used: the design flow method is {item.get(3) or 'Flow/Zone'}"
    if s["id"] == "shadow_days" and r.value("shadow_update").casefold() == "timestep":
        return None, "not used: shadows are computed in every timestep"
    return _typed(s, value), None


def _typed(s: Mapping[str, Any], value: str) -> Any:
    if value == "" or value.casefold() in AUTOSIZE:
        return value or None
    if s["type"] in ("number", "integer") or (s["type"] == "choice" and all(isinstance(c, int) for c in s["choices"])):
        try:
            number = float(value)
        except ValueError:
            return value
        return int(number) if s["type"] != "number" and number == int(number) else number
    return next((c for c in s["choices"] or () if str(c).casefold() == value.casefold()), value)


def _instance_name(s: Mapping[str, Any], item: idf.Item) -> str:
    return (item.get(1) if s["object"] == "RoomAirModelType" else item.get(0)) or item.kind


def describe(text: str, engine_version: str = "26.1", sch: Any = None, decision: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """decision: from score.py. Without it nothing is said about a calibration, because the text alone does not decide it."""
    r = Reading(idf.Model(text, sch))
    findings, rows = compatibility(r), []
    for s in catalog()["settings"]:
        items = list(r.m.all(s["object"]))
        row = {**s, "in_model": bool(items)}
        if s["per"]:
            row["instances"] = []
            for item in items[:500]:
                raw = item.get(s["index"])
                fallback = "" if s["default"] is None else str(s["default"])
                if s["object"] == "Zone":  # a blank field means the choice of the building
                    fallback = r.value("inside_convection" if s["id"] == "zone_inside_convection" else "outside_convection")
                value, why = _effective(s, raw or fallback, r, item)
                row["instances"].append({"name": _instance_name(s, item), "declared": _typed(s, raw), "value": _typed(s, raw or fallback), "effective": value, "why": why, "line": item.line, "from": "model" if raw else "default"})
        else:
            raw = items[0].get(s["index"]) if items else ""
            value, why = _effective(s, r.value(s["id"]), r)
            row |= {"declared": _typed(s, raw), "value": _typed(s, r.value(s["id"])), "effective": value, "why": why, "line": items[0].line if items else None, "from": "model" if raw else "default"}
        rows.append(row)
    base = catalog()
    sections = [{**sec, "settings": [x for x in rows if x["section"] == sec["id"]], "findings": [f for f in findings if f["section"] == sec["id"]]} for sec in base["sections"]]
    scored = decision["applies"] is True if decision else None
    return {"schema": "twin-physics/v1", "model_sha256": model.sha256(text), "engine_version": engine_version, "matches_calibrated": scored, "score": decision, "live_step_seconds": 3600 // model.STEPS_PER_HOUR,
            "sections": sections, "findings": findings, "overrides": r.conduction(), "room_air": _room_air(r), "airflow": _airflow(r), "facts": facts(r, findings, decision),
            "weather_inputs": base["weather_inputs"], "clocks": base["clocks"], "profiles": [profile_state(p, r) for p in base["profiles"]]}


def _room_air(r: Reading) -> list[dict[str, Any]]:
    kinds = {x["model"].casefold(): x for x in catalog()["room_air_models"]}
    chosen = {z.casefold(): k for z, k in r.room_models().items()}
    return [{"zone": z, **kinds.get(chosen.get(z.casefold(), "Mixing").casefold(), kinds["mixing"])} for z in r.zones]


def _airflow(r: Reading) -> dict[str, Any]:
    """The three kinds of air flow, kept apart."""
    leaks, vents, mixes = (r.per_zone(k) for k in (INFILTRATION, VENTILATION, MIXING))
    return {"network_active": r.airflow_network(), "outdoor_air_controllers": [i.get(0) for i in r.m.all("Controller:OutdoorAir")],
            "zones": [{"zone": z, "infiltration": leaks.get(z.casefold(), []), "ventilation": vents.get(z.casefold(), []), "mixing": mixes.get(z.casefold(), [])} for z in r.zones],
            "terms": {"infiltration": "Outdoor air that leaks in without intent.", "ventilation": "Outdoor air that a window, fan or air handler brings in on purpose.", "mixing": "Air between zones. It brings no outdoor air."}}


def facts(r: Reading, findings: list[dict[str, str]], decision: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Answers to questions an agent asks first. Each has its evidence, and none needs a language model."""
    codes = {f["code"] for f in findings}
    from . import advice  # it builds on this module

    b = advice.Building(r.m.text, r.m.sch)
    rooms = {z: b.room_air(z) for z in r.zones}
    mixing = [z for z, a in rooms.items() if a["effective"] == "Mixing"]
    trials = advice.experiments(b, r.m.text)
    steps = r.steps()
    raised = advice.study_steps(r)
    changing = r.named(*CHANGING) & r.used
    ask = lambda key, question, answer, evidence: {"id": key, "question": question, "answer": answer, "evidence": evidence}
    return [
        ask("heat_balance", "Which conduction method is active?", r.value("conduction"), "HeatBalanceAlgorithm" + ("" if r.m.one("HeatBalanceAlgorithm") else ", not in the model: default of EnergyPlus")),
        ask("overrides", "Which surfaces use another method?", r.conduction() or "none", ", ".join(OVERRIDES)),
        ask("needs_condfd", "Does a construction need finite differences?", sorted(r.materials.get(c, c) for c in changing) or "no", "MaterialProperty:PhaseChange, PhaseChangeHysteresis and VariableThermalConductivity on used materials"),
        ask("moisture", "Are moisture properties available?", {"EMPD": sorted(r.named("MaterialProperty:MoisturePenetrationDepth:Settings")), "HAMT": sorted(r.named("MaterialProperty:HeatAndMoistureTransfer:Settings"))}, "MaterialProperty objects of the model"),
        ask("stratification", "Can this model show layers of air?", "no" if len(mixing) == len(r.zones) else {z: a["effective"] or f"not yet: {'; '.join(a['missing'])}" for z, a in rooms.items() if z not in mixing}, "RoomAirModelType and its settings"),
        ask("sensor", "Which simulated value stands for a wall thermostat?", {z: s["variable"] or f"unknown: {s['why']}" for z, a in rooms.items() for s in [b.sensor(z, "wall", {}, a)]},
            "per zone; a wall sensor also feels the wall, has a height and answers slowly. GET /api/model/physics/sensor asks for what is missing"),
        ask("solver", "Which solvers does this model use?", {"conduction": sorted(r.methods()), "zone_air": r.value("zone_air"), "inside_convection": r.value("inside_convection"), "outside_convection": r.value("outside_convection"),
                                                             "room_air": {z: a["effective"] for z, a in rooms.items()}, "root_finding": r.value("root_finding")}, "objects of these names, or the default of EnergyPlus"),
        ask("timestep", "Which timestep does EnergyPlus really use?", {"declared_per_hour": steps, "yearly_study_per_hour": raised, "live_per_hour": model.STEPS_PER_HOUR}, "Timestep, and the 20 per hour to which EnergyPlus raises it for finite differences"),
        ask("calibration", "Which changes end the calibration?", "Every change of the text, the weather file or EnergyPlus. " + (f"Now: {decision['label']}, {decision['reason']}." if decision else "Whether a score applies now was not asked here."), "GET /api/model/score"),
        ask("next", "Which experiment comes next?", [*_first(codes), *({"id": t["id"], "question": t["question"], "cases": [c["name"] for c in t["body"]["cases"]], "note": t["note"]} for t in trials if t["runnable"])],
            "ready to send from GET /api/model/physics/answers; each case was checked against the rules"),
        ask("measure", "Which measurement would help most?", ["air temperature at two heights in one zone, for layers and sensor position", "supply air temperature and air flow of the unit, for the load of the zone", "surface temperature inside an outer wall, for convection and mass", "air leakage by a blower door test, for infiltration",
                                                               "sun on the site, for windows"], "each one separates two settings that look alike in a room temperature"),
    ]


def _first(codes: set[str]) -> list[str]:
    return [f"correct first: {c}" for c in sorted(codes & {"phase-change-ignored", "timestep-too-long", "moisture-data-missing", "hamt-data-missing", "room-air-settings-missing", "simple-flows-ignored", "infiltration-twice"})]


# --- profiles ----------------------------------------------------------------------------------------
def profile_state(p: Mapping[str, Any], r: Reading) -> dict[str, Any]:
    """Whether the model has what a profile needs, and what the profile would change."""
    missing = [text for need, text in ((n, _need(n, r)) for n in p["requires"]) if text]
    changes = [{"id": k, "from": _typed(setting(k), r.value(k)), "to": v} for k, v in p["settings"].items() if str(r.value(k)).casefold() != str(v).casefold()]
    return {**p, "usable": not missing, "missing": missing, "changes": changes}


def _need(need: str, r: Reading) -> str | None:
    kind, _, detail = need.partition(":")
    if kind == "room_air":
        return None if any(k.casefold().startswith(detail.casefold()) for k in r.room_models().values()) else f"no zone has a RoomAirModelType with {detail}"
    checks = {"afn": (r.airflow_network(), "there is no active AirflowNetwork"), "radiant": (r.radiant(), "there is no radiant floor or ceiling"),
              "phase_change": (bool(r.named("MaterialProperty:PhaseChange", "MaterialProperty:PhaseChangeHysteresis") & r.used), "no used material has phase-change data"),
              "empd": (not r.bare_inner_layers(EMPD), f"inner layers without moisture penetration data: {', '.join(r.materials.get(b, b) for b in r.bare_inner_layers(EMPD)[:4])}")}
    ok, text = checks[kind]
    return None if ok else text


# --- changes -----------------------------------------------------------------------------------------
def _checked(s: Mapping[str, Any], value: Any) -> str:
    if s["type"] == "choice":
        for c in s["choices"]:
            if str(c).casefold() == str(value).casefold():
                return str(c)
        raise ValueError(f"{s['id']} must be one of {', '.join(map(str, s['choices']))}")
    if isinstance(value, (bool, str)) or value is None or value != value or abs(value) == float("inf"):
        raise ValueError(f"{s['id']} must be a number")
    if s["type"] == "integer" and value != int(value):
        raise ValueError(f"{s['id']} must be a whole number")
    low, high = s["low"], s["high"]
    if (low is not None and (value < low or (s["low_exclusive"] and value == low))) or (high is not None and (value > high or (s.get("high_exclusive") and value == high))):
        raise ValueError(f"{s['id']} must be " + (f"{'above' if s['low_exclusive'] else 'at least'} {low:g}" if low is not None else "") + (" and " if low is not None and high is not None else "") + (f"{'below' if s.get('high_exclusive') else 'at most'} {high:g}" if high is not None else ""))
    return f"{int(value)}" if s["type"] == "integer" else repr(float(value))


def change(text: str, changes: Iterable[Mapping[str, Any]], profile: str | None = None, sch: Any = None) -> tuple[str, list[dict[str, Any]]]:
    """A new text with these settings, and what was changed. Everything else keeps its bytes."""
    todo = list(changes)
    if profile:
        chosen = next((p for p in catalog()["profiles"] if p["id"] == profile), None)
        if chosen is None:
            raise ValueError(f"there is no profile {profile}")
        state = profile_state(chosen, Reading(idf.Model(text, sch)))
        if not state["usable"]:
            raise ValueError(f"the profile {profile} needs more than this model has: {'; '.join(state['missing'])}")
        named = {c["id"] for c in todo}
        todo = [{"id": k, "value": v} for k, v in chosen["settings"].items() if k not in named] + todo
    m, done, seen = idf.Model(text, sch), [], set()
    for c in todo:
        s, name = setting(c["id"]), c.get("name") or None
        if (s["id"], name) in seen:
            raise ValueError(f"{s['id']} is given twice")
        seen.add((s["id"], name))
        if not s["editable"]:
            raise ValueError(f"{s['id']} can only be read here; it needs companion objects. Edit the model text and import it")
        if bool(s["per"]) != bool(name):
            raise ValueError(f"{s['id']} needs the name of one {s['object']}" if s["per"] else f"{s['id']} belongs to the whole model and takes no name")
        value = _checked(s, c["value"])
        item = next((i for i in m.all(s["object"]) if _instance_name(s, i).casefold() == name.casefold()), None) if name else m.one(s["object"])
        if item is None and name:
            raise ValueError(f"the model has no {s['object']} named {name}")
        before = item.get(s["index"]) if item else ""
        same = _typed(s, before or ("" if s["default"] is None else str(s["default"]))) == _typed(s, value)
        if same and (before or not name):  # a blank field of one zone follows the building, so writing it out is a change
            continue
        m = m.set(item, s["index"], value) if item is not None else m.append(s["object"], [""] * s["index"] + [value])
        done.append({"id": s["id"], "name": name, "object": s["object"], "field": s["idf_field"], "from": _typed(s, before) if before else None, "default": s["default"], "to": _typed(s, value)})
    after = Reading(m)
    for row in done:
        s = setting(row["id"])
        item = next((i for i in m.all(s["object"]) if _instance_name(s, i).casefold() == row["name"].casefold()), None) if row["name"] else m.one(s["object"])
        value, why = _effective(s, item.get(s["index"]), after, item)
        row["no_effect"] = why if value is None and why and why.startswith("not used") else None
    return m.text, done


def errors(text: str, changes: Iterable[Mapping[str, Any]]) -> list[str]:
    """What stops a change, without the difference of the texts, which takes long for a large model."""
    return [f["message"] for f in compatibility(Reading(idf.Model(change(text, changes)[0]))) if f["severity"] == "error"]


def preview(text: str, changes: Iterable[Mapping[str, Any]], profile: str | None = None, sch: Any = None) -> dict[str, Any]:
    """Text difference and new findings of a change. Stores nothing."""
    new, done = change(text, changes, profile, sch)
    known = {(f["code"], f["message"]) for f in compatibility(Reading(idf.Model(text, sch)))}
    findings = [{**f, "new": (f["code"], f["message"]) not in known} for f in compatibility(Reading(idf.Model(new, sch)))]
    findings += [{**finding("warning", "change-without-effect", setting(d["id"])["section"], f"{d['id']}{' of ' + d['name'] if d['name'] else ''} is {d['no_effect']}", "Change the choice that makes it count as well, or leave it.", setting(d["id"])["source"]), "new": True}
                 for d in done if d["no_effect"]]
    diff = list(difflib.unified_diff(text.splitlines(), new.splitlines(), "before", "after", lineterm="", n=2))
    return {"changed": bool(done), "changes": done, "diff": diff[:2000], "before_sha256": model.sha256(text), "after_sha256": model.sha256(new), "findings": findings,
            "blocked": any(f["severity"] == "error" for f in findings), "restart": bool(done), "idf": new}
