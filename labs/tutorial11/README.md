# Lesson 11 · EnergyPlus BAS points list: what can be read and written

[Course home](../../README.md) | [Previous: Lesson 10](../tutorial10/README.md)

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

The EnergyPlus folder is found in this order: `--root`, then the `ENERGYPLUS_DIR` environment variable, then common install folders such as `~/EnergyPlus`, `/usr/local`, `/opt` and `C:\`. The run takes about a minute and rewrites [`POINTS_LIST.md`](POINTS_LIST.md). The committed list was generated on EnergyPlus 24.2.0. Regenerate it on 26.1 with `--root /path/to/EnergyPlus-26-1-0` or `--root C:\EnergyPlusV26-1-0`.

## How to read the points list

| Bucket | Meaning |
| --- | --- |
| HVAC Equipment & Supervisory Control | BAS-style writable points: fans, pumps, coils, outdoor air controllers, unitary load and speed controls, air loop availability, plant loop and component on/off supervision, zone setpoints |
| Schedules | Schedule value actuators |
| System Node Setpoints | Node setpoint actuators. They exist on nearly every node, but a node setpoint only drives equipment when a setpoint manager or controller uses that node |
| Building / Weather / Surface / Other | Surfaces, materials, curves, weather, internal gains, infiltration and autosizing actuators |

Read points are output variables, internal variables and meters. A resolved actuator handle means the point can be written. It does not prove the equipment responds, which is why the list includes a live probe.

## Live actuator probe

For each system the script runs the design day twice. The baseline run writes nothing. The override run writes one actuator for 6 zone timesteps and then calls `reset_actuator`. The probe table reports the actuator readback before the write, the value written, the readback while held, and the readback after reset, plus an independent sensor compared with the baseline.

Readback shows that the API accepted the override. The sensor shows whether the equipment responded. `get_actuator_value` keeps returning the last written value after a reset, so judge the release by the sensor returning to its baseline.

## Things to notice

- Most actuator handles are not HVAC controls. Node setpoints and building, weather and surface actuators outnumber the HVAC points in every model.
- A written value is a request. The condenser pump in `CoolingTower_VariableSpeed` accepts 5 kg/s but delivers about 1.4 kg/s.
- Compressor speed control needs care. Writing speed level 1 to the multispeed heat pump on the heating design day stopped zone heating while it was held, and heating resumed after the reset.
