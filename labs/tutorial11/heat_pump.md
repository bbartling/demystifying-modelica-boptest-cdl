# Lesson 11 · Heat pumps and packaged rooftop units

[Lesson 11 overview](README.md) | [Full generated list](POINTS_LIST.md)

Zone equipment serves one zone or a small group directly: air-to-air heat pumps (`HeatPump`, `MultiSpeedHeatPump`) and packaged single-zone rooftop units (`RefBldgSmallOfficeNew2004_Chicago`). These are the other systems in the [generated points list](POINTS_LIST.md).

Verified on EnergyPlus 26.1.0: **17 readable** and **12 writable** handles below, each resolved (handle ≥ 0) in the shipped examples `HeatPump`, `MultiSpeedHeatPump`, `RefBldgSmallOfficeNew2004_Chicago`. `Keys in source` counts how many keys carry that variable or actuator in the source example.

## Readable vs writable matrix

### Readable points

| BAS point | Python API call | API data | Variable or meter name | Key | Units | Keys in source | Source example | Notes |
|---|---|---|---|---|---|---:|---|---|
| Zone air temperature | `get_variable_value` | Output:Variable | `Zone Mean Air Temperature` | `EAST ZONE` | C | 3 | `HeatPump` | - |
| Compressor part load ratio | `get_variable_value` | Output:Variable | `Unitary System Compressor Part Load Ratio` | `DXAC HEAT PUMP 1` | - | 1 | `HeatPump` | - |
| DX cooling coil total cooling rate | `get_variable_value` | Output:Variable | `Cooling Coil Total Cooling Rate` | `HEAT PUMP ACDXCOIL 1` | W | 1 | `HeatPump` | - |
| DX heating coil heating rate | `get_variable_value` | Output:Variable | `Heating Coil Heating Rate` | `HEAT PUMP DX HEATING COIL 1` | W | 2 | `HeatPump` | - |
| Supplemental heating coil heating rate | `get_variable_value` | Output:Variable | `Heating Coil Heating Rate` | `HEAT PUMP DX SUPP HEATING COIL 1` | W | 2 | `HeatPump` | Gas backup |
| Supply fan runtime fraction | `get_variable_value` | Output:Variable | `Fan Runtime Fraction` | `SUPPLY FAN 1` | - | 1 | `HeatPump` | - |
| Outdoor airflow | `get_variable_value` | Output:Variable | `Air System Outdoor Air Mass Flow Rate` | `TYPICAL TERMINAL REHEAT 1` | kg/s | 1 | `HeatPump` | Key is the air loop name |
| Multispeed: DX coil speed ratio | `get_variable_value` | Output:Variable | `Unitary System DX Coil Speed Ratio` | `DXAC HEAT PUMP 1` | - | 1 | `MultiSpeedHeatPump` | - |
| Multispeed: unitary cooling rate | `get_variable_value` | Output:Variable | `Unitary System Total Cooling Rate` | `DXAC HEAT PUMP 1` | W | 1 | `MultiSpeedHeatPump` | - |
| Multispeed: unitary heating rate | `get_variable_value` | Output:Variable | `Unitary System Total Heating Rate` | `DXAC HEAT PUMP 1` | W | 1 | `MultiSpeedHeatPump` | - |
| Multispeed: unitary system power | `get_variable_value` | Output:Variable | `Unitary System Electricity Rate` | `DXAC HEAT PUMP 1` | W | 1 | `MultiSpeedHeatPump` | - |
| RTU 1 DX cooling rate | `get_variable_value` | Output:Variable | `Cooling Coil Total Cooling Rate` | `PSZ-AC:1_COOLC DXCOIL` | W | 5 | `RefBldgSmallOfficeNew2004_Chicago` | - |
| RTU 1 gas heating rate | `get_variable_value` | Output:Variable | `Heating Coil Heating Rate` | `PSZ-AC:1_HEATC` | W | 5 | `RefBldgSmallOfficeNew2004_Chicago` | - |
| RTU 1 zone air temperature | `get_variable_value` | Output:Variable | `Zone Mean Air Temperature` | `CORE_ZN` | C | 6 | `RefBldgSmallOfficeNew2004_Chicago` | - |
| RTU 1 supply fan power | `get_variable_value` | Output:Variable | `Fan Electricity Rate` | `PSZ-AC:1_FAN` | W | 5 | `RefBldgSmallOfficeNew2004_Chicago` | - |
| Cooling electricity meter | `get_meter_value` | Output:Meter | `Cooling:Electricity` | - | J | 81 | `HeatPump` | - |
| Heating natural gas meter | `get_meter_value` | Output:Meter | `Heating:NaturalGas` | - | J | 81 | `HeatPump` | - |

### Writable points

| BAS point | Component type | Control type | Actuator key | Units | Keys in source | Source example | Safe write note |
|---|---|---|---|---|---:|---|---|
| Zone heating setpoint | `Zone Temperature Control` | `Heating Setpoint` | `EAST ZONE` | C | 1 | `HeatPump` | - |
| Zone cooling setpoint | `Zone Temperature Control` | `Cooling Setpoint` | `EAST ZONE` | C | 1 | `HeatPump` | - |
| Outdoor airflow | `Outdoor Air Controller` | `Air Mass Flow Rate` | `OA CONTROLLER 1` | kg/s | 1 | `HeatPump` | Lesson 11 probe writes 0.05 kg/s |
| Supply fan airflow | `Fan` | `Fan Air Mass Flow Rate` | `SUPPLY FAN 1` | kg/s | 1 | `HeatPump` | - |
| Unitary sensible load request | `Unitary HVAC` | `Sensible Load Request` | `DXAC HEAT PUMP 1` | W | 1 | `HeatPump` | Overrides the load the unitary system meets |
| Constant-volume terminal flow | `AirTerminal:SingleDuct:ConstantVolume:NoReheat` | `Mass Flow Rate` | `ZONE1DIRECTAIR` | kg/s | 3 | `HeatPump` | - |
| Air loop availability | `AirLoopHVAC` | `Availability Status` | `TYPICAL TERMINAL REHEAT 1` | - | 1 | `HeatPump` | - |
| Multispeed: compressor speed level | `Coil Speed Control` | `Unitary System DX Coil Speed Value` | `DXAC HEAT PUMP 1` | - | 1 | `MultiSpeedHeatPump` | Lesson 11 probe writes speed 2 on the July design day |
| RTU 1 fan pressure rise | `Fan` | `Fan Pressure Rise` | `PSZ-AC:1_FAN` | Pa | 5 | `RefBldgSmallOfficeNew2004_Chicago` | Lesson 11 probe writes 100 Pa |
| RTU 1 availability | `AirLoopHVAC` | `Availability Status` | `PSZ-AC:1` | - | 5 | `RefBldgSmallOfficeNew2004_Chicago` | - |
| RTU 1 zone cooling setpoint | `Zone Temperature Control` | `Cooling Setpoint` | `CORE_ZN` | C | 5 | `RefBldgSmallOfficeNew2004_Chicago` | - |
| RTU 1 outdoor airflow | `Outdoor Air Controller` | `Air Mass Flow Rate` | `PSZ-AC:1_OA_CONTROLLER` | kg/s | 5 | `RefBldgSmallOfficeNew2004_Chicago` | - |

See [get_actuator_value vs set_actuator_value](README.md#get_actuator_value-vs-set_actuator_value) for what each call does.

## Python API snippet

~~~python
# MultiSpeedHeatPump. Output variables must be requested BEFORE run_energyplus, otherwise their handle is -1.
ex = api.exchange
ex.request_variable(state, "Zone Mean Air Temperature", "EAST ZONE")
ex.request_variable(state, "Unitary System Total Cooling Rate", "DXAC HEAT PUMP 1")
ex.request_variable(state, "Unitary System DX Coil Speed Ratio", "DXAC HEAT PUMP 1")

zone_t = ex.get_variable_handle(state, "Zone Mean Air Temperature", "EAST ZONE")
cooling = ex.get_variable_handle(state, "Unitary System Total Cooling Rate", "DXAC HEAT PUMP 1")
speed = ex.get_variable_handle(state, "Unitary System DX Coil Speed Ratio", "DXAC HEAT PUMP 1")
speed_cmd = ex.get_actuator_handle(state, "Coil Speed Control", "Unitary System DX Coil Speed Value", "DXAC HEAT PUMP 1")

ex.set_actuator_value(state, speed_cmd, 2.0)        # hold speed level 2
print(ex.get_actuator_value(state, speed_cmd))      # command echo
print(ex.get_variable_value(state, zone_t), ex.get_variable_value(state, cooling),
      ex.get_variable_value(state, speed))
ex.reset_actuator(state, speed_cmd)
~~~


