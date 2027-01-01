"""The building as data: zones, equipment, air connections and points, read from the model text.

Nothing here knows a certain building. Equipment, its parts and its place in the air stream come from the object types, the
"..._object_type / ..._name" field pairs and the node names of EnergyPlus. An id is the type of thing with its EnergyPlus name, so it
stays the same when other objects are added. A point names one EnergyPlus output variable or actuator.
"""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from typing import Any, Iterable, Mapping

from .idf import Item, Model, number
from .validate import SURFACES, newell, vertices

FORMAT = "twin-graph/v1"
AUTO_SURFACES = 60  # up to here every surface has points without a choice (selection.py)
NOT_EQUIPMENT = ("zonehvac:equipmentlist", "zonehvac:equipmentconnections", "airloophvac:controllerlist", "airloophvac:outdoorairsystem:equipmentlist")
CATEGORIES = (("coilsystem:cooling", "cooling coil system"), ("coilsystem:heating", "heating coil system"), ("coil:cooling", "cooling coil"), ("coil:heating", "heating coil"), ("fan:", "fan"),
              ("airterminal:", "air terminal"), ("outdoorair:mixer", "outdoor air mixer"), ("airloophvac:outdoorairsystem", "outdoor air system"),
              ("airloophvac:zonesplitter", "splitter"), ("airloophvac:zonemixer", "mixer"), ("airloophvac:supplyplenum", "plenum"), ("airloophvac:returnplenum", "plenum"),
              ("zonehvac:airdistributionunit", "air distribution unit"), ("airloophvac:unitary", "unitary system"), ("humidifier:", "humidifier"),
              ("heatexchanger:airtoair", "heat recovery"), ("heatexchanger:desiccant", "heat recovery"), ("dehumidifier:", "dehumidifier"), ("evaporativecooler:", "evaporative cooler"), ("zonehvac:", "zone unit"), ("boiler:", "boiler"), ("chiller:", "chiller"), ("pump:", "pump"), ("headeredpumps:", "pump"), ("coolingtower:", "cooling tower"))
# Schedules that only these kinds of objects use can be driven without a side effect on the rest of the building.
HVAC_USERS = ("availabilitymanager", "fan:", "coil", "zonehvac:", "airterminal:", "airloophvac", "setpointmanager", "controller:", "humidifier:", "zonecontrol:")


# What the plant uses and what it gives: electricity, output, name of its point, words for it.
PLANT = {"pump": ("Pump Electricity Rate", None, "", ""), "chiller": ("Chiller Electricity Rate", "Chiller Evaporator Cooling Rate", "cooling_w", "heat from the water"),
         "boiler": ("Boiler Electricity Rate", "Boiler Heating Rate", "heating_w", "heat to the water"), "cooling tower": ("Cooling Tower Fan Electricity Rate", None, "", "")}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.casefold()).strip("_") or "unnamed"


def category(kind: str) -> str | None:
    kind = kind.casefold()
    if kind in NOT_EQUIPMENT or not kind.startswith(tuple(p for p, _ in CATEGORIES)) or "supplypath" in kind or kind.endswith(":design"):
        return None
    return next(name for prefix, name in CATEGORIES if kind.startswith(prefix))


class _Builder:
    def __init__(self, model: Model, faces: Iterable[Mapping[str, Any]] | None = None):
        self.model, self.faces = model, faces
        self.nodes = {i.get(0).casefold(): [f for f in i.fields[1:] if f] for i in model.all("NodeList")}
        self.ids: dict[tuple[str, str], str] = {}  # (type, name) -> id
        self.equipment: dict[str, dict[str, Any]] = {}
        self.zones: dict[str, dict[str, Any]] = {}
        self.points: dict[str, dict[str, Any]] = {}
        self.notes: list[str] = []
        self.taken: dict[str, tuple[str, str]] = {}
        self.users: dict[str, set[str]] = defaultdict(set)  # name of a schedule -> types that name it
        for item in model.items:
            for value in item.fields[1:]:
                if value:
                    self.users[value.casefold()].add(item.kind.casefold())

    def ident(self, kind: str, name: str, item_type: str = "") -> str:
        """Names that differ only in signs, and two types with one name, still get their own id."""
        out = f"{slug(kind)}:{slug(name)}"
        if self.taken.setdefault(out, (item_type.casefold(), name.casefold())) != (item_type.casefold(), name.casefold()):
            out += "_" + hashlib.sha256(f"{item_type}/{name}".casefold().encode()).hexdigest()[:6]
        return out

    def expand(self, name: str) -> list[str]:
        return self.nodes.get(name.casefold(), [name]) if name else []

    # --- objects -------------------------------------------------------------------------------
    def add_zones(self) -> None:
        surfaces = defaultdict(list)
        for item in self.model.all(*SURFACES):
            surfaces[self.model.row(item).get("zone_name", "").casefold()].append(item)
        for zone in self.model.all("Zone"):
            name = zone.get(0)
            floor = 0.0
            for s in surfaces[name.casefold()]:
                if s.kind.casefold() == "buildingsurface:detailed" and s.get(1).casefold() == "floor" and len(p := vertices(self.model, s)) > 2:
                    floor += abs(newell(p)[2]) / 2
            self.zones[name.casefold()] = {"id": self.ident("zone", name), "name": name, "surfaces": [s.get(0) for s in surfaces[name.casefold()]],
                                           "floor_area_m2": round(floor, 2) or None, "multiplier": zone.get(6, "1"), "thermostat": None, "equipment": [], "air_node": None}

    def add_thermostats(self) -> None:
        lists = {i.get(0).casefold(): [f.casefold() for f in i.fields[1:] if f] for i in self.model.all("ZoneList")}
        for item in self.model.all("ZoneControl:Thermostat"):
            row = self.model.row(item)
            kinds = [row[f"control_{n}_object_type"] for n in range(1, 5) if row.get(f"control_{n}_object_type")]
            target = item.get(1).casefold()
            for zone in lists.get(target, [target]):
                if zone in self.zones:
                    self.zones[zone]["thermostat"] = {"name": item.get(0), "controls": kinds}

    def add_equipment(self) -> None:
        rows = {}
        for item in self.model.items:
            kind = category(item.kind)
            if kind is None:
                continue
            row = self.model.row(item)
            ident = self.ident(kind, item.get(0), item.kind)
            inlets, outlets = [], []
            for key, value in row.items():
                if isinstance(value, str) and value and "node" in key and "schedule" not in key and "sensor" not in key and "setpoint" not in key:
                    into = "inlet" in key or key in ("outdoor_air_stream_node_name", "return_air_stream_node_name")
                    (inlets if into else outlets if "outlet" in key or key in ("mixed_air_node_name", "relief_air_stream_node_name") else []).extend(self.expand(value))
            for group in (v for v in row.values() if isinstance(v, list)):
                for line in group:
                    for key, value in line.items():
                        if value and key in ("inlet_node_name", "outlet_node_name"):
                            (inlets if key.startswith("inlet") else outlets).extend(self.expand(value))
            self.ids[item.kind.casefold(), item.get(0).casefold()] = ident
            self.equipment[ident] = {"id": ident, "category": kind, "type": item.kind, "name": item.get(0), "parent": None, "serves": [], "inlets": inlets, "outlets": outlets}
            rows[ident] = (item, row)
        self.rows = rows
        for ident, (_, row) in rows.items():
            for child in self.parts(row):
                if self.equipment[child]["parent"] is None and child != ident:
                    self.equipment[child]["parent"] = ident

    def parts(self, row: dict[str, Any]) -> list[str]:
        """Objects named by a pair of fields such as heating_coil_object_type and heating_coil_name."""
        out = []
        for key, value in row.items():
            if isinstance(value, list):
                out += [p for line in value for p in self.parts(line)]
            elif value and key.endswith("object_type"):
                name = row.get(key.removesuffix("object_type") + "name", "")
                if (ident := self.ids.get((value.casefold(), name.casefold()))):
                    out.append(ident)
        return out

    def add_zone_links(self) -> None:
        lists = {i.get(0).casefold(): self.model.row(i) for i in self.model.all("ZoneHVAC:EquipmentList")}
        for item in self.model.all("ZoneHVAC:EquipmentConnections"):
            zone = self.zones.get(item.get(0).casefold())
            if zone is None:
                continue
            zone["air_node"] = item.get(4) or None
            zone["inlets"], zone["returns"] = self.expand(item.get(2)), self.expand(item.get(5))
            stack = self.parts(lists.get(item.get(1).casefold(), {}))
            zone["equipment"] = list(stack)
            while stack:
                ident = stack.pop()
                if zone["id"] not in self.equipment[ident]["serves"]:
                    self.equipment[ident]["serves"].append(zone["id"])
                    stack += [e["id"] for e in self.equipment.values() if e["parent"] == ident]

    def add_loops(self) -> None:
        branches = {i.get(0).casefold(): self.model.row(i) for i in self.model.all("Branch")}
        lists = {i.get(0).casefold(): [f for f in i.fields[1:] if f] for i in self.model.all("BranchList")}
        oa_parts = {i.get(0).casefold(): self.parts(self.model.row(i)) for i in self.model.all("AirLoopHVAC:OutdoorAirSystem:EquipmentList")}
        self.loops = []
        for item in self.model.all("AirLoopHVAC"):
            row = self.model.row(item)
            ident = self.ident("air loop", item.get(0), item.kind)
            supply = self.expand(row["supply_side_outlet_node_names"])
            self.equipment[ident] = {"id": ident, "category": "air loop", "type": item.kind, "name": item.get(0), "parent": None, "serves": [],
                                     "inlets": self.expand(row["supply_side_inlet_node_name"]), "outlets": supply}
            for name in lists.get(row["branch_list_name"].casefold(), ()):
                for part in self.parts(branches.get(name.casefold(), {})):
                    self.equipment[part]["parent"] = ident
                    if self.equipment[part]["category"] == "outdoor air system":
                        for sub in oa_parts.get(self.model.row(self.rows[part][0])["outdoor_air_equipment_list_name"].casefold(), ()):
                            self.equipment[sub]["parent"] = part
            # Follow the air from the demand inlets through splitters and plenums to the terminals.
            todo, seen = self.expand(row["demand_side_inlet_node_names"]), set()
            while todo:
                node = todo.pop().casefold()
                if node in seen:
                    continue
                seen.add(node)
                for e in self.equipment.values():
                    if e["category"] != "air loop" and node in (n.casefold() for n in e["inlets"]):
                        if e["serves"]:
                            self.equipment[ident]["serves"] += [z for z in e["serves"] if z not in self.equipment[ident]["serves"]]
                        elif e["category"] in ("splitter", "plenum"):
                            e["parent"] = ident
                            todo += e["outlets"]
            back = row["demand_side_outlet_node_name"].casefold()
            for e in self.equipment.values():
                if e["category"] in ("mixer", "plenum") and e["parent"] is None and back in (n.casefold() for n in e["outlets"]):
                    e["parent"] = ident
            for e in self.equipment.values():
                if not e["serves"] and e["id"] != ident and self.root(e["id"]) == ident:
                    e["serves"] = list(self.equipment[ident]["serves"])
            self.loops.append((ident, row))

    def connections(self) -> list[dict[str, str]]:
        starts = defaultdict(list)
        for e in self.equipment.values():
            for node in e["inlets"]:
                starts[node.casefold()].append(e["id"])
        for z in self.zones.values():
            for node in z.get("inlets", ()):
                starts[node.casefold()].append(z["id"])
        parent = {e["id"]: e["parent"] for e in self.equipment.values()}

        def inside(a: str | None, b: str) -> bool:
            while a is not None:
                if a == b:
                    return True
                a = parent.get(a)
            return False

        def outermost(ident: str, node: str, side: str) -> bool:
            """False when a part of this equipment has the same node: the air passes through the part."""
            return not any(inside(p["id"], ident) and p["id"] != ident and node.casefold() in (n.casefold() for n in p[side]) for p in self.equipment.values())

        for node in starts:
            starts[node] = [i for i in starts[node] if i not in self.equipment or outermost(i, node, "inlets")]
        out = []
        for e in self.equipment.values():
            for node in (n for n in e["outlets"] if outermost(e["id"], n, "outlets")):
                out += [{"from": e["id"], "to": to, "node": node} for to in starts[node.casefold()] if not inside(to, e["id"]) and not inside(e["id"], to)]
        for z in self.zones.values():
            for node in z.get("returns", ()):
                out += [{"from": z["id"], "to": to, "node": node} for to in starts[node.casefold()]]
        return out

    # --- points --------------------------------------------------------------------------------
    def read(self, owner: str, name: str, unit: str | None, variable: str, key: str, label: str, required: bool = False) -> str:
        full = f"{slug(owner.split(':', 1)[1])}.{name}" if ":" in owner else name
        if full in self.points and self.points[full]["object"] != owner:
            full = f"{slug(owner)}.{name}"
        self.points[full] = {"name": full, "direction": "output", "unit": unit, "value_type": "number", "writable": False, "object": owner, "label": label,
                             "variable": variable, "key": key, "required": required}
        return full

    def write(self, owner: str, name: str, unit: str | None, actuator: Iterable[str], label: str, low: float, high: float, senses: str | None = None,
              required: bool = False, integer: bool = False, **more: Any) -> str:
        full = f"{slug(owner.split(':', 1)[1])}.{name}"
        if full in self.points and self.points[full]["object"] != owner:
            full = f"{slug(owner)}.{name}"
        self.points[full] = {"name": full, "direction": "input", "unit": unit, "value_type": "integer" if integer else "number", "writable": True, "object": owner, "label": label,
                             "actuator": list(actuator), "low": low, "high": high, "senses": senses, "required": required, **more}
        return full

    def schedule(self, name: str) -> tuple[str, ...] | None:
        """The actuator of a schedule that only HVAC objects use, else None."""
        item = next((i for i in self.model.items if i.kind.casefold() in ("schedule:constant", "schedule:compact", "schedule:year") and i.get(0).casefold() == name.casefold()), None)
        if not name or item is None or not all(u.startswith(HVAC_USERS) for u in self.users[name.casefold()]):
            return None
        return item.kind, "Schedule Value", item.get(0)

    def add_points(self) -> None:
        self.read("site:site", "outdoor_temp_c", "degC", "Site Outdoor Air Drybulb Temperature", "Environment", "Outdoor air temperature", True)
        self.read("site:site", "outdoor_humidity_pct", "%", "Site Outdoor Air Relative Humidity", "Environment", "Outdoor relative humidity")
        self.read("building:building", "power_w", "W", "Facility Total Electricity Demand Rate", "Whole Building", "Electric power of the building")
        for z in self.zones.values():
            ident, name = z["id"], z["name"]
            self.read(ident, "temp_c", "degC", "Zone Mean Air Temperature", name, f"{name} air temperature", True)
            self.read(ident, "humidity_pct", "%", "Zone Air Relative Humidity", name, f"{name} relative humidity")
            if z["thermostat"]:
                kinds = " ".join(z["thermostat"]["controls"]).casefold()
                dual = "dualsetpoint" in kinds
                pair = {}
                for mode, low, high in (("heating", 5, 35), ("cooling", 10, 45)):
                    if dual or f"single{mode}" in kinds:
                        sensed = self.read(ident, f"{mode}_setpoint_sensed_c", "degC", f"Zone Thermostat {mode.title()} Setpoint Temperature", name, f"{name} {mode} setpoint in use")
                        pair[mode] = self.write(ident, f"{mode}_setpoint_c", "degC", ("Zone Temperature Control", f"{mode.title()} Setpoint", name), f"{name} {mode} setpoint",
                                                low, high, sensed, dual)
                if len(pair) == 2:
                    self.points[pair["heating"]]["below"] = pair["cooling"]
            if z["equipment"]:
                self.read(ident, "heating_rate_w", "W", "Zone Air System Sensible Heating Rate", name, f"{name} sensible heating by the air system")
                self.read(ident, "cooling_rate_w", "W", "Zone Air System Sensible Cooling Rate", name, f"{name} sensible cooling by the air system")
        for ident, (item, row) in self.rows.items():
            e, name = self.equipment[ident], item.get(0)
            if e["category"] == "air terminal":
                if ":vav" in item.kind.casefold():
                    self.read(ident, "damper_fraction", "1", "Zone Air Terminal VAV Damper Position", name, f"{name} damper position")
                    sensed = self.read(ident, "min_flow_sensed_fraction", "1", "Zone Air Terminal Minimum Air Flow Fraction", name, f"{name} minimum flow in use")
                    if row.get("zone_minimum_air_flow_input_method", "").casefold() == "scheduled" and (act := self.schedule(row.get("minimum_air_flow_fraction_schedule_name", ""))):
                        self.write(ident, "min_flow_fraction", "1", act, f"{name} minimum air flow", 0, 1, sensed)
                self.node(ident, "inlet", e["inlets"][-1:], name)
                self.node(ident, "outlet", [row.get("air_outlet_node_name", "")], name)
            elif e["category"] == "heating coil":
                self.read(ident, "heating_w", "W", "Heating Coil Heating Rate", name, f"{name} heat to the air")
                if "water" not in item.kind.casefold() and "steam" not in item.kind.casefold():
                    self.read(ident, "power_w", "W", "Heating Coil Electricity Rate", name, f"{name} electric power")
                    self.fuel(ident, row, "Heating Coil", name)
                self.water(ident, item, row)
            elif e["category"] == "cooling coil":
                for part, text in (("total", "heat from the air"), ("sensible", "sensible heat from the air"), ("latent", "latent heat from the air")):
                    if part == "latent" and "water" in item.kind.casefold():
                        continue  # EnergyPlus has no such output for a water coil
                    self.read(ident, f"{part}_cooling_w", "W", f"Cooling Coil {part.title()} Cooling Rate", name, f"{name} {text}")
                if "water" not in item.kind.casefold():
                    self.read(ident, "power_w", "W", "Cooling Coil Electricity Rate", name, f"{name} electric power")
                self.water(ident, item, row)
                self.node(ident, "inlet", [row.get("air_inlet_node_name", "")], name, humidity=True)
                self.node(ident, "outlet", [row.get("air_outlet_node_name", "")], name, humidity=True)
            elif e["category"] == "fan":
                self.read(ident, "power_w", "W", "Fan Electricity Rate", name, f"{name} electric power")
                self.read(ident, "flow_kg_s", "kg/s", "Fan Air Mass Flow Rate", name, f"{name} air flow")
            elif e["category"] in PLANT:
                electric, output, leaf, text = PLANT[e["category"]]
                if row.get("fuel_type", "electricity").casefold() == "electricity":
                    self.read(ident, "power_w", "W", electric, name, f"{name} electric power")
                else:
                    self.fuel(ident, row, "Boiler", name)
                if output:
                    self.read(ident, leaf, "W", output, name, f"{name} {text}")
            elif e["category"] == "zone unit":
                self.node(ident, "outlet", [row.get("air_outlet_node_name", "")], name)
                if (act := self.schedule(row.get("availability_schedule_name", ""))):
                    self.write(ident, "enable", None, act, f"{name} enable", 0, 1, integer=True)
        managers = [(i, self.model.row(i)) for i in self.model.all("SetpointManager:Scheduled")]
        for ident, row in self.loops:
            name = self.equipment[ident]["name"]
            self.node(ident, "supply", self.equipment[ident]["outlets"][:1], name, humidity=True)
            self.node(ident, "return", [row["demand_side_outlet_node_name"]], name)
            self.read(ident, "outdoor_air_kg_s", "kg/s", "Air System Outdoor Air Mass Flow Rate", name, f"{name} outdoor air flow")
            fans = [i for i, (item, _) in self.rows.items() if self.equipment[i]["category"] == "fan" and self.root(i) == ident]
            names = {self.model.row(self.rows[f][0]).get("availability_schedule_name", "") for f in fans}
            act = self.schedule(names.pop()) if len(names) == 1 else None
            if act:
                self.write(ident, "enable", None, act, f"{name} enable", 0, 1, integer=True)
            else:
                self.notes.append(f"{name} has no enable point, because its fan schedule is missing or other objects use it too")
            nodes = {n.casefold() for n in [*self.equipment[ident]["outlets"], *self.expand(row["demand_side_inlet_node_names"]),
                                            *[o for i in self.rows if self.root(i) == ident for o in self.equipment[i]["outlets"]]]}
            for item, m in managers:
                if m["control_variable"].casefold() == "temperature" and nodes & {n.casefold() for n in self.expand(m["setpoint_node_or_nodelist_name"])} and (act := self.schedule(m["schedule_name"])):
                    kind = next((k for k in ("cooling", "heating") if k in item.get(0).casefold()), slug(item.get(0)))
                    self.write(ident, f"{kind}_supply_setpoint_c", "degC", act, f"{item.get(0)}", 5, 50)
        surfaces = [s for z in self.zones.values() for s in z["surfaces"]]
        for item in self.model.all("PlantLoop", "CondenserLoop"):
            row, name, ident = self.model.row(item), item.get(0), self.ident("plant loop", item.get(0), item.kind)
            side = "plant_side" if item.kind.casefold() == "plantloop" else "condenser_side"
            self.equipment[ident] = {"id": ident, "category": "plant loop", "type": item.kind, "name": name, "parent": None, "serves": [], "inlets": [], "outlets": []}
            low, high = (number(row.get(f"{end}_loop_temperature", "")) for end in ("minimum", "maximum"))
            for leaf, text, node in (("supply", "water to the building", row[f"{side}_outlet_node_name"]), ("return", "water from the building", row[f"{side}_inlet_node_name"])):
                if node:
                    point = self.read(ident, f"{leaf}_temp_c", "degC", "System Node Temperature", node, f"{name} {text}, temperature")
                    if low is not None and high is not None:
                        self.points[point]["limits_c"] = [float(low), float(high)]
                    self.read(ident, f"{leaf}_flow_kg_s", "kg/s", "System Node Mass Flow Rate", node, f"{name} {text}, flow")
        faces = self.faces
        if faces is None:
            faces = [{"name": s, "sides": ("inside", "outside")} for s in surfaces] if len(surfaces) <= AUTO_SURFACES else []
            if not faces and surfaces:
                self.notes.append(f"{len(surfaces)} surfaces are more than {AUTO_SURFACES}, so none has points until somebody chooses")
        for face in faces:
            owner = self.ident("surface", face["name"])
            for side in face["sides"]:
                self.read(owner, f"{side}_temp_c", "degC", f"Surface {side.title()} Face Temperature", face["name"], f"{face['name']} {side} face")

    def fuel(self, ident: str, row: Mapping[str, Any], part: str, name: str) -> None:
        """What a part burns, when it does."""
        kind = str(row.get("fuel_type") or "")
        if kind and kind.casefold() != "electricity":
            self.read(ident, "fuel_w", "W", f"{part} {kind} Rate", name, f"{name} {kind}")

    def water(self, ident: str, item: Item, row: Mapping[str, Any]) -> None:
        """The water through a coil, with what its largest flow is called, so that a page can say how far the valve is open."""
        if (node := row.get("water_inlet_node_name")):
            point = self.read(ident, "water_flow_kg_s", "kg/s", "System Node Mass Flow Rate", node, f"{item.get(0)} water flow")
            most = number(str(row.get("design_water_flow_rate") or row.get("maximum_water_flow_rate") or ""))
            self.points[point] |= {"coil": [item.kind, item.get(0)], "most_m3_s": most}

    def root(self, ident: str) -> str:
        while (up := self.equipment[ident]["parent"]) is not None:
            ident = up
        return ident

    def node(self, owner: str, name: str, nodes: list[str], label: str, humidity: bool = False) -> None:
        if nodes and nodes[0]:
            self.read(owner, f"{name}_temp_c", "degC", "System Node Temperature", nodes[0], f"{label} {name} air temperature")
            self.read(owner, f"{name}_flow_kg_s", "kg/s", "System Node Mass Flow Rate", nodes[0], f"{label} {name} air flow")
            if humidity:
                self.read(owner, f"{name}_humidity_ratio", "kg/kg", "System Node Humidity Ratio", nodes[0], f"{label} {name} humidity ratio")


def build(model: Model, faces: Iterable[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """faces: the surfaces with points, from selection.resolve(). None is the choice `auto`."""
    if model.sch is None:
        raise ValueError("the building graph needs Energy+.schema.epJSON of the installed EnergyPlus")
    b = _Builder(model, faces)
    for step in (b.add_zones, b.add_thermostats, b.add_equipment, b.add_zone_links, b.add_loops, b.add_points):
        step()
    building: Item | None = model.one("Building")
    keep = lambda d: {k: v for k, v in d.items() if v not in (None, [], "")}
    return {"format": FORMAT, "building": building.get(0) if building else None, "zones": [keep(z) for z in b.zones.values()],
            "equipment": [keep(e) for e in b.equipment.values()], "connections": b.connections(), "points": list(b.points.values()), "notes": b.notes}
