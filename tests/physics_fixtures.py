"""Six small buildings for questions about physics, made from the synthetic two-zone model. Material data are invented for the tests and describe no product.

COMPLETE models simulate in EnergyPlus 26.1. INCOMPLETE ones are for reading only: something that EnergyPlus needs is missing on purpose.
"""
from __future__ import annotations

from repo_paths import APP

TWO_ZONE = (APP / "examples" / "two_zone" / "two_zone.idf").read_text(encoding="utf-8")
CTF, EMPD, CONDFD, HAMT = "ConductionTransferFunction", "MoisturePenetrationDepthConductionTransferFunction", "ConductionFiniteDifference", "CombinedHeatAndMoistureFiniteElement"
PCM = """
Material, Melting Board, MediumRough, 0.02, 0.2, 800, 2000;
Construction, Melting Wall, Insulated Panel, Melting Board, Gypsum;
"""
CURVE = "MaterialProperty:PhaseChange, Melting Board, 0.0, -20, 0.1, 20, 80000, 24, 180000, 60, 252000;\n"
WINDOW = """
WindowMaterial:SimpleGlazingSystem, Test Glass, 2.5, 0.4;
Construction, Test Window, Test Glass;
FenestrationSurface:Detailed, Zone A Glass, Window, Test Window, Zone A South, , , , 1, 4, 1,0,2.5, 1,0,0.8, 9,0,0.8, 9,0,2.5;
"""
SORPTION = "MaterialProperty:MoisturePenetrationDepth:Settings, {name}, 10, 0.0069, 0.9066, 0.0404, 22.1121, 0.002, 0.012, 0, 0;\n"
ROOM = "RoomAirModelType, Layers of A, Zone A, ThreeNodeDisplacementVentilation, Direct;\n"
ROOM_SETTINGS = "RoomAirSettings:ThreeNodeDisplacementVentilation, Zone A, Always On, 1, 1.1, 1.1, 0.3;\n"
RADIANT = """
Construction, Heated Floor, Concrete, Gypsum;
ZoneHVAC:LowTemperatureRadiant:Electric, Floor Heat A, Always On, Zone A, Zone A Floor, HeatingDesignCapacity, 2000, , , MeanAirTemperature, HalfFlowPower, 2, HVACTemplate-Always 21;
"""
SOURCE = "ConstructionProperty:InternalHeatSource, Pipes, Heated Floor, 1, 1, 1, 0.15;\n"
METHOD = "SurfaceProperty:HeatTransferAlgorithm, {surface}, {method};\n"


def wall(text: str, name: str, new: str) -> str:
    """The same surface with another construction."""
    from twin_server import idf
    m = idf.Model(text)
    return m.set(next(i for i in m.all("BuildingSurface:Detailed") if i.get(0) == name), 2, new).text


melting = wall(TWO_ZONE + PCM, "Zone A South", "Melting Wall")
EVERY_INSIDE = "".join(SORPTION.format(name=n) for n in ("Gypsum", "Concrete"))


def served(text: str) -> str:
    """The radiant unit in the list of equipment of its zone, after the terminal."""
    from twin_server import idf
    m = idf.Model(text)
    c = next(i for i in m.all("ZoneHVAC:EquipmentConnections") if i.get(0) == "Zone A")
    item = next(i for i in m.all("ZoneHVAC:EquipmentList") if i.get(0) == c.get(1))
    fields = [*item.fields[:8], *[""] * (8 - len(item.fields)), "ZoneHVAC:LowTemperatureRadiant:Electric", "Floor Heat A", "2", "2"]
    from_, to = item.start, item.end
    return m.splice(from_, to, idf.render(item.kind, fields)).text


heated = served(wall(TWO_ZONE + RADIANT, "Zone A Floor", "Heated Floor"))
COMPLETE = {
    "high_mass": TWO_ZONE,
    "phase_change": melting + CURVE + METHOD.format(surface="Zone A South", method=CONDFD),
    "radiant_slab": heated + SOURCE,
    "overhead_vav": TWO_ZONE + WINDOW,
    "moisture": TWO_ZONE + EVERY_INSIDE + METHOD.format(surface="Zone A South", method=EMPD) + METHOD.format(surface="Zone B North", method=EMPD),
    "room_air": TWO_ZONE + ROOM + ROOM_SETTINGS,
}
INCOMPLETE = {
    "phase_change": melting + CURVE,  # transfer functions take the board as a normal one
    "radiant_slab": heated,  # no place for the heat in the construction
    "moisture": TWO_ZONE + METHOD.format(surface="Zone A South", method=HAMT),
    "room_air": TWO_ZONE + ROOM,
}
