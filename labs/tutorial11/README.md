# Lesson 11 · EnergyPlus BAS points list: what can be read and written

[Course home](../../README.md) | [Previous: Lesson 10](../tutorial10/README.md) | [Next: Lesson 12](../tutorial12/README.md)

**Open on GitHub:** [POINTS_LIST.md](POINTS_LIST.md) is the generated points list. [`inventory.py`](inventory.py) builds it.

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
