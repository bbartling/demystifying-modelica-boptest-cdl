# Lesson 11 · Chiller

[Lesson 11 overview](README.md) | [Full generated list](POINTS_LIST.md)

Electric chillers cool the chilled-water loop and reject heat to outdoor air (air-cooled) or to a condenser-water loop and cooling tower (water-cooled). The examples use `Chiller:Electric` (air-cooled in `5ZoneAirCooled`, water-cooled in `CoolingTower_TwoSpeed`), `Chiller:Electric:ReformulatedEIR`, `Chiller:Electric:EIR` and `Chiller:ConstantCOP`.

Verified on EnergyPlus 26.1.0: **25 readable** and **12 writable** handles below, each resolved (handle ≥ 0) in the shipped examples `5ZoneAirCooled`, `AirCooledElectricChiller`, `RefBldgLargeOfficeNew2004_Chicago`, `5ZoneVAV-Pri-SecLoop`. `Keys in source` counts how many keys carry that variable or actuator in the source example.

## Readable vs writable matrix

### Readable points

| BAS point | Python API call | API data | Variable or meter name | Key | Units | Keys in source | Source example | Notes |
|---|---|---|---|---|---|---:|---|---|
| Air-cooled chiller evaporator outlet (CHWS) temperature | `get_variable_value` | Output:Variable | `Chiller Evaporator Outlet Temperature` | `CENTRAL CHILLER` | C | 1 | `5ZoneAirCooled` | - |
| Air-cooled chiller evaporator inlet (CHWR) temperature | `get_variable_value` | Output:Variable | `Chiller Evaporator Inlet Temperature` | `CENTRAL CHILLER` | C | 1 | `5ZoneAirCooled` | - |
| Air-cooled chiller evaporator flow | `get_variable_value` | Output:Variable | `Chiller Evaporator Mass Flow Rate` | `CENTRAL CHILLER` | kg/s | 1 | `5ZoneAirCooled` | - |
| Air-cooled chiller cooling rate | `get_variable_value` | Output:Variable | `Chiller Evaporator Cooling Rate` | `CENTRAL CHILLER` | W | 1 | `5ZoneAirCooled` | - |
| Air-cooled chiller condenser inlet (outdoor air) temperature | `get_variable_value` | Output:Variable | `Chiller Condenser Inlet Temperature` | `CENTRAL CHILLER` | C | 1 | `5ZoneAirCooled` | - |
| Air-cooled chiller condenser heat rejection | `get_variable_value` | Output:Variable | `Chiller Condenser Heat Transfer Rate` | `CENTRAL CHILLER` | W | 1 | `5ZoneAirCooled` | - |
| Air-cooled chiller power | `get_variable_value` | Output:Variable | `Chiller Electricity Rate` | `CENTRAL CHILLER` | W | 1 | `5ZoneAirCooled` | - |
| Air-cooled chiller COP | `get_variable_value` | Output:Variable | `Chiller COP` | `CENTRAL CHILLER` | W/W | 1 | `5ZoneAirCooled` | - |
| Chiller nominal capacity | `get_internal_variable_value` | Internal variable | `Chiller Nominal Capacity` | `CENTRAL CHILLER` | W | 1 | `5ZoneAirCooled` | Internal variable |
| Second air-cooled chiller (BIG CHILLER) COP | `get_variable_value` | Output:Variable | `Chiller COP` | `BIG CHILLER` | W/W | 2 | `AirCooledElectricChiller` | - |
| Constant-COP chiller evaporator outlet temperature | `get_variable_value` | Output:Variable | `Chiller Evaporator Outlet Temperature` | `LITTLE CHILLER` | C | 2 | `AirCooledElectricChiller` | - |
| Constant-COP chiller power | `get_variable_value` | Output:Variable | `Chiller Electricity Rate` | `LITTLE CHILLER` | W | 2 | `AirCooledElectricChiller` | - |
| Water-cooled chiller part load ratio | `get_variable_value` | Output:Variable | `Chiller Part Load Ratio` | `COOLSYS1 CHILLER 1` | - | 2 | `RefBldgLargeOfficeNew2004_Chicago` | Reformulated EIR chiller |
| Water-cooled chiller cycling ratio | `get_variable_value` | Output:Variable | `Chiller Cycling Ratio` | `COOLSYS1 CHILLER 1` | - | 2 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Water-cooled chiller condenser inlet temperature | `get_variable_value` | Output:Variable | `Chiller Condenser Inlet Temperature` | `COOLSYS1 CHILLER 1` | C | 2 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Water-cooled chiller condenser outlet temperature | `get_variable_value` | Output:Variable | `Chiller Condenser Outlet Temperature` | `COOLSYS1 CHILLER 1` | C | 2 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Water-cooled chiller condenser flow | `get_variable_value` | Output:Variable | `Chiller Condenser Mass Flow Rate` | `COOLSYS1 CHILLER 1` | kg/s | 2 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Water-cooled chiller EIR part-load modifier | `get_variable_value` | Output:Variable | `Chiller EIR Part Load Modifier Multiplier` | `COOLSYS1 CHILLER 1` | - | 2 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Water-cooled chiller evaporator outlet temperature | `get_variable_value` | Output:Variable | `Chiller Evaporator Outlet Temperature` | `COOLSYS1 CHILLER 1` | C | 2 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Water-cooled chiller power | `get_variable_value` | Output:Variable | `Chiller Electricity Rate` | `COOLSYS1 CHILLER 1` | W | 2 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Primary/secondary plant chiller part load ratio | `get_variable_value` | Output:Variable | `Chiller Part Load Ratio` | `MAIN CHILLER` | - | 1 | `5ZoneVAV-Pri-SecLoop` | EIR chiller |
| Primary/secondary plant chiller COP | `get_variable_value` | Output:Variable | `Chiller COP` | `MAIN CHILLER` | W/W | 1 | `5ZoneVAV-Pri-SecLoop` | - |
| Chiller outlet setpoint | `get_variable_value` | Output:Variable | `System Node Setpoint Temperature` | `CENTRAL CHILLER OUTLET NODE` | C | 85 | `5ZoneAirCooled` | - |
| Chillers: cooling energy transfer meter | `get_meter_value` | Output:Meter | `Chillers:EnergyTransfer` | - | J | 118 | `5ZoneAirCooled` | - |
| Cooling electricity meter | `get_meter_value` | Output:Meter | `Cooling:Electricity` | - | J | 118 | `5ZoneAirCooled` | - |

### Writable points

| BAS point | Component type | Control type | Actuator key | Units | Keys in source | Source example | Safe write note |
|---|---|---|---|---|---:|---|---|
| Chiller on/off supervision | `Plant Component Chiller:Electric` | `On/Off Supervisory` | `CENTRAL CHILLER` | fraction | 1 | `5ZoneAirCooled` | Supervisory; not a capacity command |
| Chiller outlet temperature setpoint | `System Node Setpoint` | `Temperature Setpoint` | `CENTRAL CHILLER OUTLET NODE` | C | 85 | `5ZoneAirCooled` | Effective: Central Chiller Setpoint Manager |
| CHW temperature schedule | `Schedule:Compact` | `Schedule Value` | `CW LOOP TEMP SCHEDULE` | - | 22 | `5ZoneAirCooled` | Preferred chilled-water setpoint handle |
| CHW pump availability schedule | `Schedule:Compact` | `Schedule Value` | `COOLINGPUMPAVAILSCHED` | - | 22 | `5ZoneAirCooled` | - |
| Big chiller outlet setpoint | `System Node Setpoint` | `Temperature Setpoint` | `BIG CHILLER OUTLET NODE` | C | 61 | `AirCooledElectricChiller` | - |
| Constant-COP chiller on/off supervision | `Plant Component Chiller:ConstantCOP` | `On/Off Supervisory` | `LITTLE CHILLER` | fraction | 1 | `AirCooledElectricChiller` | - |
| Big chiller on/off supervision | `Plant Component Chiller:Electric` | `On/Off Supervisory` | `BIG CHILLER` | fraction | 1 | `AirCooledElectricChiller` | - |
| Water-cooled chiller 1 on/off supervision | `Plant Component Chiller:Electric:ReformulatedEIR` | `On/Off Supervisory` | `COOLSYS1 CHILLER 1` | fraction | 2 | `RefBldgLargeOfficeNew2004_Chicago` | Staging handle for chiller 1 of 2 |
| Water-cooled chiller 2 on/off supervision | `Plant Component Chiller:Electric:ReformulatedEIR` | `On/Off Supervisory` | `COOLSYS1 CHILLER 2` | fraction | 2 | `RefBldgLargeOfficeNew2004_Chicago` | Staging handle for chiller 2 of 2 |
| Water-cooled chiller 1 outlet setpoint | `System Node Setpoint` | `Temperature Setpoint` | `COOLSYS1 SUPPLY EQUIPMENT OUTLET NODE 1` | C | 239 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office CHW schedule | `Schedule:Compact` | `Schedule Value` | `CW-LOOP-TEMP-SCHEDULE` | - | 26 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| EIR chiller on/off supervision | `Plant Component Chiller:Electric:EIR` | `On/Off Supervisory` | `MAIN CHILLER` | fraction | 1 | `5ZoneVAV-Pri-SecLoop` | - |

**Air-cooled vs water-cooled:** the air-cooled `CENTRAL CHILLER` in `5ZoneAirCooled` reports condenser inlet temperature and condenser heat rejection, but no condenser outlet temperature, condenser flow or part load ratio. Those appear on the water-cooled chillers. There is no chiller capacity or part-load actuator: the writable handles are on/off supervision and the leaving-water setpoint.

See [get_actuator_value vs set_actuator_value](README.md#get_actuator_value-vs-set_actuator_value) for what each call does.

## Python API snippet

~~~python
# RefBldgLargeOfficeNew2004_Chicago. Output variables must be requested BEFORE run_energyplus, otherwise their handle is -1.
ex = api.exchange
ex.request_variable(state, "Chiller Evaporator Outlet Temperature", "COOLSYS1 CHILLER 1")
ex.request_variable(state, "Chiller Part Load Ratio", "COOLSYS1 CHILLER 1")
ex.request_variable(state, "Chiller Electricity Rate", "COOLSYS1 CHILLER 1")
ex.request_variable(state, "Chiller COP", "COOLSYS1 CHILLER 1")
ex.request_variable(state, "Chiller Condenser Inlet Temperature", "COOLSYS1 CHILLER 1")

lwt = ex.get_variable_handle(state, "Chiller Evaporator Outlet Temperature", "COOLSYS1 CHILLER 1")
plr = ex.get_variable_handle(state, "Chiller Part Load Ratio", "COOLSYS1 CHILLER 1")
kw = ex.get_variable_handle(state, "Chiller Electricity Rate", "COOLSYS1 CHILLER 1")
cop = ex.get_variable_handle(state, "Chiller COP", "COOLSYS1 CHILLER 1")
ecwt = ex.get_variable_handle(state, "Chiller Condenser Inlet Temperature", "COOLSYS1 CHILLER 1")
ch2_off = ex.get_actuator_handle(state, "Plant Component Chiller:Electric:ReformulatedEIR",
                                 "On/Off Supervisory", "COOLSYS1 CHILLER 2")

ex.set_actuator_value(state, ch2_off, 0.0)          # supervisory off for chiller 2
print(ex.get_actuator_value(state, ch2_off))       # command echo
print(ex.get_variable_value(state, lwt), ex.get_variable_value(state, plr),
      ex.get_variable_value(state, kw), ex.get_variable_value(state, cop), ex.get_variable_value(state, ecwt))
ex.reset_actuator(state, ch2_off)
~~~


