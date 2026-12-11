"""Build the Lesson 00 box as an OpenStudio model, optionally with a roof, window and door.

Run it with the Python that ships inside the OpenStudio CLI, so no pip install is needed:

    openstudio execute_python_script build_model.py <box|house|freefloat> <epw> <out_dir> [days]

box       = Lesson 00's calibrated box: flat roof, no windows. ACH and lighting come
            from ../tutorial00/results/best_model.json (the Lesson 00 winner) when it
            exists, otherwise from house.json (0.40 ACH, 8 W/m2).
house     = the same box plus a gable roof over an unconditioned attic, one south
            window and one north door. The ceiling keeps the RSI 3.5 insulation.
freefloat = the house with no HVAC, no thermostat and no lights or plugs, run for
            the first [days] days of January with hourly temperatures. Lessons 02
            and 03 use it as their EnergyPlus reference.

All other numbers come from labs/house.json, the one building used by every lesson.
"""
import json
import sys
from pathlib import Path

import openstudio

VARIANT, EPW, OUT = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
DAYS = int(sys.argv[4]) if len(sys.argv) > 4 else 14
HOUSE = json.loads((Path(__file__).resolve().parent.parent / "house.json").read_text(encoding="utf-8"))
L, W, H = HOUSE["length_m"], HOUSE["width_m"], HOUSE["height_m"]   # Lesson 00 box, metres
RIDGE = HOUSE["ridge_height_m"]   # ridge height above the ceiling, metres
ACH, LIGHTS, EQUIP = HOUSE["infiltration_ach"], HOUSE["lights_w_m2"], HOUSE["equipment_w_m2"]

# Hand-off from Lesson 00: use the winning calibrated model when Lesson 00 wrote one,
# otherwise keep the house.json defaults (0.40 ACH, 8 W/m2).
BEST = Path(__file__).resolve().parent.parent / "tutorial00" / "results" / "best_model.json"
if BEST.exists():
    best = json.loads(BEST.read_text(encoding="utf-8"))
    ACH, LIGHTS = float(best["infiltration_ach"]), float(best["lighting_w_per_m2"])
    passed = best.get("gl14_pass", "unknown")
    passed = str(passed) if isinstance(passed, str) else str(bool(passed))
    runs = f", {best['n_runs']} runs" if best.get("n_runs") else ""
    banner = (f"Loaded winning Tutorial 0 model ({best.get('method', 'unknown method')}{runs}): "
              f"{ACH:.3f} ACH, {LIGHTS:.2f} W/m2, GL14 pass={passed}")
else:
    banner = (f"No Tutorial 0 best_model.json found, using house.json defaults: "
              f"{ACH:.3f} ACH, {LIGHTS:.2f} W/m2")
print("=" * (len(banner) + 4))
print(f"  {banner}")
print(f"  Applied to the {VARIANT} model" + (" (infiltration only; freefloat has no lights)" if VARIANT == "freefloat" else ""))
print("=" * (len(banner) + 4), flush=True)
WITH_ROOF = VARIANT in ("house", "freefloat")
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


wall = nomass(f"Wall RSI {HOUSE['wall_rsi']}", HOUSE["wall_rsi"])
roof_insulation = nomass(f"Roof or ceiling RSI {HOUSE['ceiling_rsi']}", HOUSE["ceiling_rsi"])
fc = HOUSE["floor_concrete"]
concrete = openstudio.model.StandardOpaqueMaterial(
    m, "MediumRough", fc["thickness_m"], fc["conductivity_w_mk"], fc["density_kg_m3"], fc["specific_heat_j_kgk"])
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

if VARIANT == "freefloat":
    # Free-floating: no HVAC and no internal gains, so only weather and sun drive the room.
    rp = m.getRunPeriod()
    rp.setBeginMonth(1)
    rp.setBeginDayOfMonth(1)
    rp.setEndMonth(1)
    rp.setEndDayOfMonth(DAYS)
    for var in ("Site Outdoor Air Drybulb Temperature", "Zone Mean Air Temperature",
                "Enclosure Windows Total Transmitted Solar Radiation Rate"):
        ov = openstudio.model.OutputVariable(var, m)
        ov.setReportingFrequency("Hourly")

if VARIANT != "freefloat":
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
    heat_sp.setValue(HOUSE["heating_setpoint_c"])
    cool_sp = openstudio.model.ScheduleConstant(m)
    cool_sp.setValue(HOUSE["cooling_setpoint_c"])
    tstat = openstudio.model.ThermostatSetpointDualSetpoint(m)
    tstat.setHeatingSetpointTemperatureSchedule(heat_sp)
    tstat.setCoolingSetpointTemperatureSchedule(cool_sp)
    zone.setThermostatSetpointDualSetpoint(tstat)

    ideal = openstudio.model.ZoneHVACIdealLoadsAirSystem(m)
    ideal.setDehumidificationControlType("None")
    ideal.setHeatingFuelType("NaturalGas")    # same fuels as Lesson 00
    ideal.setCoolingFuelType("Electricity")
    ideal.addToThermalZone(zone)

if WITH_ROOF:
    # Unconditioned attic under a gable roof. The ridge runs east-west.
    attic_zone = openstudio.model.ThermalZone(m)
    attic_zone.setName("ATTIC")
    attic = openstudio.model.Space(m)
    attic.setName("Attic")
    attic.setThermalZone(attic_zone)
    attic.setPartofTotalFloorArea(False)   # an attic is not floor area
    deck = nomass(f"Roof deck RSI {HOUSE['roof_deck_rsi']}", HOUSE["roof_deck_rsi"])
    gable = nomass(f"Gable end RSI {HOUSE['gable_rsi']}", HOUSE["gable_rsi"])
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
    vent.setAirChangesperHour(HOUSE["attic_vent_ach"])
    vent.setConstantTermCoefficient(1.0)
    vent.setTemperatureTermCoefficient(0.0)
    vent.setVelocityTermCoefficient(0.0)
    vent.setVelocitySquaredTermCoefficient(0.0)
    vent.setSchedule(m.alwaysOnContinuousSchedule())
    vent.setSpace(attic)

    win, dr = HOUSE["window"], HOUSE["door"]
    glass = openstudio.model.SimpleGlazing(m, win["u_w_m2k"], win["shgc"])   # U W/m2K, SHGC
    glass.setName(f"Double glazing U {win['u_w_m2k']} SHGC {win['shgc']}")
    glass.setVisibleTransmittance(win["vt"])
    window_c = construction("Window", glass)
    door_c = nomass(f"Door RSI {HOUSE['door_rsi']}", HOUSE["door_rsi"])
    surfaces = {s.nameString(): s for s in room.surfaces()}
    # Vertices counterclockwise seen from outside, starting upper left. The door sits
    # 2 cm above the floor edge so EnergyPlus sees it fully inside its wall.
    x0, x1 = L / 2 - win["width_m"] / 2, L / 2 + win["width_m"] / 2
    z0, z1 = win["sill_m"], win["sill_m"] + win["height_m"]
    window = openstudio.model.SubSurface([P(x0, 0, z1), P(x0, 0, z0), P(x1, 0, z0), P(x1, 0, z1)], m)
    window.setName("SouthWindow")
    window.setSubSurfaceType("FixedWindow")
    window.setSurface(surfaces["SouthWall"])
    window.setConstruction(window_c)
    x0, x1 = L / 2 - dr["width_m"] / 2, L / 2 + dr["width_m"] / 2
    z0, z1 = dr["bottom_m"], dr["bottom_m"] + dr["height_m"]
    door = openstudio.model.SubSurface([P(x1, W, z1), P(x1, W, z0), P(x0, W, z0), P(x0, W, z1)], m)
    door.setName("NorthDoor")
    door.setSubSurfaceType("Door")
    door.setSurface(surfaces["NorthWall"])
    door.setConstruction(door_c)

for meter in ("Electricity:Facility", "NaturalGas:Facility", "Cooling:Electricity",
              "Heating:NaturalGas", "InteriorLights:Electricity", "InteriorEquipment:Electricity"):
    if VARIANT == "freefloat":
        break     # nothing is metered in a free-floating house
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
