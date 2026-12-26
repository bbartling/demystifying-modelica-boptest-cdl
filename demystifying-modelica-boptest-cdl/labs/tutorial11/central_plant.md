# Lesson 11 · Central plant

[Lesson 11 overview](README.md) | [Full generated list](POINTS_LIST.md)

The central plant moves chilled and hot water between the chillers, boilers and the AHU and zone coils. The examples use `PlantLoop`, `Pump:VariableSpeed` or `Pump:ConstantSpeed`, `Boiler:HotWater`, and in `5ZoneVAV-Pri-SecLoop` a primary/secondary chilled-water arrangement with common pipes.

Verified on EnergyPlus 26.1.0: **32 readable** and **15 writable** handles below, each resolved (handle ≥ 0) in the shipped examples `5ZoneAirCooled`, `RefBldgLargeOfficeNew2004_Chicago`, `5ZoneVAV-Pri-SecLoop`. `Keys in source` counts how many keys carry that variable or actuator in the source example.

## Readable vs writable matrix

### Readable points

| BAS point | Python API call | API data | Variable or meter name | Key | Units | Keys in source | Source example | Notes |
|---|---|---|---|---|---|---:|---|---|
| CHW loop supply temperature | `get_variable_value` | Output:Variable | `Plant Supply Side Outlet Temperature` | `CHILLED WATER LOOP` | C | 2 | `5ZoneAirCooled` | - |
| CHW loop return temperature | `get_variable_value` | Output:Variable | `Plant Supply Side Inlet Temperature` | `CHILLED WATER LOOP` | C | 2 | `5ZoneAirCooled` | - |
| CHW loop flow | `get_variable_value` | Output:Variable | `Plant Supply Side Inlet Mass Flow Rate` | `CHILLED WATER LOOP` | kg/s | 2 | `5ZoneAirCooled` | - |
| CHW loop cooling demand | `get_variable_value` | Output:Variable | `Plant Supply Side Cooling Demand Rate` | `CHILLED WATER LOOP` | W | 2 | `5ZoneAirCooled` | - |
| CHW loop unmet demand | `get_variable_value` | Output:Variable | `Plant Supply Side Unmet Demand Rate` | `CHILLED WATER LOOP` | W | 2 | `5ZoneAirCooled` | - |
| HW loop supply temperature | `get_variable_value` | Output:Variable | `Plant Supply Side Outlet Temperature` | `HOT WATER LOOP` | C | 2 | `5ZoneAirCooled` | - |
| HW loop return temperature | `get_variable_value` | Output:Variable | `Plant Supply Side Inlet Temperature` | `HOT WATER LOOP` | C | 2 | `5ZoneAirCooled` | - |
| HW loop flow | `get_variable_value` | Output:Variable | `Plant Supply Side Inlet Mass Flow Rate` | `HOT WATER LOOP` | kg/s | 2 | `5ZoneAirCooled` | - |
| HW loop heating demand | `get_variable_value` | Output:Variable | `Plant Supply Side Heating Demand Rate` | `HOT WATER LOOP` | W | 2 | `5ZoneAirCooled` | - |
| CHW pump flow | `get_variable_value` | Output:Variable | `Pump Mass Flow Rate` | `CW CIRC PUMP` | kg/s | 2 | `5ZoneAirCooled` | - |
| CHW pump power | `get_variable_value` | Output:Variable | `Pump Electricity Rate` | `CW CIRC PUMP` | W | 2 | `5ZoneAirCooled` | - |
| HW pump flow | `get_variable_value` | Output:Variable | `Pump Mass Flow Rate` | `HW CIRC PUMP` | kg/s | 2 | `5ZoneAirCooled` | - |
| HW pump power | `get_variable_value` | Output:Variable | `Pump Electricity Rate` | `HW CIRC PUMP` | W | 2 | `5ZoneAirCooled` | - |
| CHW pump maximum mass flow (design) | `get_internal_variable_value` | Internal variable | `Pump Maximum Mass Flow Rate` | `CW CIRC PUMP` | kg/s | 2 | `5ZoneAirCooled` | Internal variable; a command above it is clipped |
| Boiler outlet temperature | `get_variable_value` | Output:Variable | `Boiler Outlet Temperature` | `CENTRAL BOILER` | C | 1 | `5ZoneAirCooled` | - |
| Boiler inlet temperature | `get_variable_value` | Output:Variable | `Boiler Inlet Temperature` | `CENTRAL BOILER` | C | 1 | `5ZoneAirCooled` | - |
| Boiler heating rate | `get_variable_value` | Output:Variable | `Boiler Heating Rate` | `CENTRAL BOILER` | W | 1 | `5ZoneAirCooled` | - |
| Boiler gas rate | `get_variable_value` | Output:Variable | `Boiler NaturalGas Rate` | `CENTRAL BOILER` | W | 1 | `5ZoneAirCooled` | - |
| Boiler part load ratio | `get_variable_value` | Output:Variable | `Boiler Part Load Ratio` | `CENTRAL BOILER` | - | 1 | `5ZoneAirCooled` | - |
| Boiler efficiency | `get_variable_value` | Output:Variable | `Boiler Efficiency` | `CENTRAL BOILER` | - | 1 | `5ZoneAirCooled` | - |
| Primary CHW supply temperature | `get_variable_value` | Output:Variable | `Plant Supply Side Outlet Temperature` | `CHILLED WATER LOOP PRIMARY WATER LOOP` | C | 3 | `5ZoneVAV-Pri-SecLoop` | Primary/secondary plant |
| Secondary CHW loop supply temperature | `get_variable_value` | Output:Variable | `System Node Temperature` | `CHILLED WATER LOOP CHW SEC DEMAND INLET` | C | 101 | `5ZoneVAV-Pri-SecLoop` | - |
| Primary-to-secondary common pipe flow | `get_variable_value` | Output:Variable | `Plant Common Pipe Primary to Secondary Mass Flow Rate` | `CHILLED WATER LOOP PRIMARY WATER LOOP` | kg/s | 1 | `5ZoneVAV-Pri-SecLoop` | - |
| Secondary-to-primary common pipe flow | `get_variable_value` | Output:Variable | `Plant Common Pipe Secondary to Primary Mass Flow Rate` | `CHILLED WATER LOOP PRIMARY WATER LOOP` | kg/s | 1 | `5ZoneVAV-Pri-SecLoop` | - |
| Primary CHW pump flow (constant speed) | `get_variable_value` | Output:Variable | `Pump Mass Flow Rate` | `CHILLED WATER LOOP CHW PRI SUPPLY PUMP` | kg/s | 4 | `5ZoneVAV-Pri-SecLoop` | - |
| Secondary CHW pump flow (variable speed) | `get_variable_value` | Output:Variable | `Pump Mass Flow Rate` | `CHILLED WATER LOOP CHW SEC SUPPLY PUMP` | kg/s | 4 | `5ZoneVAV-Pri-SecLoop` | - |
| Secondary CHW pump power | `get_variable_value` | Output:Variable | `Pump Electricity Rate` | `CHILLED WATER LOOP CHW SEC SUPPLY PUMP` | W | 4 | `5ZoneVAV-Pri-SecLoop` | - |
| Large office CHW loop supply temperature | `get_variable_value` | Output:Variable | `Plant Supply Side Outlet Temperature` | `COOLSYS1` | C | 4 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office HW loop supply temperature | `get_variable_value` | Output:Variable | `Plant Supply Side Outlet Temperature` | `HEATSYS1` | C | 4 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Pumps: electricity meter | `get_meter_value` | Output:Meter | `Pumps:Electricity` | - | J | 118 | `5ZoneAirCooled` | - |
| Boilers: natural gas meter | `get_meter_value` | Output:Meter | `Boiler:Heating:NaturalGas` | - | J | 118 | `5ZoneAirCooled` | - |
| Chillers: cooling energy transfer meter | `get_meter_value` | Output:Meter | `Chillers:EnergyTransfer` | - | J | 118 | `5ZoneAirCooled` | - |

### Writable points

| BAS point | Component type | Control type | Actuator key | Units | Keys in source | Source example | Safe write note |
|---|---|---|---|---|---:|---|---|
| CHW pump flow | `Pump` | `Pump Mass Flow Rate` | `CW CIRC PUMP` | kg/s | 2 | `5ZoneAirCooled` | Clipped at the pump maximum |
| HW pump flow | `Pump` | `Pump Mass Flow Rate` | `HW CIRC PUMP` | kg/s | 2 | `5ZoneAirCooled` | Same actuator type as the large office probe, which writes HEATSYS1 PUMP |
| CHW loop supply temperature setpoint | `System Node Setpoint` | `Temperature Setpoint` | `CW SUPPLY OUTLET NODE` | C | 85 | `5ZoneAirCooled` | Effective: Chilled Water Loop Setpoint Manager |
| CHW supply temperature schedule | `Schedule:Compact` | `Schedule Value` | `CW LOOP TEMP SCHEDULE` | - | 22 | `5ZoneAirCooled` | Preferred CHW reset handle |
| HW loop supply temperature setpoint | `System Node Setpoint` | `Temperature Setpoint` | `HW SUPPLY OUTLET NODE` | C | 85 | `5ZoneAirCooled` | Effective: Hot Water Loop Setpoint Manager |
| HW supply temperature schedule | `Schedule:Compact` | `Schedule Value` | `HW LOOP TEMP SCHEDULE` | - | 22 | `5ZoneAirCooled` | Preferred HW reset handle |
| CHW loop on/off | `Plant Loop Overall` | `On/Off Supervisory` | `CHILLED WATER LOOP` | on/off | 2 | `5ZoneAirCooled` | on/off supervisory |
| HW loop on/off | `Plant Loop Overall` | `On/Off Supervisory` | `HOT WATER LOOP` | on/off | 2 | `5ZoneAirCooled` | - |
| CHW pump on/off supervision | `Plant Component Pump:VariableSpeed` | `On/Off Supervisory` | `CW CIRC PUMP` | fraction | 2 | `5ZoneAirCooled` | - |
| Boiler on/off supervision | `Plant Component Boiler:HotWater` | `On/Off Supervisory` | `CENTRAL BOILER` | fraction | 1 | `5ZoneAirCooled` | - |
| Plant availability schedule | `Schedule:Compact` | `Schedule Value` | `PLANTONSCHED` | - | 22 | `5ZoneAirCooled` | - |
| Secondary CHW pump flow | `Pump` | `Pump Mass Flow Rate` | `CHILLED WATER LOOP CHW SEC SUPPLY PUMP` | kg/s | 4 | `5ZoneVAV-Pri-SecLoop` | - |
| Primary CHW supply setpoint | `System Node Setpoint` | `Temperature Setpoint` | `CHILLED WATER LOOP CHW PRI SUPPLY OUTLET` | C | 101 | `5ZoneVAV-Pri-SecLoop` | - |
| Large office CHW reset schedule | `Schedule:Compact` | `Schedule Value` | `CW-LOOP-TEMP-SCHEDULE` | - | 26 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office HW reset schedule | `Schedule:Compact` | `Schedule Value` | `HW-LOOP-TEMP-SCHEDULE` | - | 26 | `RefBldgLargeOfficeNew2004_Chicago` | - |

**Setpoint or schedule:** a loop supply temperature setpoint is placed by a setpoint manager that reads a schedule, so writing the schedule (`CW LOOP TEMP SCHEDULE`, `HW LOOP TEMP SCHEDULE`) is the clean reset handle. `5ZoneVAV-Pri-SecLoop` resets hot water with `SetpointManager:OutdoorAirReset`. None of the scanned examples contains a plant water-to-water heat exchanger; `CoolingTower_VariableSpeed` has an air-to-air heat recovery exchanger, `Heat Exchanger Sensible Heating Rate` at key `HEAT EXCHANGER ASSISTING COOLING COIL`.

See [get_actuator_value vs set_actuator_value](README.md#get_actuator_value-vs-set_actuator_value) for what each call does. Chillers and cooling towers have their own pages: [chiller](chiller.md), [cooling tower](cooling_tower.md).

## Python API snippet

~~~python
# 5ZoneAirCooled. Output variables must be requested BEFORE run_energyplus, otherwise their handle is -1.
ex = api.exchange
ex.request_variable(state, "Plant Supply Side Outlet Temperature", "CHILLED WATER LOOP")
ex.request_variable(state, "Plant Supply Side Inlet Temperature", "CHILLED WATER LOOP")
ex.request_variable(state, "Plant Supply Side Inlet Mass Flow Rate", "CHILLED WATER LOOP")
ex.request_variable(state, "Boiler Part Load Ratio", "CENTRAL BOILER")

chw_sup = ex.get_variable_handle(state, "Plant Supply Side Outlet Temperature", "CHILLED WATER LOOP")
chw_ret = ex.get_variable_handle(state, "Plant Supply Side Inlet Temperature", "CHILLED WATER LOOP")
chw_flow = ex.get_variable_handle(state, "Plant Supply Side Inlet Mass Flow Rate", "CHILLED WATER LOOP")
boiler_plr = ex.get_variable_handle(state, "Boiler Part Load Ratio", "CENTRAL BOILER")
pump_max = ex.get_internal_variable_handle(state, "Pump Maximum Mass Flow Rate", "CW CIRC PUMP")
chw_sched = ex.get_actuator_handle(state, "Schedule:Compact", "Schedule Value", "CW LOOP TEMP SCHEDULE")
hw_pump = ex.get_actuator_handle(state, "Pump", "Pump Mass Flow Rate", "HW CIRC PUMP")

ex.set_actuator_value(state, chw_sched, 7.0)        # chilled-water reset to 7 C
print(ex.get_actuator_value(state, chw_sched))      # command echo
print(ex.get_variable_value(state, chw_sup), ex.get_variable_value(state, chw_ret),
      ex.get_variable_value(state, chw_flow), ex.get_variable_value(state, boiler_plr),
      ex.get_internal_variable_value(state, pump_max))
ex.reset_actuator(state, chw_sched)
~~~


