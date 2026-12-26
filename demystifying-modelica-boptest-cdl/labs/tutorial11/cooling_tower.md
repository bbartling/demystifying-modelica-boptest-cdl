# Lesson 11 · Cooling tower

[Lesson 11 overview](README.md) | [Full generated list](POINTS_LIST.md)

Cooling towers reject chiller condenser heat to outdoor air. The examples use `CoolingTower:SingleSpeed` (large office), `CoolingTower:TwoSpeed` and `CoolingTower:VariableSpeed`, on a `CondenserLoop`.

Verified on EnergyPlus 26.1.0: **25 readable** and **11 writable** handles below, each resolved (handle ≥ 0) in the shipped examples `RefBldgLargeOfficeNew2004_Chicago`, `CoolingTower_VariableSpeed`, `CoolingTower_TwoSpeed`, `CoolingTower_FluidBypass`. `Keys in source` counts how many keys carry that variable or actuator in the source example.

## Readable vs writable matrix

### Readable points

| BAS point | Python API call | API data | Variable or meter name | Key | Units | Keys in source | Source example | Notes |
|---|---|---|---|---|---|---:|---|---|
| Single-speed tower leaving water temperature | `get_variable_value` | Output:Variable | `Cooling Tower Outlet Temperature` | `TOWERWATERSYS COOLTOWER` | C | 1 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Single-speed tower entering water temperature | `get_variable_value` | Output:Variable | `Cooling Tower Inlet Temperature` | `TOWERWATERSYS COOLTOWER` | C | 1 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Tower water flow | `get_variable_value` | Output:Variable | `Cooling Tower Mass Flow Rate` | `TOWERWATERSYS COOLTOWER` | kg/s | 1 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Tower approach | `get_variable_value` | Output:Variable | `Cooling Tower Approach` | `TOWERWATERSYS COOLTOWER` | C | 1 | `RefBldgLargeOfficeNew2004_Chicago` | Leaving water minus outdoor wet bulb |
| Tower range | `get_variable_value` | Output:Variable | `Cooling Tower Range` | `TOWERWATERSYS COOLTOWER` | C | 1 | `RefBldgLargeOfficeNew2004_Chicago` | Entering minus leaving water |
| Tower fan power | `get_variable_value` | Output:Variable | `Cooling Tower Fan Electricity Rate` | `TOWERWATERSYS COOLTOWER` | W | 1 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Single-speed tower fan cycling ratio | `get_variable_value` | Output:Variable | `Cooling Tower Fan Cycling Ratio` | `TOWERWATERSYS COOLTOWER` | - | 1 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Tower heat rejection | `get_variable_value` | Output:Variable | `Cooling Tower Heat Transfer Rate` | `TOWERWATERSYS COOLTOWER` | W | 1 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Tower bypass fraction | `get_variable_value` | Output:Variable | `Cooling Tower Bypass Fraction` | `TOWERWATERSYS COOLTOWER` | - | 1 | `RefBldgLargeOfficeNew2004_Chicago` | Fluid bypass |
| Tower bypass fraction (bypass example) | `get_variable_value` | Output:Variable | `Cooling Tower Bypass Fraction` | `TOWERWATERSYS COOLTOWER` | - | 1 | `CoolingTower_FluidBypass` | - |
| Tower make-up water flow | `get_variable_value` | Output:Variable | `Cooling Tower Make Up Water Volume Flow Rate` | `TOWERWATERSYS COOLTOWER` | m3/s | 1 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Outdoor wet-bulb temperature | `get_variable_value` | Output:Variable | `Site Outdoor Air Wetbulb Temperature` | `ENVIRONMENT` | C | 1 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Condenser loop supply temperature | `get_variable_value` | Output:Variable | `Plant Supply Side Outlet Temperature` | `TOWERWATERSYS` | C | 4 | `RefBldgLargeOfficeNew2004_Chicago` | Follows outdoor wet bulb |
| Condenser water pump flow | `get_variable_value` | Output:Variable | `Pump Mass Flow Rate` | `TOWERWATERSYS PUMP` | kg/s | 4 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Condenser water pump power | `get_variable_value` | Output:Variable | `Pump Electricity Rate` | `TOWERWATERSYS PUMP` | W | 4 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Variable-speed tower air flow ratio | `get_variable_value` | Output:Variable | `Cooling Tower Air Flow Rate Ratio` | `CENTRAL TOWER` | - | 2 | `CoolingTower_VariableSpeed` | Fan speed proxy |
| Variable-speed tower fan part load ratio | `get_variable_value` | Output:Variable | `Cooling Tower Fan Part Load Ratio` | `CENTRAL TOWER` | - | 2 | `CoolingTower_VariableSpeed` | - |
| Variable-speed tower leaving water temperature | `get_variable_value` | Output:Variable | `Cooling Tower Outlet Temperature` | `CENTRAL TOWER` | C | 2 | `CoolingTower_VariableSpeed` | - |
| Second variable-speed tower fan power | `get_variable_value` | Output:Variable | `Cooling Tower Fan Electricity Rate` | `CENTRAL TOWER 2` | W | 2 | `CoolingTower_VariableSpeed` | Two towers in series |
| Variable-speed tower basin heater power | `get_variable_value` | Output:Variable | `Cooling Tower Basin Heater Electricity Rate` | `CENTRAL TOWER` | W | 2 | `CoolingTower_VariableSpeed` | - |
| Condenser loop supply temperature (scheduled) | `get_variable_value` | Output:Variable | `System Node Temperature` | `CONDENSER SUPPLY OUTLET NODE` | C | 97 | `CoolingTower_VariableSpeed` | - |
| Two-speed tower 1 fan cycling ratio | `get_variable_value` | Output:Variable | `Cooling Tower Fan Cycling Ratio` | `BIG TOWER1` | - | 2 | `CoolingTower_TwoSpeed` | - |
| Two-speed tower 1 leaving water temperature | `get_variable_value` | Output:Variable | `Cooling Tower Outlet Temperature` | `BIG TOWER1` | C | 2 | `CoolingTower_TwoSpeed` | - |
| Two-speed tower 2 leaving water temperature | `get_variable_value` | Output:Variable | `System Node Temperature` | `CONDENSER TOWER 2 OUTLET NODE` | C | 76 | `CoolingTower_TwoSpeed` | - |
| Heat rejection electricity meter | `get_meter_value` | Output:Meter | `HeatRejection:Electricity` | - | J | 316 | `RefBldgLargeOfficeNew2004_Chicago` | - |

### Writable points

| BAS point | Component type | Control type | Actuator key | Units | Keys in source | Source example | Safe write note |
|---|---|---|---|---|---:|---|---|
| Single-speed tower on/off supervision | `Plant Component CoolingTower:SingleSpeed` | `On/Off Supervisory` | `TOWERWATERSYS COOLTOWER` | fraction | 1 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Condenser loop supply setpoint | `System Node Setpoint` | `Temperature Setpoint` | `TOWERWATERSYS SUPPLY OUTLET NODE` | C | 239 | `RefBldgLargeOfficeNew2004_Chicago` | Effective: FollowOutdoorAirTemperature setpoint manager |
| Condenser water pump flow | `Pump` | `Pump Mass Flow Rate` | `TOWERWATERSYS PUMP` | kg/s | 4 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Condenser loop on/off | `Plant Loop Overall` | `On/Off Supervisory` | `TOWERWATERSYS` | on/off | 4 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Variable-speed tower on/off supervision | `Plant Component CoolingTower:VariableSpeed` | `On/Off Supervisory` | `CENTRAL TOWER` | fraction | 2 | `CoolingTower_VariableSpeed` | No fan-speed actuator; speed follows the loop setpoint |
| Condenser loop temperature schedule | `Schedule:Compact` | `Schedule Value` | `CONDENSER LOOP TEMP SCHEDULE` | - | 22 | `CoolingTower_VariableSpeed` | Preferred tower setpoint handle |
| Condenser loop setpoint | `System Node Setpoint` | `Temperature Setpoint` | `CONDENSER TOWER OUTLET NODE` | C | 97 | `CoolingTower_VariableSpeed` | - |
| Condenser water pump flow (VS example) | `Pump` | `Pump Mass Flow Rate` | `COND CIRC PUMP` | kg/s | 3 | `CoolingTower_VariableSpeed` | Lesson 11 probe uses this pump at 1 kg/s |
| Two-speed tower on/off supervision | `Plant Component CoolingTower:TwoSpeed` | `On/Off Supervisory` | `BIG TOWER1` | fraction | 2 | `CoolingTower_TwoSpeed` | - |
| Two-speed tower 2 on/off supervision | `Plant Component CoolingTower:TwoSpeed` | `On/Off Supervisory` | `BIG TOWER2` | fraction | 2 | `CoolingTower_TwoSpeed` | Staging the second tower |
| Two-speed condenser loop schedule | `Schedule:Compact` | `Schedule Value` | `CONDENSER LOOP TEMP SCHEDULE` | - | 19 | `CoolingTower_TwoSpeed` | - |

**Fan speed is not an actuator:** the scanned towers expose only `On/Off Supervisory` actuators. Fan behavior is readable instead: `Cooling Tower Fan Cycling Ratio` for single- and two-speed towers and `Cooling Tower Air Flow Rate Ratio` for variable-speed towers. Tower leaving water is driven by the condenser-loop setpoint, which follows outdoor wet bulb in the large office (`SetpointManager:FollowOutdoorAirTemperature`) and a schedule (`CONDENSER LOOP TEMP SCHEDULE`) in the variable-speed and two-speed examples.

See [get_actuator_value vs set_actuator_value](README.md#get_actuator_value-vs-set_actuator_value) for what each call does.

## Python API snippet

~~~python
# CoolingTower_VariableSpeed. Output variables must be requested BEFORE run_energyplus, otherwise their handle is -1.
ex = api.exchange
ex.request_variable(state, "Cooling Tower Outlet Temperature", "CENTRAL TOWER")
ex.request_variable(state, "Cooling Tower Inlet Temperature", "CENTRAL TOWER")
ex.request_variable(state, "Cooling Tower Air Flow Rate Ratio", "CENTRAL TOWER")
ex.request_variable(state, "Cooling Tower Fan Electricity Rate", "CENTRAL TOWER")
ex.request_variable(state, "Site Outdoor Air Wetbulb Temperature", "ENVIRONMENT")

lwt = ex.get_variable_handle(state, "Cooling Tower Outlet Temperature", "CENTRAL TOWER")
ewt = ex.get_variable_handle(state, "Cooling Tower Inlet Temperature", "CENTRAL TOWER")
air_ratio = ex.get_variable_handle(state, "Cooling Tower Air Flow Rate Ratio", "CENTRAL TOWER")
fan_w = ex.get_variable_handle(state, "Cooling Tower Fan Electricity Rate", "CENTRAL TOWER")
wetbulb = ex.get_variable_handle(state, "Site Outdoor Air Wetbulb Temperature", "ENVIRONMENT")
cnd_sched = ex.get_actuator_handle(state, "Schedule:Compact", "Schedule Value", "CONDENSER LOOP TEMP SCHEDULE")

ex.set_actuator_value(state, cnd_sched, 24.0)       # condenser water setpoint 24 C
print(ex.get_actuator_value(state, cnd_sched))      # command echo
print(ex.get_variable_value(state, lwt), ex.get_variable_value(state, ewt),
      ex.get_variable_value(state, air_ratio), ex.get_variable_value(state, fan_w),
      ex.get_variable_value(state, wetbulb))
ex.reset_actuator(state, cnd_sched)
~~~


