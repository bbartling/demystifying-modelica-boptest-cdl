# Lesson 11 · VAV terminal box with hot-water reheat

[Lesson 11 overview](README.md) | [Full generated list](POINTS_LIST.md)

A single-duct VAV reheat box takes primary air from the AHU, modulates a damper, and reheats with a hot-water coil. The EnergyPlus objects are `AirTerminal:SingleDuct:VAV:Reheat` with `Coil:Heating:Water`.

Verified on EnergyPlus 26.1.0: **24 readable** and **12 writable** handles below, each resolved (handle ≥ 0) in the shipped examples `5ZoneAirCooled`, `RefBldgLargeOfficeNew2004_Chicago`. `Keys in source` counts how many keys carry that variable or actuator in the source example.

## Readable vs writable matrix

### Readable points

| BAS point | Python API call | API data | Variable or meter name | Key | Units | Keys in source | Source example | Notes |
|---|---|---|---|---|---|---:|---|---|
| Zone air temperature | `get_variable_value` | Output:Variable | `Zone Mean Air Temperature` | `SPACE1-1` | C | 6 | `5ZoneAirCooled` | Zone key, not the box name |
| Zone heating setpoint (actual) | `get_variable_value` | Output:Variable | `Zone Thermostat Heating Setpoint Temperature` | `SPACE1-1` | C | 6 | `5ZoneAirCooled` | - |
| Zone cooling setpoint (actual) | `get_variable_value` | Output:Variable | `Zone Thermostat Cooling Setpoint Temperature` | `SPACE1-1` | C | 6 | `5ZoneAirCooled` | - |
| Discharge (leaving) air temperature | `get_variable_value` | Output:Variable | `System Node Temperature` | `SPACE1-1 IN NODE` | C | 85 | `5ZoneAirCooled` | Zone inlet node, after the reheat coil |
| Box discharge airflow | `get_variable_value` | Output:Variable | `System Node Mass Flow Rate` | `SPACE1-1 IN NODE` | kg/s | 85 | `5ZoneAirCooled` | - |
| Primary air temperature entering the box | `get_variable_value` | Output:Variable | `System Node Temperature` | `SPACE1-1 ATU IN NODE` | C | 85 | `5ZoneAirCooled` | Box inlet node |
| Primary airflow into the box | `get_variable_value` | Output:Variable | `System Node Mass Flow Rate` | `SPACE1-1 ATU IN NODE` | kg/s | 85 | `5ZoneAirCooled` | - |
| Air temperature entering the reheat coil | `get_variable_value` | Output:Variable | `System Node Temperature` | `SPACE1-1 ZONE COIL AIR IN NODE` | C | 85 | `5ZoneAirCooled` | - |
| VAV damper position (0-1) | `get_variable_value` | Output:Variable | `Zone Air Terminal VAV Damper Position` | `SPACE1-1 VAV REHEAT` | - | 5 | `5ZoneAirCooled` | Terminal key is the box name |
| Minimum airflow fraction | `get_variable_value` | Output:Variable | `Zone Air Terminal Minimum Air Flow Fraction` | `SPACE1-1 VAV REHEAT` | - | 5 | `5ZoneAirCooled` | - |
| Terminal sensible heating rate | `get_variable_value` | Output:Variable | `Zone Air Terminal Sensible Heating Rate` | `SPACE1-1 ATU` | W | 5 | `5ZoneAirCooled` | Terminal key carries an ATU suffix here |
| Terminal sensible cooling rate | `get_variable_value` | Output:Variable | `Zone Air Terminal Sensible Cooling Rate` | `SPACE1-1 ATU` | W | 5 | `5ZoneAirCooled` | - |
| Reheat coil heating rate | `get_variable_value` | Output:Variable | `Heating Coil Heating Rate` | `SPACE1-1 ZONE COIL` | W | 7 | `5ZoneAirCooled` | - |
| Reheat coil hot-water flow | `get_variable_value` | Output:Variable | `System Node Mass Flow Rate` | `SPACE1-1 ZONE COIL WATER IN NODE` | kg/s | 85 | `5ZoneAirCooled` | Water-side valve flow; there is no valve-position output |
| Reheat coil hot-water inlet temperature | `get_variable_value` | Output:Variable | `System Node Temperature` | `SPACE1-1 ZONE COIL WATER IN NODE` | C | 85 | `5ZoneAirCooled` | - |
| Reheat coil hot-water outlet temperature | `get_variable_value` | Output:Variable | `System Node Temperature` | `SPACE1-1 ZONE COIL WATER OUT NODE` | C | 85 | `5ZoneAirCooled` | - |
| Zone return air temperature | `get_variable_value` | Output:Variable | `System Node Temperature` | `SPACE1-1 OUT NODE` | C | 85 | `5ZoneAirCooled` | - |
| Large office: damper position | `get_variable_value` | Output:Variable | `Zone Air Terminal VAV Damper Position` | `CORE_BOTTOM VAV BOX COMPONENT` | - | 16 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office: air after the damper | `get_variable_value` | Output:Variable | `System Node Temperature` | `CORE_BOTTOM VAV BOX DAMPER NODE` | C | 239 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office: discharge air temperature | `get_variable_value` | Output:Variable | `System Node Temperature` | `CORE_BOTTOM VAV BOX OUTLET NODE NAME` | C | 239 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office: discharge airflow | `get_variable_value` | Output:Variable | `System Node Mass Flow Rate` | `CORE_BOTTOM VAV BOX OUTLET NODE NAME` | kg/s | 239 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office: reheat coil hot-water flow | `get_variable_value` | Output:Variable | `System Node Mass Flow Rate` | `CORE_BOTTOM VAV BOX REHEAT COILDEMAND INLET NODE` | kg/s | 239 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office: reheat coil heating rate | `get_variable_value` | Output:Variable | `Heating Coil Heating Rate` | `CORE_BOTTOM VAV BOX REHEAT COIL` | W | 20 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office: zone air temperature | `get_variable_value` | Output:Variable | `Zone Mean Air Temperature` | `CORE_BOTTOM` | C | 19 | `RefBldgLargeOfficeNew2004_Chicago` | - |

### Writable points

| BAS point | Component type | Control type | Actuator key | Units | Keys in source | Source example | Safe write note |
|---|---|---|---|---|---:|---|---|
| Zone heating setpoint | `Zone Temperature Control` | `Heating Setpoint` | `SPACE1-1` | C | 5 | `5ZoneAirCooled` | Key is the zone. Overrides the thermostat schedule until reset |
| Zone cooling setpoint | `Zone Temperature Control` | `Cooling Setpoint` | `SPACE1-1` | C | 5 | `5ZoneAirCooled` | Key is the zone |
| Heating setpoint schedule | `Schedule:Compact` | `Schedule Value` | `HTG-SETP-SCH` | - | 22 | `5ZoneAirCooled` | Moves every zone on that schedule |
| Cooling setpoint schedule | `Schedule:Compact` | `Schedule Value` | `CLG-SETP-SCH` | - | 22 | `5ZoneAirCooled` | Moves every zone on that schedule |
| Primary airflow limit (damper surrogate) | `System Node Setpoint` | `Mass Flow Rate Maximum Available Setpoint` | `SPACE1-1 ATU IN NODE` | kg/s | 85 | `5ZoneAirCooled` | No damper actuator exists; this caps the flow the damper can pass |
| Primary airflow floor | `System Node Setpoint` | `Mass Flow Rate Minimum Available Setpoint` | `SPACE1-1 ATU IN NODE` | kg/s | 85 | `5ZoneAirCooled` | Raises the minimum flow through the box |
| Reheat hot-water flow limit (valve surrogate) | `System Node Setpoint` | `Mass Flow Rate Maximum Available Setpoint` | `SPACE1-1 ZONE COIL WATER IN NODE` | kg/s | 85 | `5ZoneAirCooled` | No valve actuator exists; this caps coil water flow |
| Reheat coil availability schedule | `Schedule:Compact` | `Schedule Value` | `REHEATCOILAVAILSCHED` | - | 22 | `5ZoneAirCooled` | 0 disables the reheat coil |
| Reheat coil on/off supervision | `Plant Component Coil:Heating:Water` | `On/Off Supervisory` | `SPACE1-1 ZONE COIL` | fraction | 7 | `5ZoneAirCooled` | Supervisory on/off for the coil on the plant loop |
| Large office: zone heating setpoint | `Zone Temperature Control` | `Heating Setpoint` | `CORE_BOTTOM` | C | 16 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office: zone cooling setpoint | `Zone Temperature Control` | `Cooling Setpoint` | `CORE_BOTTOM` | C | 16 | `RefBldgLargeOfficeNew2004_Chicago` | - |
| Large office: reheat coil on/off supervision | `Plant Component Coil:Heating:Water` | `On/Off Supervisory` | `CORE_BOTTOM VAV BOX REHEAT COIL` | fraction | 20 | `RefBldgLargeOfficeNew2004_Chicago` | - |

**What cannot be written directly:** EnergyPlus exposes no VAV damper-position or reheat-valve actuator. Damper position is readable (`Zone Air Terminal VAV Damper Position`). To pin airflow or coil water flow, limit the flow at the inlet node with the `Mass Flow Rate Maximum Available Setpoint` actuator, as [`vav_reheat.py`](vav_reheat.py) does.

## Python API snippet

~~~python
# 5ZoneAirCooled. Output variables must be requested BEFORE run_energyplus, otherwise their handle is -1.
ex = api.exchange
ex.request_variable(state, "Zone Mean Air Temperature", "SPACE1-1")
ex.request_variable(state, "System Node Temperature", "SPACE1-1 IN NODE")
ex.request_variable(state, "Zone Air Terminal VAV Damper Position", "SPACE1-1 VAV REHEAT")
ex.request_variable(state, "System Node Mass Flow Rate", "SPACE1-1 ZONE COIL WATER IN NODE")

zone_t = ex.get_variable_handle(state, "Zone Mean Air Temperature", "SPACE1-1")
leaving_t = ex.get_variable_handle(state, "System Node Temperature", "SPACE1-1 IN NODE")
damper = ex.get_variable_handle(state, "Zone Air Terminal VAV Damper Position", "SPACE1-1 VAV REHEAT")
hw_flow = ex.get_variable_handle(state, "System Node Mass Flow Rate", "SPACE1-1 ZONE COIL WATER IN NODE")
htg_sp = ex.get_actuator_handle(state, "Zone Temperature Control", "Heating Setpoint", "SPACE1-1")
air_cap = ex.get_actuator_handle(state, "System Node Setpoint", "Mass Flow Rate Maximum Available Setpoint",
                                 "SPACE1-1 ATU IN NODE")

ex.set_actuator_value(state, htg_sp, 21.0)          # write the heating setpoint
echo = ex.get_actuator_value(state, htg_sp)         # 21.0 while held: command echo, not feedback
print(ex.get_variable_value(state, zone_t), ex.get_variable_value(state, leaving_t),
      ex.get_variable_value(state, damper), ex.get_variable_value(state, hw_flow))
ex.reset_actuator(state, htg_sp)                    # give the thermostat back to its schedule
~~~

See [get_actuator_value vs set_actuator_value](README.md#get_actuator_value-vs-set_actuator_value) for what each call does.

## Driving one box from its boundaries

[VAV_REHEAT.md](VAV_REHEAT.md) holds supply air temperature, airflow, reheat water flow and hot-water temperature around one box for an hour and compares EnergyPlus `5ZoneAirCooled` with two BOPTEST 0.9.0 cases. Use it to see how leaving air and zone temperature respond to each boundary.


