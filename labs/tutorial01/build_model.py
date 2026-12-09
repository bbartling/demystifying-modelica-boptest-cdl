"""Build the Lesson 00 box as an OpenStudio model, optionally with a roof, window and door.

Run it with the Python that ships inside the OpenStudio CLI, so no pip install is needed:

    openstudio execute_python_script build_model.py <box|house> <epw> <out_dir>

box   = Lesson 00's calibrated box (0.40 ACH, 8 W/m2): flat roof, no windows.
house = the same box plus a gable roof over an unconditioned attic, one south
        window and one north door. The ceiling keeps the RSI 3.5 insulation.
"""
import json
import sys
from pathlib import Path

import openstudio

VARIANT, EPW, OUT = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
L, W, H = 10.0, 8.0, 3.0      # Lesson 00 box, metres
RIDGE = 2.0                   # ridge height above the ceiling, metres
ACH, LIGHTS, EQUIP = 0.40, 8.0, 6.0
P = openstudio.Point3d

m = openstudio.model.Model()
openstudio.model.WeatherFile.setWeatherFile(m, openstudio.EpwFile(openstudio.path(str(EPW))))
m.getTimestep().setNumberOfTimestepsPerHour(4)
sc = m.getSimulationControl()
sc.setDoZoneSizingCalculation(False)
sc.setDoSystemSizingCalculation(False)
sc.setDoPlantSizingCalculation(False)
sc.setRunSimulationforSizingPeriods(False)
sc.setRunSimulationforWeatherFileRunPeriods(True)


def nomass(name, rsi):
    mat = openstudio.model.MasslessOpaqueMaterial(m, "Rough", rsi)
    mat.setName(name)
    mat.setThermalAbsorptance(0.9)
    mat.setSolarAbsorptance(0.7)
    mat.setVisibleAbsorptance(0.7)
    return construction(name, mat)


def construction(name, *layers):
    c = openstudio.model.Construction(m)
    c.setName(name)
    c.setLayers(list(layers))
    return c


wall = nomass("Wall RSI 2.0", 2.0)
roof_insulation = nomass("Roof or ceiling RSI 3.5", 3.5)
concrete = openstudio.model.StandardOpaqueMaterial(m, "MediumRough", 0.1, 1.73, 2240, 837)
concrete.setName("Concrete 100 mm")
floor = construction("Floor concrete", concrete)

# Conditioned room: the same 10 x 8 x 3 m box as Lesson 00.
zone = openstudio.model.ThermalZone(m)
zone.setName("ZONE ONE")
room = openstudio.model.Space.fromFloorPrint([P(0, 0, 0), P(0, W, 0), P(L, W, 0), P(L, 0, 0)], H, m).get()
room.setName("Room")
room.setThermalZone(zone)
names = {(0, -1): "SouthWall", (1, 0): "EastWall", (0, 1): "NorthWall", (-1, 0): "WestWall"}
for s in room.surfaces():
    n = s.outwardNormal()
    if s.surfaceType() == "Floor":
        s.setName("Floor")
        s.setConstruction(floor)
        s.setOutsideBoundaryCondition("Adiabatic")
    elif s.surfaceType() == "RoofCeiling":
        s.setName("Roof" if VARIANT == "box" else "Ceiling")
        s.setConstruction(roof_insulation)
    else:
        s.setName(names[(round(n.x()), round(n.y()))])
        s.setConstruction(wall)

infil = openstudio.model.SpaceInfiltrationDesignFlowRate(m)
infil.setAirChangesperHour(ACH)
infil.setConstantTermCoefficient(1.0)
infil.setTemperatureTermCoefficient(0.0)
infil.setVelocityTermCoefficient(0.0)
infil.setVelocitySquaredTermCoefficient(0.0)
infil.setSchedule(m.alwaysOnContinuousSchedule())
infil.setSpace(room)

lights_def = openstudio.model.LightsDefinition(m)
lights_def.setWattsperSpaceFloorArea(LIGHTS)
lights_def.setReturnAirFraction(0.0)
lights_def.setFractionRadiant(0.2)
lights_def.setFractionVisible(0.2)
lights = openstudio.model.Lights(lights_def)
lights.setSchedule(m.alwaysOnContinuousSchedule())
lights.setSpace(room)

equip_def = openstudio.model.ElectricEquipmentDefinition(m)
equip_def.setWattsperSpaceFloorArea(EQUIP)
equip = openstudio.model.ElectricEquipment(equip_def)
equip.setSchedule(m.alwaysOnContinuousSchedule())
equip.setSpace(room)

heat_sp = openstudio.model.ScheduleConstant(m)
heat_sp.setValue(21.0)
cool_sp = openstudio.model.ScheduleConstant(m)
cool_sp.setValue(24.0)
tstat = openstudio.model.ThermostatSetpointDualSetpoint(m)
tstat.setHeatingSetpointTemperatureSchedule(heat_sp)
tstat.setCoolingSetpointTemperatureSchedule(cool_sp)
zone.setThermostatSetpointDualSetpoint(tstat)

ideal = openstudio.model.ZoneHVACIdealLoadsAirSystem(m)
ideal.setDehumidificationControlType("None")
ideal.setHeatingFuelType("NaturalGas")    # same fuels as Lesson 00
ideal.setCoolingFuelType("Electricity")
ideal.addToThermalZone(zone)

if VARIANT == "house":
    # Unconditioned attic under a gable roof. The ridge runs east-west.
    attic_zone = openstudio.model.ThermalZone(m)
    attic_zone.setName("ATTIC")
    attic = openstudio.model.Space(m)
    attic.setName("Attic")
    attic.setThermalZone(attic_zone)
    attic.setPartofTotalFloorArea(False)   # an attic is not floor area
    deck = nomass("Roof deck RSI 0.15", 0.15)
    gable = nomass("Gable end RSI 0.5", 0.5)
    top = H + RIDGE
    for name, kind, pts, cons in [
        ("AtticFloor", "Floor", [P(0, 0, H), P(0, W, H), P(L, W, H), P(L, 0, H)], roof_insulation),
        ("RoofSouth", "RoofCeiling", [P(0, 0, H), P(L, 0, H), P(L, W / 2, top), P(0, W / 2, top)], deck),
        ("RoofNorth", "RoofCeiling", [P(L, W, H), P(0, W, H), P(0, W / 2, top), P(L, W / 2, top)], deck),
        ("GableWest", "Wall", [P(0, W, H), P(0, 0, H), P(0, W / 2, top)], gable),
        ("GableEast", "Wall", [P(L, 0, H), P(L, W, H), P(L, W / 2, top)], gable),
    ]:
        s = openstudio.model.Surface(pts, m)
        s.setName(name)
        s.setSurfaceType(kind)
        s.setSpace(attic)
        s.setConstruction(cons)
    room.matchSurfaces(attic)     # Ceiling <-> AtticFloor become one interzone pair

    vent = openstudio.model.SpaceInfiltrationDesignFlowRate(m)
    vent.setName("Attic venting")
    vent.setAirChangesperHour(1.0)
    vent.setConstantTermCoefficient(1.0)
    vent.setTemperatureTermCoefficient(0.0)
    vent.setVelocityTermCoefficient(0.0)
    vent.setVelocitySquaredTermCoefficient(0.0)
    vent.setSchedule(m.alwaysOnContinuousSchedule())
    vent.setSpace(attic)

    glass = openstudio.model.SimpleGlazing(m, 2.8, 0.40)   # U W/m2K, SHGC
    glass.setName("Double glazing U 2.8 SHGC 0.40")
    glass.setVisibleTransmittance(0.6)
    window_c = construction("Window", glass)
    door_c = nomass("Door RSI 0.4", 0.4)
    surfaces = {s.nameString(): s for s in room.surfaces()}
    # Vertices counterclockwise seen from outside, starting upper left. The door sits
    # 2 cm above the floor edge so EnergyPlus sees it fully inside its wall.
    window = openstudio.model.SubSurface([P(3.5, 0, 2.4), P(3.5, 0, 0.9), P(6.5, 0, 0.9), P(6.5, 0, 2.4)], m)
    window.setName("SouthWindow")
    window.setSubSurfaceType("FixedWindow")
    window.setSurface(surfaces["SouthWall"])
    window.setConstruction(window_c)
    door = openstudio.model.SubSurface([P(5.5, W, 2.12), P(5.5, W, 0.02), P(4.5, W, 0.02), P(4.5, W, 2.12)], m)
    door.setName("NorthDoor")
    door.setSubSurfaceType("Door")
    door.setSurface(surfaces["NorthWall"])
    door.setConstruction(door_c)

for meter in ("Electricity:Facility", "NaturalGas:Facility", "Cooling:Electricity",
              "Heating:NaturalGas", "InteriorLights:Electricity", "InteriorEquipment:Electricity"):
    om = openstudio.model.OutputMeter(m)
    om.setName(meter)
    om.setReportingFrequency("Monthly")

OUT.mkdir(parents=True, exist_ok=True)
osm = OUT / f"{VARIANT}.osm"
m.save(openstudio.path(str(osm)), True)
idf = openstudio.energyplus.ForwardTranslator().translateModel(m)
idf.save(openstudio.path(str(OUT / f"{VARIANT}.idf")), True)
osw = {"seed_file": osm.name, "weather_file": str(EPW), "steps": []}
(OUT / f"{VARIANT}.osw").write_text(json.dumps(osw, indent=2), encoding="utf-8")

print(f"{VARIANT}: {len(m.getSurfaces())} surfaces, {len(m.getSubSurfaces())} subsurfaces, "
      f"{len(m.getThermalZones())} thermal zones")
for s in sorted(m.getSurfaces(), key=lambda x: x.nameString()):
    print(f"  {s.nameString():<11} {s.surfaceType():<11} {s.outsideBoundaryCondition():<9} "
          f"{s.grossArea():6.2f} m2 gross, {s.netArea():6.2f} m2 net")
for s in m.getSubSurfaces():
    print(f"  {s.nameString():<11} {s.subSurfaceType():<11} on {s.surface().get().nameString()}, {s.grossArea():.2f} m2")
print(f"Wrote {osm}")
