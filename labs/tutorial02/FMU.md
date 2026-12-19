# What is an FMU, and how does it control an EnergyPlus house?

[Lesson 2](README.md) · [2A Build](#2a-build) · [2B Test](#2b-test) · [2C Connect](#2c-connect) · [2D Scale](#2d-scale)

**Can you make the heating call change while the room stays at 22°C?** First build a thermostat. Test it with a scripted sensor. Then let EnergyPlus supply the temperature.

A **Functional Mock-up Unit (FMU)** is a packaged model that another program can run. In this lab the model is a thermostat. The `.fmu` file is a ZIP archive containing a description of the signals (`modelDescription.xml`) and compiled code for the target platform. [FMI](https://fmi-standard.org/) is the standard that tells programs how to exchange values with the model.

Think of the XML as a controller's point list. It tells you where the temperature goes and which points report a call. The code inside makes the decisions. Each running copy remembers its own previous calls. The house, weather and energy calculations live in EnergyPlus.

## One design, two paths

~~~text
HeatingThermostat.mo  (the control sequence you edit)
  |
  +-- Simulation, Lessons 2 and 3
  |     OpenModelica compiles the .mo into HeatingThermostat.fmu
  |     Python runs the FMU and exchanges values with EnergyPlus
  |
  +-- Classroom examples, Lesson 4
        Check the course JSON fixture against the .mo
        Build a graph of blocks and wires
          +-- Fill a JavaScript template for a Normal Framework example
          +-- Illustrative Niagara archive if optional tools are absent

  +-- Optional exchange exercise (Lesson 4 CXF lab)
        modelica-json exports CXF JSON-LD from the .mo
        pybog reads CXF and builds the Niagara archive directly
~~~

**The FMU is the executable reference for this simulation.** The integration examples use the source description. They never unpack an FMU to recover the original CDL wiring. The point list alone cannot tell you which blocks a programmer connected internally.

[Follow a single wire through CDL, CXF, flat JSON and JSONL](../tutorial04/graph_pipeline/CXF.md#one-wire-in-four-representations). The graph comparison checks how blocks are connected. The FMU comparison checks how the thermostat responds over time.

## 2A Build

Run these PowerShell commands from the repository root after the [course setup](../../README.md#quick-start-windows). You can do 2A and 2B without EnergyPlus or OpenStudio.

### What comes with CDL?

| Part | What it provides |
| --- | --- |
| [ASHRAE Standard 231](https://data.ashrae.org/standard231/) | The Control Description Language (CDL) for specifying control sequences. |
| [Buildings 13.0.1](https://simulationresearch.lbl.gov/modelica/releases/v13.0.1/help/Buildings_Controls_OBC_CDL.html) | Modelica implementations of CDL ports, arithmetic, logic, timers, hysteresis and PID blocks. |
| [Our thermostat](models/HeatingThermostat.mo) | The selected blocks, connections, port names, units and switching thresholds. |
| [OpenModelica](https://build.openmodelica.org/Documentation/OpenModelica.Scripting.buildModelFMU.html) | The compiler that exports the FMU. |
| [FMPy](https://fmpy.readthedocs.io/en/latest/) | The Python library that loads and steps the compiled controller. |

### Read the wiring

Open [HeatingThermostat.mo](models/HeatingThermostat.mo). Follow the heating side first.

~~~text
TSetHeat ──► u1 ┌──────────┐              ┌────────────┐
                │ Subtract │── error ────►│ Hysteresis │──► heating
TRoom ─────► u2 └──────────┘              └────────────┘
~~~

1. Declare a `RealInput` for each temperature and a `BooleanOutput` for each call. These top-level ports are how the outside world talks to this block.
2. Connect the heating setpoint to `errHea.u1` and the room sensor to `errHea.u2`. If the setpoint is 23°C and the room is 22°C, the error is +1 K. For cooling the subtraction goes the other way.
3. Connect the error to `Hysteresis`. The [library block](https://github.com/lbl-srg/modelica-buildings/blob/v13.0.1/Buildings/Controls/OBC/CDL/Reals/Hysteresis.mo) requires you to supply `uHigh` and `uLow`. We chose +0.5 and −0.5 K. Its previous state defaults to `false`. The first measurement can turn it on immediately.

### Export the controller

~~~powershell
$py = ".\.venv\Scripts\python.exe"
$lab = ".\labs\tutorial02"
omc --version
omc "$lab\install.mos"                # once to install Buildings 13.0.1
& $py -m pip install FMPy             # once in this environment
& $py "$lab\export_fmu.py"
~~~

Open `build/export_fmu.mos` under Lesson 2. [The exporter](export_fmu.py) loads Buildings, loads the thermostat source and asks OpenModelica to run this command.

~~~modelica
buildModelFMU(HeatingThermostat, version="2.0", fmuType="cs",
              fileNamePrefix="HeatingThermostat");
~~~

We choose **co-simulation** (`cs`) so Python can advance the controller with `doStep`. OpenModelica's scripting default is Model Exchange (`me`), which uses a different interface. Export `HeatingThermostat`. `ThermostatTest` contains scripted sensor readings for testing.

**Checkpoint** — Find `build/HeatingThermostat.fmu`. If export fails, read `build/export_fmu.log`. Rebuild after editing the Modelica wiring. A Windows binary needs a compatible host.

## 2B Test

Keep EnergyPlus closed. In the same PowerShell window run the [bench test](try_fmu.py).

~~~powershell
& $py "$lab\try_fmu.py"
~~~

The first lines come from `modelDescription.xml` inside your FMU. Look for three real inputs in kelvin (`TSetHeat`, `TSetCool`, `TRoom`) and two Boolean outputs (`heating` and `cooling`).

| What you want to change | What you do in this lab |
| --- | --- |
| Heating or cooling setpoint | Send another input. Changing the separation between setpoints changes the neutral band. |
| Hysteresis around each setpoint | The exported thresholds are fixed parameters. Our runner uses their compiled values. To change them here, edit both blocks and rerun Lesson 2. The scripted tests follow the new width. |
| Occupied and unoccupied hours | A caller could supply scheduled setpoints through the existing ports. For a controller that chooses its own mode, add the occupancy logic and rebuild. |
| A wall, window or HVAC system | Change the EnergyPlus model and start a new simulation. Reuse the FMU if its point mapping still fits. |

The script sends seven sets of inputs to **one running FMU**. Read the first four rows.

| Step | Heat setpoint | Cool setpoint | Room | Heating | Why |
| --- | ---: | ---: | ---: | --- | --- |
| 1 | 21°C | 24°C | 22°C | Off | Already warm enough |
| 2 | 23°C | 24°C | 22°C | On | Error exceeds +0.5 K |
| 3 | 22°C | 24°C | 22°C | On | Zero error, previous call holds |
| 4 | 21°C | 24°C | 22°C | Off | Error falls below −0.5 K |

**Try it yourself.** Each `--point` takes heating setpoint, cooling setpoint and room temperature in °C, in that order. Predict the last call before you run it.

~~~powershell
& $py "$lab\try_fmu.py" --point 21 24 20 --point 21 24 21.5 --point 21 24 21.6
& $py "$lab\try_fmu.py" --point 21 24 21.5
~~~

Heating stays on at exactly 21.5°C and turns off at 21.6°C. The second command starts fresh. At the same 21.5°C you now get **off** because the previous call starts off. No rebuild was needed.

## 2C Connect

Now use the [EnergyPlus and OpenStudio setup](../../README.md#prerequisites). The IDF is the EnergyPlus input file describing the building and its systems. The Python runner hosts the FMU and calls the EnergyPlus API. You do not add the FMU to this IDF.

~~~text
       EnergyPlus room temperature ───────┐
                                         ▼
       Heating and cooling setpoints ──► FMU
                                         │ heating / cooling calls
                                         ▼
       Python commands heat-pump thermostat setpoints and availability
                                         │
                                         ▼
       EnergyPlus calculates the next room temperature ↺
~~~

~~~powershell
$lab = "labs\tutorial03"
& $py "$lab\run_cosim.py" --controller fmu
~~~

[Follow the code](../tutorial03/run_cosim.py) by searching for these names in order.

| Where | What happens for one zone step |
| --- | --- |
| `on_begin` | After warmup, read `ZONE ONE` mean air temperature. Use the setpoints loaded at startup from Lesson 0 results or the 21/24°C house defaults. |
| `FmuIntervalClock.advance` | Convert °C to K by adding 273.15, write three values with `setReal`, advance once by 600 seconds at the default cadence, then read the two calls with `getBoolean`. |
| `heat_pump_actuator_targets` and `apply_cdl_control` | Map the calls to zone setpoints and `CDLHeatPumpAvail`. With both calls off, availability is 0. |
| `on_end` | Record the resulting room temperature. It becomes the next sensor value within this weather period. |
| `verify_heat_pump_response` | After the run, compare sensible delivery and supply flow with the commanded mode. |

**Check the handoff.** Read the first few steps from the run you just made.

~~~powershell
Import-Csv "$lab\energyplus\cosim\cosim.csv" |
    Select-Object -First 6 time,T_in_C,heating,cooling,supply_flow_kg_s,supply_temp_C,heat_mean_W,zone_C |
    Format-Table -AutoSize
~~~

Find a heating call. Look for airflow, 40°C supply air and positive sensible heating. Compare `zone_C` with the next row's `T_in_C`. When flow is zero, the supply node can still show a temperature. No air is being delivered.

In our January run the room started one step at 20.00°C. The FMU called for heat. Python commanded 0.263 kg/s at 40°C. EnergyPlus reported a mean 4.56 kW of sensible heating and a final room temperature of 22.89°C. **The controller only requested heat.** The air conditions came from the Python equipment mapping and the heat transfer came from EnergyPlus.

## 2D Scale

Imagine two rooms at 21°C with a heating setpoint of 21°C. One just warmed up from 20°C and the other cooled from 22°C. **Should they have the same heating call?** The first should still be on and the second should still be off. Sharing one thermostat's memory across rooms would lose that distinction.

**Test two rooms on the bench.** Run two copies of the compiled thermostat side by side with scripted sensors.

~~~powershell
& $py "labs\tutorial02\try_fmu.py" --two-rooms
~~~

On the second row both sensors read 21°C. Room A still calls for heat and B stays off. On the fourth row both read 21°C again, but the calls have swapped. This tests independent memory. The EnergyPlus exercise still has one conditioned room.

### From one thermostat to a 100-zone office

| Stage | Build and verify before expanding |
| --- | --- |
| Two rooms | Give each zone independent controller state. Tag each measurement and command with the zone, units and simulation time. |
| One air handler and a few VAV boxes | Replace IdealLoads with actual terminals, fans and coils. Test minimum airflow, reheat and discharge air temperature. Check what responds to each override. |
| Several air handlers | Route zone requests to the correct air handler. Test supply temperature and static pressure resets under mixed loads. |
| Boilers and chillers | Model the water loops and equipment. Verify staging, minimum flow, start delays and part-load performance. |
| 100 zones | Compare separate controller instances with one larger FMU containing repeated blocks. Benchmark runtime, check for shared state and replay the same inputs after a reset. |

Check the [available EnergyPlus actuators](https://bigladdersoftware.com/epx/docs/25-2/ems-application-guide/ems-application-guide.html) and decide who owns each command. Some equipment loops may need native controls. The ten-minute zone step here is a teaching choice. For time-dependent logic, check the [callback timing](https://energyplus.readthedocs.io/en/v25.2.0/runtime.html) and align inputs and outputs with the simulated clock. Never advance a controller's timer for each solver iteration at the same physical time.

Unity could eventually send setpoints to the Python runner and display readback. The current viewer receives the house data. The bench test demonstrates changing inputs without a Unity connection.

[Back to Lesson 2](README.md) · [Lesson 3 co-simulation](../tutorial03/README.md) · [Lesson 4 deploy pipeline](../tutorial04/README.md)
