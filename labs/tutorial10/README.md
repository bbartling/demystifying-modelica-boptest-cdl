# Lesson 10 · Build a BAS point list from EnergyPlus

For the controls and IoT exercise, start with [Replay a digital twin in shadow mode](shadow.md).

See the [engineering review of Lessons 0–9](review.md).
Start with [139 equipment groups and example keys](equipment.md) extracted from six
[EnergyPlus 26.1 example IDFs](https://github.com/NatLabRockies/EnergyPlus/tree/v26.1.0/testfiles).
This is a standalone lab. Keep Lesson 9 for BOPTEST. No FMU, OpenStudio, weather file or live BAS required.

**Question:** Can Python command a VAV damper, or can it only change an airflow constraint?
Start with SPACE1-1 VAV Reheat in 5ZoneAirCooled. Find the terminal, its inlet and outlet nodes,
the reheat coil and its minimum flow method in the IDF. Search for all those names in the runtime report.
A damper position output alone is insufficient evidence of a writable damper.

## Run from the repository root

~~~powershell
$py = ".\.venv\Scripts\python.exe"
$lab = "labs\tutorial10"
& $py "$lab\inventory.py" --root C:\EnergyPlusV26-1-0
Get-Content "$lab\results\README.md"
Import-Csv "$lab\results\5ZoneAirCooled\points.csv" |
    Where-Object { $_.Key -match 'SPACE1-1' -or $_.Control -match 'Flow' } |
    Format-Table -AutoSize
~~~

Use matching stock ExampleFiles and pyenergyplus from the same installation. Each child runs
design days (-D) in its own process. Inspect eplusout.err in the corresponding results subfolder
for warnings and failures. A missing example stops catalog generation. Use --one HeatPump for
a single scan, or --static for only the local equipment table. The full run rebuilds the index.
Output files are local and replaced on reruns. Keep copies when comparing versions.

## Interpret a point

| Report | Evidence | Limitation |
| --- | --- | --- |
| Read | OutputVariable, InternalVariable or OutputMeter handle resolved | An internal design quantity may be constant. A meter is an aggregate. |
| Write candidate | Actuator handle resolved using component, control and unique key | May be sizing-only, ignored in this mode or overwritten later |
| Unresolved | Lookup returned a negative handle | Check version, keys and configuration. Zero is valid. |
| Missing | Not registered at this snapshot | Check RDD, EDD, requested outputs, schedules and related nodes before declaring unsupported |

The snapshot is at the first reported zone timestep after warmup. Outputs depend on requests.
The scanner requests five common variables plus the model's existing outputs. For more sensors
add request_variable calls before starting EnergyPlus. Never persist numeric handles across runs.
Use get_variable_value for a measured output and get_actuator_value for command readback.
Plugin globals and trends are excluded. Counts are API records, not unique physical devices.

### Optional write exercise

~~~powershell
& $py "$lab\inventory.py" --one 5ZoneAirCooled --probe
Get-Content "$lab\results\5ZoneAirCooled\points.md" -TotalCount 8
~~~

This exercises one eligible fan pressure or pump flow handle in a disposable stock simulation.
It sets a test value, reads it back, and calls reset_actuator in a finally block during the same
callback. No simulation step elapses. A skipped probe means no eligible handle was found.
Never sweep arbitrary values across every actuator. Different controls use different units,
enumerations, timing and operating limits.

## Field guide for choosing controls

These are search terms from the [26.1 EMS guide](https://bigladdersoftware.com/epx/docs/26-1/ems-application-guide/ems-application-guide.html),
not observed results. Search Name, Control and Key. Some components have no direct command.

| System and example | Candidate controls to look for | Independent evidence to trend |
| --- | --- | --- |
| HeatPump | Unitary HVAC / Sensible Load Request, availability schedule | DX coil rate, supply flow, compressor electricity |
| MultiSpeedHeatPump | Coil Speed Control / Unitary System DX Coil Speed Value | Speed ratio, coil rate, power in the correct mode |
| Small office packaged RTU-style system | AirLoopHVAC availability, schedule, OA controller | Fan power, mixed air temperature, outdoor flow |
| 5ZoneAirCooled AHU | Fan pressure rise, outdoor air mass flow, node temperature setpoint | Fan electricity, measured airflow, discharge temperature |
| VAV controller and reheat terminal | Minimum airflow schedule if configured, thermostat setpoints | Terminal flow, damper position, reheat rate |
| Chiller | Plant supervisory control, chilled water node setpoint | Evaporator rate, leaving water temperature, power |
| Boiler | Plant branch availability, hot water node setpoint | Fuel rate, flow, leaving temperature |
| Single and variable speed towers | Condenser loop setpoint, branch supervision | Tower fan power, heat rejection, leaving water temperature |
| Constant and variable speed pumps | Pump / Pump Mass Flow Rate | Actual flow and pump power. A flow override does not convert a fixed-speed pump into a VFD. |

### Prove a response

1. Run a native baseline and save the trend. Pick a time when the equipment carries load.
2. Repeat with the same weather and initial conditions. Change one supported command before
   the equipment solves, hold across multiple intervals, then release. Check callback order.
3. Compare aligned command, independent output and recovery against baseline. For example,
   a fan running without coil cooling is inconclusive for compressor operation.
4. Record IDF version, key, callback, units, duration, threshold and outcome. Classify unloaded
   or overridden tests as inconclusive. See [Lesson 8](../tutorial08/README.md).

Keep heat balances in EnergyPlus. Prefer schedules, availability and native setpoints when
testing supervisory logic. A load request is a demand, not guaranteed delivery. If you need
damper angle to determine pressure-dependent flow, first investigate AirflowNetwork and the
terminal model. Missing command access alone does not justify replacing the heat balance.
Use a custom component only when its behavior is missing and matters to the experiment.

## Scan your own building

~~~powershell
& $py "$lab\inventory.py" --idf .\DemoHeatPump.idf
~~~

Use a trusted self-contained 26.1 IDF with design days. For a model with weather run periods
instead, append --weather C:\EnergyPlusV26-1-0\WeatherData\USA_CO_Golden-NREL.724666_TMY3.epw
and enable weather runs in SimulationControl. Use a location-matched EPW for performance studies.
See results/custom-DemoHeatPump/points.md. Custom scans issue no actuator commands. Existing
model scripts and EMS still run. Each report covers only its own model and version.
