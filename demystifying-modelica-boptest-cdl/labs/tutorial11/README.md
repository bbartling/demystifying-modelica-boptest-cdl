# Lesson 11 · EnergyPlus BAS points list: what can be read and written

[Course home](../../README.md) | [Previous: Lesson 10](../tutorial10/README.md) | [Next: Lesson 12](../tutorial12/README.md)

**Open on GitHub:** [POINTS_LIST.md](POINTS_LIST.md) is the generated points list. [`inventory.py`](inventory.py) builds it. Per system: [VAV box](vav_box.md), [AHU](ahu.md), [central plant](central_plant.md), [chiller](chiller.md), [cooling tower](cooling_tower.md), [heat pumps and RTUs](heat_pump.md).

## Purpose

Lessons 3 and 8 drive EnergyPlus through `set_actuator` / `get_actuator`. This lesson asks the question a controls tech asks on a new site: **which points exist, which are read-only, and which can be written?**

The script runs six stock EnergyPlus example buildings that cover the common HVAC archetypes. It lists every point the Python API exposes, sorts the writable ones into BAS-style buckets, and exercises one actuator per system. EnergyPlus does all of the building and equipment physics. Python only discovers points and writes, reads back and releases actuators.

| Example | System |
| --- | --- |
| `HeatPump` | Single-speed air-to-air heat pump |
| `MultiSpeedHeatPump` | Multispeed heat pump with compressor speed control |
| `RefBldgSmallOfficeNew2004_Chicago` | Small office with packaged single-zone RTUs |
| `5ZoneAirCooled` | VAV AHU with reheat, air-cooled chiller and boiler |
| `RefBldgLargeOfficeNew2004_Chicago` | Large office with VAV AHUs, chillers, boiler and cooling tower |
| `CoolingTower_VariableSpeed` | Variable-speed cooling tower and condenser pump |

## Run

From the repository root, with EnergyPlus installed:

~~~bash
python labs/tutorial11/inventory.py
~~~

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial11\inventory.py
~~~

The EnergyPlus folder is found in this order: `--root`, then the `ENERGYPLUS_DIR` environment variable, then common install folders such as `~/EnergyPlus`, `/usr/local`, `/opt` and `C:\`. The run takes less than a minute and rewrites [`POINTS_LIST.md`](POINTS_LIST.md). The committed list was generated on EnergyPlus 26.1.0. To choose an install, use `--root /path/to/EnergyPlus-26-1-0` or `--root C:\EnergyPlusV26-1-0`.

## Points by HVAC system type

Each system type has its own page with a **readable vs writable matrix**: the BAS point, the Python API call, the EnergyPlus variable, meter, component type and control type, the key, the units, and a safe-write note. Every row was resolved against real EnergyPlus 26.1.0 output from the shipped example named in the row.

| System | Page | Readable | Writable | Key control handles | Example IDF sources |
|---|---|---:|---:|---|---|
| VAV terminal box with hot-water reheat | [vav_box.md](vav_box.md) | 24 | 12 | Damper position (read only), zone setpoints, airflow and reheat water flow limits at the inlet nodes | `5ZoneAirCooled`, `RefBldgLargeOfficeNew2004_Chicago` |
| Air handling unit: supply and return fans, coils, economizer | [ahu.md](ahu.md) | 32 | 16 | SAT reset schedule, SAT node setpoint, outdoor airflow, fan flow and pressure rise, air loop availability | `5ZoneAirCooled`, `5ZoneReturnFan`, `RefBldgLargeOfficeNew2004_Chicago` |
| Central plant: CHW/HW loops, primary/secondary pumps, boiler | [central_plant.md](central_plant.md) | 32 | 15 | CHW and HW supply schedules, pump flow, loop and boiler on/off supervision | `5ZoneAirCooled`, `RefBldgLargeOfficeNew2004_Chicago`, `5ZoneVAV-Pri-SecLoop` |
| Chiller: air-cooled and water-cooled | [chiller.md](chiller.md) | 25 | 12 | Chiller on/off supervision (staging), chiller outlet setpoint, CHW schedule | `5ZoneAirCooled`, `AirCooledElectricChiller`, `RefBldgLargeOfficeNew2004_Chicago`, `5ZoneVAV-Pri-SecLoop` |
| Cooling tower: single-speed, two-speed, variable-speed | [cooling_tower.md](cooling_tower.md) | 25 | 11 | Tower on/off supervision, condenser loop schedule and setpoint, condenser pump flow | `RefBldgLargeOfficeNew2004_Chicago`, `CoolingTower_VariableSpeed`, `CoolingTower_TwoSpeed`, `CoolingTower_FluidBypass` |
| Heat pumps and packaged rooftop units | [heat_pump.md](heat_pump.md) | 17 | 12 | Zone setpoints, compressor speed level, unitary load request, outdoor airflow | `HeatPump`, `MultiSpeedHeatPump`, `RefBldgSmallOfficeNew2004_Chicago` |
| **All system pages** | | **155** | **78** | | |

The counts are rows on each page, not every point in the model. [POINTS_LIST.md](POINTS_LIST.md) has the complete generated inventory for the six examples. The VAV box page links the existing [VAV_REHEAT.md](VAV_REHEAT.md) boundary study.

## get_actuator_value vs set_actuator_value

Both calls take the integer handle from `get_actuator_handle(state, component_type, control_type, key)`.

| Call | Direction | What it does |
|---|---|---|
| `set_actuator_value(state, handle, value)` | Write | Overrides the actuator with `value`. The override stays in force every timestep until `reset_actuator(state, handle)` hands control back to EnergyPlus |
| `get_actuator_value(state, handle)` | Read | Returns the most recent value of that actuator. While an override is held it echoes the override, so it confirms the command was received. It is **not** equipment feedback |
| `reset_actuator(state, handle)` | Release | Removes the override so the EnergyPlus controllers and schedules drive the point again |

To see what the equipment actually did, read an output variable with `get_variable_value`, for example the flow or temperature downstream of the actuator. The EnergyPlus 26.1 Python API has no `get_sensor_value`: "sensor" readings are output variables (`get_variable_handle` / `get_variable_value`), internal variables (`get_internal_variable_handle` / `get_internal_variable_value`, constants such as design sizes) and meters (`get_meter_handle` / `get_meter_value`). An `EnergyManagementSystem:Sensor` is an Erl input and is not needed from Python.

Rules that apply to every write:

- Handles are only valid after `api.exchange.api_data_fully_ready(state)` is true. A handle of `-1` means the point does not exist in this model; check names with `api.exchange.get_api_data(state)`.
- Keys are not case-sensitive. Units are SI: temperatures in °C, air and water flows in kg/s, rates in W.
- A command is clipped at equipment limits. The live probe below shows a pump asked for 5 kg/s that could only deliver 1.38 kg/s.
- A node setpoint actuator exists on nearly every node. Writing it only changes equipment behavior when a setpoint manager or controller uses that node, so the system pages say "Effective" where the example places a setpoint there.
- Always `reset_actuator` at the end of a test so the next hours run under normal control.

## How to read the points list

| Bucket | Meaning |
| --- | --- |
| HVAC Equipment & Supervisory Control | BAS-style writable points: fans, pumps, coils, outdoor air controllers, unitary load and speed controls, air loop availability, plant loop and component on/off supervision, zone setpoints |
| Schedules | Schedule value actuators |
| System Node Setpoints | Node setpoint actuators. They exist on nearly every node, but a node setpoint only drives equipment when a setpoint manager or controller uses that node |
| Building / Weather / Surface / Other | Surfaces, materials, curves, weather, internal gains, infiltration and autosizing actuators |

Read points are output variables, internal variables and meters. A resolved actuator handle means the point can be written. It does not prove the equipment responds, which is why the list includes a live probe.

## Live actuator probe

Each system runs its design day twice. The baseline run writes nothing. The override run writes one actuator for 60 minutes and calls `reset_actuator`. [POINTS_LIST.md](POINTS_LIST.md#live-actuator-probe) answers six separate questions:

discovered → handle resolved → command echoed → response observed → target tracked → recovery observed

They are kept apart because each can be true without the next. A readback is not equipment feedback. A sensor that moved is a response, but the pump may still be far from the commanded flow. Each signal has its own unit and tolerance, and each probe its own settling and recovery time.

If a run fails, intervals are missing or differ, a value is not finite, the write does not read back or the equipment is not in the right operating condition, the probe is **invalid**. It is never reported as "unchanged", and the script exits with an error.

## One VAV reheat box as a twin

[`vav_reheat.py`](vav_reheat.py) sets the four conditions around a VAV box (supply air temperature, airflow, reheat and hot-water temperature) and reads leaving air and zone temperature. It runs in EnergyPlus `5ZoneAirCooled` and in the two BOPTEST 0.9.0 cases with VAV reheat. [VAV_REHEAT.md](VAV_REHEAT.md) has the results.

~~~bash
python labs/tutorial11/vav_reheat.py --root /path/to/EnergyPlus-26-1-0 --boptest http://127.0.0.1:5000
~~~

It needs EnergyPlus 26.1 and the BOPTEST service of [Lesson 9](../tutorial09/README.md), and takes a few minutes.

| Limit | Where |
| --- | --- |
| Water flow is set, not a valve position | EnergyPlus |
| Airflow follows the damper and is not set directly | Both BOPTEST cases |
| Hot-water temperature is fixed at 45 °C | `multizone_office_simple_air` |
| Hot-water temperature is set for the whole plant | EnergyPlus, `multizone_office_complex_air` |

On a real box, the difference between these outputs and the sensors is the residual. The [paper](../../paper/demystifying-modelica-boptest-cdl.pdf) has the bench plan and a table of what each residual pattern can mean. No real box has been compared yet.

## Things to notice

- **Most handles are not HVAC controls.** Node setpoints and building, weather and surface actuators outnumber the HVAC points in every model.
- **A command has bounds.** The chilled-water pump `CW CIRC PUMP` in `CoolingTower_VariableSpeed` accepts 5 kg/s and reads it back, but its maximum is 1.38 kg/s and that is what flows. The baseline was about 0.23 kg/s, so the sensor "moved" without reaching the command. The probe now uses the condenser pump, `COND CIRC PUMP`, at 1 kg/s, which it can reach.
- **Check that the equipment can run first.** An earlier version of this lesson wrote compressor speed 1 on the January design day and saw zone heating drop from 3,846 W to zero. That was not a compressor test. It is −17.3 °C outdoors, below the −8 °C limit in the model, so the compressor was already locked out and the gas backup coil carried the load; the write switched that off too. The probe now runs on the July design day while the compressor is cooling: stage 2 is tracked, compressor gas use falls from 9.6 to 5.9 kW, and the room warms because stage 4 was needed.
- **Recovery takes time.** After the heating pump in the large office is released, it is still outside tolerance four hours later, because the building cooled during the hold and needs extra heat. That is reported as "no", not hidden by an average.

These are probes of simulated equipment. They say which points are worth testing on a real site, not how that site will respond.
