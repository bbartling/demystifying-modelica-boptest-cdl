"""Shared all-electric packaged terminal heat pump IDF for the little house.

One properly sized ZoneHVAC:PackagedTerminalHeatPump per conditioned zone (80 m² box
or Lesson 01 house). EnergyPlus runs DX heating/cooling, fan, and supplemental
electric heat — no IdealLoads and no natural gas.
"""
from __future__ import annotations

import re
from typing import NamedTuple


class HeatPumpIds(NamedTuple):
    unit_name: str
    supply_node: str
    return_node: str
    availability_schedule: str
    cdl_availability_schedule: str


IDS = HeatPumpIds(
    unit_name="Little House PTHP",
    supply_node="ZoneSupplyNode",
    return_node="ZoneReturnNode",
    availability_schedule="HeatPumpAvail",
    cdl_availability_schedule="CDLHeatPumpAvail",
)

# Matches historical IdealLoads actuator design mass flow (~0.263 kg/s at ~1.2 kg/m³).
SUPPLY_AIR_FLOW_M3_S = 0.22
COOLING_CAPACITY_W = 5000.0
HEATING_DX_CAPACITY_W = 5500.0
SUPPLEMENTAL_HEAT_W = 3500.0
DESIGN_FLOW_KG_S = 0.26332

# CDL forcing setpoints (°C) when only one mode is active.
FORCE_HEAT_HEAT_SP_C = 35.0
FORCE_HEAT_COOL_SP_C = 45.0
FORCE_COOL_HEAT_SP_C = 12.0
FORCE_COOL_COOL_SP_C = 20.0
IDLE_HEAT_SP_C = 10.0
IDLE_COOL_SP_C = 32.0


def cdl_operating_setpoints(heating_on: bool, cooling_on: bool) -> tuple[float, float, float]:
    """Map CDL Boolean calls to zone thermostat setpoints and heat-pump availability."""
    if heating_on and cooling_on:
        raise ValueError("heating and cooling cannot both be ON")
    if heating_on:
        return FORCE_HEAT_HEAT_SP_C, FORCE_HEAT_COOL_SP_C, 1.0
    if cooling_on:
        return FORCE_COOL_HEAT_SP_C, FORCE_COOL_COOL_SP_C, 1.0
    return IDLE_HEAT_SP_C, IDLE_COOL_SP_C, 0.0


def _curve_block() -> str:
    return """
Curve:Quadratic, LH_CoolCapFFF, 0.8, 0.2, 0.0, 0.5, 1.5;
Curve:Quadratic, LH_CoolEIRFFF, 1.1552, -0.1808, 0.0256, 0.5, 1.5;
Curve:Quadratic, LH_HeatCapFFF, 0.84, 0.16, 0.0, 0.5, 1.5;
Curve:Quadratic, LH_HeatEIRFFF, 1.3824, -0.4336, 0.0512, 0.5, 1.5;
Curve:Quadratic, LH_PLFCool, 0.85, 0.15, 0.0, 0.0, 1.0;
Curve:Quadratic, LH_PLFHeat, 0.85, 0.15, 0.0, 0.0, 1.0;
Curve:Cubic, LH_HeatCapFT,
  0.758746, 0.027558, 0.00014871, 0.0000034992, -20, 20, , , Temperature, Dimensionless;
Curve:Cubic, LH_HeatEIRFT,
  1.19248, -0.0300438, 0.00103745, -0.000023328, -20, 20, , , Temperature, Dimensionless;
Curve:Biquadratic, LH_CoolCapFT,
  0.942587793, 0.009543347, 0.000683770, -0.011042676, 0.000005249, -0.000009720,
  12.77778, 23.88889, 18.0, 46.11111, , , Temperature, Temperature, Dimensionless;
Curve:Biquadratic, LH_CoolEIRFT,
  0.342414409, 0.034885008, -0.000623700, 0.004977216, 0.000437951, -0.000728028,
  12.77778, 23.88889, 18.0, 46.11111, , , Temperature, Temperature, Dimensionless;
"""


def heat_pump_objects(
    zone_name: str = "ZONE ONE",
    equipment_list: str = "ZoneEquipment",
    *,
    supply_node: str | None = None,
    return_node: str | None = None,
) -> str:
    """IDF text for curves, coils, fan, OA mixer, PTHP, and equipment list."""
    supply = supply_node or IDS.supply_node
    ret = return_node or IDS.return_node
    p = IDS.unit_name.replace(" ", "")
    text = f"""
Schedule:Constant, CoilAlwaysOn, Fraction, 1.0;
Schedule:Constant, {IDS.cdl_availability_schedule}, Fraction, 1.0;

OutdoorAir:Node, {p}OAInNode;

OutdoorAir:Mixer, {p}OAMixer,
  {p}OAMixedNode, {p}OAInNode, {p}ExhaustNode, {ret};

Fan:OnOff, {p}SupplyFan,
  {IDS.cdl_availability_schedule},
  0.6,
  90,
  {SUPPLY_AIR_FLOW_M3_S:g},
  0.9,
  1.0,
  {p}OAMixedNode,
  {p}FanOutletNode,
  ,
  ,
  General;

Coil:Cooling:DX:SingleSpeed, {p}CoolCoil,
  CoilAlwaysOn, {COOLING_CAPACITY_W:g}, 0.75, 3.1, {SUPPLY_AIR_FLOW_M3_S:g},
  , 934.4, {p}FanOutletNode, {p}CoolOutletNode,
  LH_CoolCapFT, LH_CoolCapFFF, LH_CoolEIRFT, LH_CoolEIRFFF, LH_PLFCool;

Coil:Heating:DX:SingleSpeed, {p}DXHeatCoil,
  CoilAlwaysOn, {HEATING_DX_CAPACITY_W:g}, 2.75, {SUPPLY_AIR_FLOW_M3_S:g},
  , 934.4, {p}CoolOutletNode, {p}DXHeatOutletNode,
  LH_HeatCapFT, LH_HeatCapFFF, LH_HeatEIRFT, LH_HeatEIRFFF, LH_PLFHeat,
  , 2.0, , 5.0, 50.0, , 10.0, Resistive, TIMED, 0.166667, 2000;

Coil:Heating:Electric, {p}SuppHeatCoil,
  CoilAlwaysOn, 1.0, {SUPPLEMENTAL_HEAT_W:g},
  {p}DXHeatOutletNode, {supply};

ZoneHVAC:PackagedTerminalHeatPump, {IDS.unit_name},
  {IDS.cdl_availability_schedule}, {ret}, {supply},
  OutdoorAir:Mixer, {p}OAMixer,
  {SUPPLY_AIR_FLOW_M3_S:g}, {SUPPLY_AIR_FLOW_M3_S:g}, , ,
  0.0, 0.0, 0.0,
  Fan:OnOff, {p}SupplyFan,
  Coil:Heating:DX:SingleSpeed, {p}DXHeatCoil, 0.001,
  Coil:Cooling:DX:SingleSpeed, {p}CoolCoil, 0.001,
  Coil:Heating:Electric, {p}SuppHeatCoil,
  45.0, 10.0, BlowThrough, CoilAlwaysOn;

ZoneHVAC:EquipmentList,
  {equipment_list}, SequentialLoad,
  ZoneHVAC:PackagedTerminalHeatPump, {IDS.unit_name}, 1, 1;

ZoneHVAC:EquipmentConnections,
  {zone_name}, {equipment_list}, ZoneInletNodes, , ZoneAirNode, {ret};

NodeList, ZoneInletNodes, {supply};
{_curve_block().strip()}
"""
    return text.strip() + "\n"


def heat_pump_fields(idf_text: str) -> list[str]:
    """Parse the single PTHP object (name and supply outlet node)."""
    objects = []
    for raw in re.sub(r"!.*", "", idf_text).split(";"):
        fields = [part.strip() for part in raw.split(",")]
        if fields and fields[0].lower() == "zonehvac:packagedterminalheatpump":
            objects.append(fields)
    if len(objects) != 1 or len(objects[0]) < 5 or not objects[0][1] or not objects[0][4]:
        raise RuntimeError("Expected exactly one named PackagedTerminalHeatPump with a supply air outlet node")
    return objects[0]


def heat_pump_unit_name(idf_text: str) -> str:
    return heat_pump_fields(idf_text)[1]


def heat_pump_supply_node(idf_text: str) -> str:
    return heat_pump_fields(idf_text)[4]


def replace_ideal_loads_hvac(
    text: str,
    *,
    zone_name: str = "ZONE ONE",
    equipment_list: str | None = None,
) -> str:
    """Swap ZoneHVAC:IdealLoadsAirSystem objects for the shared PTHP template."""
    if "zonehvac:packagedterminalheatpump" in text.lower() and "idealloadsairsystem" not in text.lower():
        return text
    equip_list = equipment_list
    inlet_node = IDS.supply_node
    return_node = IDS.return_node
    conn_match = re.search(
        r"ZoneHVAC:EquipmentConnections\s*,\s*([^,]+)\s*,\s*([^,]+)\s*,\s*([^,]+)\s*,[^,]*,\s*([^,]+)\s*,\s*([^,;]+)",
        text,
        flags=re.IGNORECASE,
    )
    if conn_match:
        zone_name = conn_match.group(1).strip()
        equip_list = equip_list or conn_match.group(2).strip()
        inlet_node = _first_node_in_list(text, conn_match.group(3).strip()) or inlet_node
        return_node = conn_match.group(5).strip() or return_node
    if equip_list is None:
        equip_list = "ZoneEquipment"

    text = re.sub(
        r"ZoneHVAC:IdealLoadsAirSystem\s*,[^;]*;",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"ZoneHVAC:EquipmentList\s*,[^;]*;",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"ZoneHVAC:EquipmentConnections\s*,[^;]*;",
        "",
        text,
        flags=re.IGNORECASE,
    )
    fragment = heat_pump_objects(
        zone_name=zone_name,
        equipment_list=equip_list,
        supply_node=inlet_node,
        return_node=return_node,
    )
    insert_at = text.find("Output:Meter")
    if insert_at < 0:
        insert_at = text.find("Output:Variable")
    if insert_at < 0:
        text = text.rstrip() + "\n\n" + fragment
    else:
        text = text[:insert_at] + fragment + "\n\n" + text[insert_at:]
    return text


# EnergyPlus IDD field order after the object name (Fan:OnOff).
FAN_ONOFF_FIELDS_AFTER_NAME = (
    "availability_schedule",
    "fan_total_efficiency",
    "pressure_rise",
    "maximum_flow_rate",
    "motor_efficiency",
    "motor_in_air_stream_fraction",
    "air_inlet_node",
    "air_outlet_node",
)


def fan_onoff_fields(idf_text: str, fan_name: str | None = None) -> list[str]:
    """Return fields for one Fan:OnOff (type, name, then IDD order)."""
    hits = []
    for raw in re.sub(r"!.*", "", idf_text).split(";"):
        chunk = raw.strip()
        if not chunk:
            continue
        fields = [part.strip() for part in chunk.split(",")]
        if fields[0].lower() != "fan:onoff":
            continue
        if fan_name and (len(fields) < 2 or fields[1] != fan_name):
            continue
        hits.append(fields)
    if len(hits) != 1:
        raise RuntimeError(f"Expected one Fan:OnOff, found {len(hits)}")
    fields = hits[0]
    if len(fields) < 10:
        raise RuntimeError(f"Fan:OnOff has {len(fields)} fields, expected at least 10")
    return fields


def _first_node_in_list(text: str, list_name: str) -> str | None:
    pattern = re.compile(
        rf"NodeList\s*,\s*{re.escape(list_name)}\s*,\s*([^,;]+)",
        re.IGNORECASE,
    )
    match = pattern.search(text)
    return match.group(1).strip() if match else None