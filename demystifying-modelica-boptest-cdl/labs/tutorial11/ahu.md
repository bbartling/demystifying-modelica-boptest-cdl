# Lesson 11 · Air handling unit

[Lesson 11 overview](README.md) | [Full generated list](POINTS_LIST.md)

A VAV air handler mixes outdoor and return air, cools or heats it with water coils, and moves it with a supply fan; some units add a return fan. The examples use `Fan:VariableVolume`, `Coil:Cooling:Water`, `Coil:Heating:Water`, `Controller:OutdoorAir` and a `SetpointManager:Scheduled` for supply air temperature.

Verified on EnergyPlus 26.1.0: **32 readable** and **16 writable** handles below, each resolved (handle ≥ 0) in the shipped examples `5ZoneAirCooled`, `5ZoneReturnFan`, `RefBldgLargeOfficeNew2004_Chicago`. `Keys in source` counts how many keys carry that variable or actuator in the source example.

## Readable vs writable matrix

### Readable points

| BAS point | Python API call | API data | Variable or meter name | Key | Units | Keys in source | Source example | Notes |
|---|---|---|---|---|---|---:|---|---|
| Supply air temperature (SAT) | `get_variable_value` | Output:Variable | `System Node Temperature` | `VAV SYS 1 OUTLET NODE` | C | 85 | `5ZoneAirCooled` | Air loop outlet node |
| Supply airflow | `get_variable_value` | Output:Variable | `System Node Mass Flow Rate` | `VAV SYS 1 OUTLET NODE` | kg/s | 85 | `5ZoneAirCooled` | - |
| SAT setpoint | `get_variable_value` | Output:Variable | `System Node Setpoint Temperature` | `VAV SYS 1 OUTLET NODE` | C | 85 | `5ZoneAirCooled` | Set by Seasonal Reset Supply Air Temp Sch |
| Supply air static pressure | `get_variable_value` | Output:Variable | `System Node Pressure` | `VAV SYS 1 OUTLET NODE` | Pa | 85 | `5ZoneAirCooled` | Node pressure as reported by EnergyPlus |
| Mixed air temperature (MAT) | `get_variable_value` | Output:Variable | `System Node Temperature` | `MIXED AIR NODE 1` | C | 85 | `5ZoneAirCooled` | - |
| Return air temperature (RAT) | `get_variable_value` | Output:Variable | `System Node Temperature` | `VAV SYS 1 INLET NODE` | C | 85 | `5ZoneAirCooled` | Air loop inlet node |
| Return airflow | `get_variable_value` | Output:Variable | `System Node Mass Flow Rate` | `VAV SYS 1 INLET NODE` | kg/s | 85 | `5ZoneAirCooled` | - |
| Outdoor air temperature at the intake | `get_variable_value` | Output:Variable | `System Node Temperature` | `OUTSIDE AIR INLET NODE 1` | C | 85 | `5ZoneAirCooled` | - |
| Outdoor airflow | `get_variable_value` | Output:Variable | `Air System Outdoor Air Mass Flow Rate` | `VAV SYS 1` | kg/s | 1 | `5ZoneAirCooled` | Key is the air loop |
| Outdoor air fraction | `get_variable_value` | Output:Variable | `Air System Outdoor Air Flow Fraction` | `VAV SYS 1` | - | 1 | `5ZoneAirCooled` | Proxy for economizer damper position |
| Mixed airflow | `get_variable_value` | Output:Variable | `Air System Mixed Air Mass Flow Rate` | `VAV SYS 1` | kg/s | 1 | `5ZoneAirCooled` | - |
| Relief air temperature | `get_variable_value` | Output:Variable | `System Node Temperature` | `RELIEF AIR OUTLET NODE 1` | C | 85 | `5ZoneAirCooled` | - |
| Supply fan airflow | `get_variable_value` | Output:Variable | `Fan Air Mass Flow Rate` | `SUPPLY FAN 1` | kg/s | 1 | `5ZoneAirCooled` | - |
| Supply fan power | `get_variable_value` | Output:Variable | `Fan Electricity Rate` | `SUPPLY FAN 1` | W | 1 | `5ZoneAirCooled` | - |
| Supply fan temperature rise | `get_variable_value` | Output:Variable | `Fan Rise in Air Temperature` | `SUPPLY FAN 1` | deltaC | 1 | `5ZoneAirCooled` | - |
| Supply fan maximum mass flow (design) | `get_internal_variable_value` | Internal variable | `Fan Maximum Mass Flow Rate` | `SUPPLY FAN 1` | kg/s | 1 | `5ZoneAirCooled` | Internal variable: constant after sizing |
| Outdoor air minimum flow (design) | `get_internal_variable_value` | Internal variable | `Outdoor Air Controller Minimum Mass Flow Rate` | `OA CONTROLLER 1` | kg/s | 1 | `5ZoneAirCooled` | Internal variable |
| Cooling coil total cooling rate | `get_variable_value` | Output:Variable | `Cooling Coil Total Cooling Rate` | `MAIN COOLING COIL 1` | W | 2 | `5ZoneAirCooled` | - |
| Cooling coil leaving air temperature | `get_variable_value` | Output:Variable | `System Node Temperature` | `MAIN COOLING COIL 1 OUTLET NODE` | C | 85 | `5ZoneAirCooled` | - |
| Cooling coil chilled-water flow | `get_variable_value` | Output:Variable | `System Node Mass Flow Rate` | `MAIN COOLING COIL 1 WATER INLET NODE` | kg/s | 85 | `5ZoneAirCooled` | - |
| Cooling coil chilled-water valve: inlet water temperature | `get_variable_value` | Output:Variable | `System Node Temperature` | `MAIN COOLING COIL 1 WATER INLET NODE` | C | 85 | `5ZoneAirCooled` | - |
| Heating coil heating rate | `get_variable_value` | Output:Variable | `Heating Coil Heating Rate` | `MAIN HEATING COIL 1` | W | 7 | `5ZoneAirCooled` | - |
| Heating coil leaving air temperature | `get_variable_value` | Output:Variable | `System Node Temperature` | `MAIN HEATING COIL 1 OUTLET NODE` | C | 85 | `5ZoneAirCooled` | - |
| Heating coil hot-water flow | `get_variable_value` | Output:Variable | `System Node Mass Flow Rate` | `MAIN HEATING COIL 1 WATER INLET NODE` | kg/s | 85 | `5ZoneAirCooled` | - |
| Return fan airflow | `get_variable_value` | Output:Variable | `Fan Air Mass Flow Rate` | `RETURN FAN 1` | kg/s | 2 | `5ZoneReturnFan` | - |
| Return fan power | `get_variable_value` | Output:Variable | `Fan Electricity Rate` | `RETURN FAN 1` | W | 2 | `5ZoneReturnFan` | - |
| Return fan discharge temperature | `get_variable_value` | Output:Variable | `System Node Temperature` | `RETURN FAN 1 OUTLET NODE` | C | 94 | `5ZoneReturnFan` | - |
| Large office AHU 1 SAT | `get_variable_value` | Output:Variable | `System Node Temperature` | `VAV_1 SUPPLY EQUIPMENT OUTLET NODE` | C | 239 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office AHU 1 mixed air temperature | `get_variable_value` | Output:Variable | `System Node Temperature` | `VAV_1_OA-VAV_1_COOLCNODE` | C | 239 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office AHU 1 outdoor air fraction | `get_variable_value` | Output:Variable | `Air System Outdoor Air Flow Fraction` | `VAV_1` | - | 4 | `RefBldgLargeOfficeNew2004_Chicago` | Differential dry-bulb economizer |
| Large office AHU 1 supply fan power | `get_variable_value` | Output:Variable | `Fan Electricity Rate` | `VAV_1_FAN` | W | 4 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| All fans: electricity meter | `get_meter_value` | Output:Meter | `Fans:Electricity` | - | J | 118 | `5ZoneAirCooled` | Joules per timestep |

### Writable points

| BAS point | Component type | Control type | Actuator key | Units | Keys in source | Source example | Safe write note |
|---|---|---|---|---|---:|---|---|
| Supply fan airflow | `Fan` | `Fan Air Mass Flow Rate` | `SUPPLY FAN 1` | kg/s | 1 | `5ZoneAirCooled` | kg/s; fan limits still apply |
| Supply fan pressure rise | `Fan` | `Fan Pressure Rise` | `SUPPLY FAN 1` | Pa | 1 | `5ZoneAirCooled` | Used by the Lesson 11 live probe |
| Return fan airflow | `Fan` | `Fan Air Mass Flow Rate` | `RETURN FAN 1` | kg/s | 2 | `5ZoneReturnFan` | - |
| Outdoor airflow (economizer / minimum OA) | `Outdoor Air Controller` | `Air Mass Flow Rate` | `OA CONTROLLER 1` | kg/s | 1 | `5ZoneAirCooled` | Overrides the outdoor air controller |
| Supply air temperature setpoint | `System Node Setpoint` | `Temperature Setpoint` | `VAV SYS 1 OUTLET NODE` | C | 85 | `5ZoneAirCooled` | Effective: a scheduled setpoint manager places the SAT setpoint here |
| SAT reset schedule | `Schedule:Compact` | `Schedule Value` | `SEASONAL RESET SUPPLY AIR TEMP SCH` | - | 22 | `5ZoneAirCooled` | Preferred way to reset SAT; feeds the setpoint manager |
| Minimum outdoor air schedule | `Schedule:Compact` | `Schedule Value` | `MIN OA SCHED` | - | 22 | `5ZoneAirCooled` | Fraction schedule on the outdoor air controller |
| Supply fan availability schedule | `Schedule:Compact` | `Schedule Value` | `FANAVAILSCHED` | - | 22 | `5ZoneAirCooled` | 0 turns the fan off |
| Air loop availability (on/off) | `AirLoopHVAC` | `Availability Status` | `VAV SYS 1` | - | 1 | `5ZoneAirCooled` | Supervisory on/off for the whole air loop |
| Cooling coil availability schedule | `Schedule:Compact` | `Schedule Value` | `COOLINGCOILAVAILSCHED` | - | 22 | `5ZoneAirCooled` | - |
| Cooling coil on/off supervision | `Plant Component Coil:Cooling:Water` | `On/Off Supervisory` | `MAIN COOLING COIL 1` | fraction | 2 | `5ZoneAirCooled` | - |
| Heating coil on/off supervision | `Plant Component Coil:Heating:Water` | `On/Off Supervisory` | `MAIN HEATING COIL 1` | fraction | 7 | `5ZoneAirCooled` | - |
| Large office AHU 1 SAT setpoint | `System Node Setpoint` | `Temperature Setpoint` | `VAV_1 SUPPLY EQUIPMENT OUTLET NODE` | C | 239 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office SAT reset schedule | `Schedule:Compact` | `Schedule Value` | `SEASONAL-RESET-SUPPLY-AIR-TEMP-SCH` | - | 26 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office AHU 1 outdoor airflow | `Outdoor Air Controller` | `Air Mass Flow Rate` | `VAV_1_OA_CONTROLLER` | kg/s | 4 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office AHU 1 availability | `AirLoopHVAC` | `Availability Status` | `VAV_1` | - | 4 | `RefBldgLargeOfficeNew2004_Chicago` | - |

**Economizer and static pressure:** EnergyPlus reports no outdoor air damper position. Use `Air System Outdoor Air Flow Fraction` to see how far the economizer is open, and write `Outdoor Air Controller` / `Air Mass Flow Rate` to override it. `5ZoneAirCooled` sets its outdoor air controller to `NoEconomizer`; the large office uses a differential dry-bulb economizer. Node pressure is reported as `System Node Pressure`.

See [get_actuator_value vs set_actuator_value](README.md#get_actuator_value-vs-set_actuator_value) for what each call does.

## Python API snippet

~~~python
# 5ZoneAirCooled. Output variables must be requested BEFORE run_energyplus, otherwise their handle is -1.
ex = api.exchange
ex.request_variable(state, "System Node Temperature", "VAV SYS 1 OUTLET NODE")
ex.request_variable(state, "System Node Setpoint Temperature", "VAV SYS 1 OUTLET NODE")
ex.request_variable(state, "Air System Outdoor Air Flow Fraction", "VAV SYS 1")
ex.request_variable(state, "Fan Electricity Rate", "SUPPLY FAN 1")

sat = ex.get_variable_handle(state, "System Node Temperature", "VAV SYS 1 OUTLET NODE")
sat_sp = ex.get_variable_handle(state, "System Node Setpoint Temperature", "VAV SYS 1 OUTLET NODE")
oa_frac = ex.get_variable_handle(state, "Air System Outdoor Air Flow Fraction", "VAV SYS 1")
fan_w = ex.get_variable_handle(state, "Fan Electricity Rate", "SUPPLY FAN 1")
sat_reset = ex.get_actuator_handle(state, "Schedule:Compact", "Schedule Value", "SEASONAL RESET SUPPLY AIR TEMP SCH")
oa_flow = ex.get_actuator_handle(state, "Outdoor Air Controller", "Air Mass Flow Rate", "OA CONTROLLER 1")

ex.set_actuator_value(state, sat_reset, 14.0)       # reset SAT to 14 C through its schedule
print(ex.get_actuator_value(state, sat_reset))      # command echo
print(ex.get_variable_value(state, sat), ex.get_variable_value(state, sat_sp),
      ex.get_variable_value(state, oa_frac), ex.get_variable_value(state, fan_w))
ex.reset_actuator(state, sat_reset)
~~~


