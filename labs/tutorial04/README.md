# Lesson 04 — Introduction to ASHRAE CDL: heating thermostat

[Course home](../../README.md) | [Previous: Lesson 03](../tutorial03/README.md) | [Next: Lesson 05 (optional)](../tutorial05/README.md)

![CDL thermostat FMU switching the Lesson 01 house in EnergyPlus, January 1-7](images/cosim_january.png)

*This lesson's result: the CDL thermostat, exported as an FMU, switching the ideal-loads heating of the Lesson 01 house in EnergyPlus for January 1-7 (Chicago O'Hare TMY3 weather). Every lesson uses the same house, defined once in [labs/house.json](../house.json); the OpenStudio view of it is in [Lesson 01](../tutorial01/README.md).*

## Learning objectives

Build a portable HVAC control sequence for the house using elementary blocks from the LBNL Modelica Buildings Library. Learn typed connectors, signal flow, hysteresis, Boolean memory, initialization and an independent functional test. Then leave the 1R1C stand-in from Lessons 2 and 3 behind: export that same thermostat as an FMI co-simulation FMU and run it on the Lesson 01 house in EnergyPlus.

**This lesson's main path does not use SciPy, and it does not integrate the Lesson 02 energy balance.** `scipy.optimize` finished in Lesson 03, where it tuned tau offline. The fitted tau is not an input here. Step 1 simulates only the CDL block against a scripted room temperature. Step 2 is EnergyPlus (the Lesson 01 house, ideal loads, Chicago weather) with the CDL FMU as the heating controller. Unity in Lesson 05 can listen to the same run.

The thermostat's setpoint is 21°C from [labs/house.json](../house.json). Step 1 still reads that setpoint through Lesson 02's `house_rc.py`, which needs the Chicago weather file. The co-simulation uses the OpenStudio-bundled EnergyPlus, because that is the engine the Lesson 01 IDF was written for and it includes `pyenergyplus`. The lab was run on Windows with OpenModelica 1.26.3 and Buildings Library 13.0.1 for the nine checkpoints and the four transition times.

## Directory checklist — before and after running

Immediately after cloning:

~~~text
tutorial04/
  .gitignore
  README.md
  install.mos
  run_all.py
  export_fmu.py                 # OpenModelica buildModelFMU, FMI 2.0 co-simulation
  run_cosim.py                  # EnergyPlus Python API + FMPy
  run_rc_check.py               # optional 1R1C appendix, not started by run_all.py
  plot_figures.py               # optional 1R1C figures, no OpenModelica required
  models/
    HeatingThermostat.mo
    ThermostatTest.mo
    HouseClosedLoop.mo          # appendix only
~~~

After running the simulation:

~~~text
tutorial04/
  build/
    house_rc.json
    HouseData.mo
    ThermostatTest/
      simulate.mos
      compiler.log
      ThermostatTest_res.csv
    HouseClosedLoop_mild/
      simulate.mos
      compiler.log
      HouseClosedLoop_res.csv
    HouseClosedLoop_design/
      ... the same files
    ... additional compiler-generated files
~~~

The Buildings Library is installed in OpenModelica's library location, not copied into this lesson. `build/` and `energyplus/` are ignored, including the FMU. `images/` is tracked: the co-simulation runner writes `cosim_january.png` and `cosim_heating.png` there, and the appendix script writes the 1R1C figures.

## 1. What is CDL?

Control Description Language (CDL) is a restricted Modelica-based language for expressing control sequences, standardized in ANSI/ASHRAE Standard 231. The goal is to represent sequences in a form that can be simulated, exchanged and translated without tying their meaning to one BAS vendor.

| Concept | Role |
|---|---|
| Modelica | General equation-based modeling language |
| CDL | Restricted language for control descriptions |
| OpenModelica | Compiler and simulation environment |
| Buildings Library | Modelica library including CDL elementary blocks |
| EnergyPlus | Detailed building physics simulator |
| BOPTEST | Repeatable building control testing environment |

A native Modelica differential equation is not automatically CDL. Conversely, a building physics model connected to a CDL controller does not itself need to be CDL. A successful OpenModelica run alone is not a formal CDL conformance certificate.

## 2. Windows workstation setup

Install OpenModelica and Python as in Lesson 2. The intended compiler is OpenModelica 1.26.3. This lesson targets Buildings 13.0.1; verify installation and compatibility locally.

From your workspace, clone the repository if needed:

~~~powershell
git clone https://github.com/bbartling/demystifying-modelica-boptest-cdl.git
cd demystifying-modelica-boptest-cdl
~~~

If already cloned, run git pull from the repository root.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:OPENMODELICAHOME = "C:\Program Files\OpenModelica1.26.3-64bit"
$env:Path = "$env:OPENMODELICAHOME\bin;$env:Path"
$env:OMC_EXE = "$env:OPENMODELICAHOME\bin\omc.exe"
omc --version
~~~

Adjust the installation path if necessary. The runner prefers OMC_EXE over PATH. Run it with the repository's virtual environment; it imports Lesson 02's house_rc.py, so keep the whole repository together. Set ENERGYPLUS_DIR if EnergyPlus is not in its default folder.

## 3. Install the Buildings Library

~~~powershell
omc .\labs\tutorial04\install.mos
~~~

The script updates the OpenModelica package index and requests Buildings 13.0.1 using exactMatch. Review the returned Boolean values and diagnostic strings; installation requires network access. OpenModelica's library manager installs packages and dependencies in its library location, not in the lesson source tree.

If the requested version cannot be installed, inspect the package manager diagnostics rather than silently switching library versions. OMEdit's library manager is another option. The simulation log prints the loaded Buildings version; confirm that it matches 13.0.1.

Reference: [Buildings 13.0.1 CDL real blocks](https://simulationresearch.lbl.gov/modelica/releases/v13.0.1/help/Buildings_Controls_OBC_CDL_Reals.html).

## 4. Define the sequence before writing code

The room and setpoint are reported to the learner in °C. The harness converts both to kelvins at the CDL inputs. For a setpoint of 21°C and a room at 20°C, the controller subtracts 293.15 K from 294.15 K and gets a heating error of +1 K. Always convert both absolute readings to the same scale before taking their difference. [Buildings Library guidance on signal units](https://simulationresearch.lbl.gov/modelica/userGuide/development.html)

$$e=T_{set}-T_{room}$$

For a 21°C setpoint (69.8°F), use a symmetric 1 K total hysteresis band, or 1.8°F. The lower room-temperature threshold is 20.5°C and the upper threshold is 21.5°C.

- When heating is off, turn it on only when error exceeds +0.5 K.
- When heating is on, turn it off only when error falls below -0.5 K.
- Between the thresholds, retain the previous output.
- At either threshold exactly, retain the previous output.
- Initialize the previous output to false.

These inequalities are the semantics of the selected CDL Hysteresis block. Other comparison blocks can have different equality rules.

~~~mermaid
stateDiagram-v2
    [*] --> OFF
    OFF --> ON: error greater than +0.5 K
    ON --> OFF: error less than -0.5 K
    OFF --> OFF: otherwise
    ON --> ON: otherwise
~~~

Hysteresis reduces repeated switching due to small temperature fluctuations. It does not implement minimum on/off times, equipment safeties, sensor-failure detection or anti-short-cycle protection. This is a simulation-only educational controller, not a production boiler or compressor sequence.

## 5. Construct the CDL controller

~~~mermaid
flowchart LR
    S["TSet: Real"] -->|u1| E["CDL Reals.Subtract"]
    T["TRoom: Real"] -->|u2| E
    E -->|error| H["CDL Reals.Hysteresis"]
    H --> Y["heating: Boolean"]
~~~

Open [HeatingThermostat.mo](models/HeatingThermostat.mo).

~~~modelica
block HeatingThermostat
  Buildings.Controls.OBC.CDL.Interfaces.RealInput TSet(
    final quantity="ThermodynamicTemperature", final unit="K", displayUnit="degC")
    "Heating setpoint";
  Buildings.Controls.OBC.CDL.Interfaces.RealInput TRoom(
    final quantity="ThermodynamicTemperature", final unit="K", displayUnit="degC")
    "Measured room air temperature";
  Buildings.Controls.OBC.CDL.Interfaces.BooleanOutput heating;
  Buildings.Controls.OBC.CDL.Reals.Subtract err;
  Buildings.Controls.OBC.CDL.Reals.Hysteresis hys(
    uLow=-0.5, uHigh=0.5, pre_y_start=false);
equation
  connect(TSet, err.u1);
  connect(TRoom, err.u2);
  connect(err.y, hys.u);
  connect(hys.y, heating);
end HeatingThermostat;
~~~

The connectors describe the interface. Subtract computes setpoint minus room temperature. Hysteresis stores the Boolean state and implements the threshold transitions. The connect statements express signal connections; their textual order is not an imperative scan order.

This is a CDL-style composite controller built from library elementary blocks. The hysteresis semantics were checked against the Buildings 13.0.1 block documentation and source (the output stays true while the input is at or above uLow, and becomes true only when the input is above uHigh), and the simulation exercises them. We have not run a dedicated CDL translator or conformance checker. Do not label it formally certified.

## 6. Build a separate native Modelica test harness

[ThermostatTest.mo](models/ThermostatTest.mo) drives the controller with piecewise-constant temperatures. Its time-dependent if expressions belong to the test harness, not the portable controller.

The setpoint is a parameter, TSet = HouseData.TSetC, the house heating setpoint of 21°C, and each room temperature is written as an offset from it, so the test follows labs/house.json if the setpoint changes. Each input lasts 60 seconds, and we test the output at the midpoint of each interval to avoid ambiguity from pre-event and post-event CSV rows.

| Interval (s) | Room °C | Error K | Expected heating | Reason |
|---|---:|---:|---|---|
| 0–60 | 21 | 0 | OFF | Initial memory |
| 60–120 | 20 | 1 | ON | Above upper error threshold |
| 120–180 | 21 | 0 | ON | Retain state |
| 180–240 | 22 | -1 | OFF | Below lower error threshold |
| 240–300 | 21 | 0 | OFF | Retain state |
| 300–360 | 20.5 | 0.5 | OFF | Equality does not turn on |
| 360–420 | 20 | 1 | ON | Turn on |
| 420–480 | 21.5 | -0.5 | ON | Equality does not turn off |
| 480–540 | 22 | -1 | OFF | Turn off |

Expected transitions occur at 60, 180, 360 and 480 seconds. Notice that 21°C can produce either ON or OFF depending on prior history. A stateless comparison cannot reproduce that behavior.

## 7. Compile, simulate and validate

From the repository root:

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial04\run_all.py
~~~

The runner (run_all.py) first writes build/house_rc.json and build/HouseData.mo with Lesson 02's house_rc.py. For each model it creates build/<name>/simulate.mos, loads Buildings, HouseData.mo and the local models, checks the model and simulates it to CSV. For the open-loop test that is 540 seconds with one-second output intervals. It runs OMC with that folder as its working directory, captures compiler.log and removes stale result CSVs before running.

Python checks simulation success, the final timestamp, nine independently specified Boolean checkpoints (one per plateau, each with its room temperature) and the exact transition times. Expected messages for this part:

~~~
PASS: all nine thermostat checkpoints
PASS: transitions at 60, 180, 360, 480 s
~~~

The runner then exports the FMU and co-simulates January 1–7 (section 9) and ends with `PASS: Lesson 4 complete`.

The runner also stops with a clear message if Buildings 13.0.1 did not load. As a sanity check that the test can fail, changing uHigh from 0.5 to 0.4 in a scratch copy makes a checkpoint assertion fail. This is a functional test of a simulated sequence with synthetic inputs, not a formal verification.

~~~powershell
Get-Content .\labs\tutorial04\build\ThermostatTest\compiler.log -Tail 40
Import-Csv .\labs\tutorial04\build\ThermostatTest\ThermostatTest_res.csv |
    Select-Object -First 10 time,TRoom,heating
~~~

To inspect transition records:

~~~powershell
Import-Csv .\labs\tutorial04\build\ThermostatTest\ThermostatTest_res.csv |
    Where-Object { [math]::Abs([double]$_.time - 60) -lt 1 } |
    Format-Table time,TRoom,heating
~~~

Modelica can emit more than one row at an event time. In the reference run, the rows around 60 s are: 60 s (TRoom 21, heating 0), then a first row about 1e-10 s later (TRoom 21, heating 0) and a second row with the same timestamp (TRoom 20, heating 1). The last row holds the new values, so heating switches from 0 to 1 at 60 s. Change 60 to 180, 360 or 480 to inspect the other transitions. In the CSV, heating is written as 0 or 1.

## 8. Visualize the result

Use the installed pandas and matplotlib dependencies to plot the CSV. From the repository root, start Python:

~~~powershell
.\.venv\Scripts\python.exe
~~~

Paste these commands at the Python prompt:

~~~python
import json
from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt
d = pd.read_csv("labs/tutorial04/build/ThermostatTest/ThermostatTest_res.csv")
setpoint = json.loads(Path("labs/tutorial04/build/house_rc.json").read_text())["heating_setpoint_C"]
plt.step(d.time, d.TRoom, where="post", label="Room")
plt.axhline(setpoint, label="Setpoint")
plt.axhline(setpoint - 0.5, linestyle="--")
plt.axhline(setpoint + 0.5, linestyle="--")
plt.xlabel("Seconds")
plt.ylabel("Temperature (C)")
plt.legend()
plt.show()
~~~

Close the window, then plot the command separately:

~~~python
y = d.heating.astype(str).str.lower().map({"true": 1, "false": 0, "1": 1, "0": 0, "1.0": 1, "0.0": 0})
plt.step(d.time, y, where="post")
plt.yticks([0, 1], ["OFF", "ON"])
plt.xlabel("Seconds")
plt.show()
exit()
~~~

## The plant, before the FMU

The controller in sections 4–8 has been tested on a temperature you typed in. The next program connects it to a building. Write the one-state balance and name the sign and the unit before using it:

$$C\frac{dT}{dt}=UA(T_{out}-T)+Q_{solar}+Q_{heat}.$$

\(UA(T_{out}-T)\) and \(Q_{heat}\) are watts. The loss term is negative when the room is warmer than outdoors. Lesson 03 set \(Q_{heat}=0\) and fit \(\tau=C/UA\) offline. At 21 °C indoors, 0 °C outdoors and zero gains, the appendix predicts about 2.44 kW of loss (\(116\,\mathrm{W/K}\times 21\,\mathrm{K}\); the envelope value is 116.03 W/K). With 5 kW delivered and \(C=15.29\,\mathrm{MJ/K}\), the initial rise is about 0.60 K/h (0.60 °C/h). That arithmetic is the optional appendix at the bottom of this lesson. The EnergyPlus run below does not take the fitted \(\tau\) and does not take the 5 kW heater.

EnergyPlus integrates a zone-air control volume. The air exchanges heat by convection with the inside faces, receives convective internal gains, exchanges outdoor air by infiltration, and receives the sensible HVAC rate. Solar transmitted through the window is absorbed by the surfaces it hits, including the slab; that storage is in the construction, and the zone air sees only the later convection. The attic exchanges heat with the room through the ceiling construction even when there is no interzone airflow. This house has internal gains and a cooling setpoint that is scheduled on its own. Lesson 02's \(C\) is slab plus air in one node. The zone air capacitance is much smaller, so a real 5 kW input would heat the air faster than 0.60 K/h while the surfaces catch up. Expect a different trajectory.

Read the EnergyPlus 25.2 Engineering Reference sections [Basis for the Zone and Air System Integration](https://bigladdersoftware.com/epx/docs/25-2/engineering-reference/basis-for-the-zone-and-air-system-integration.html) and [Ideal Loads Air System](https://bigladdersoftware.com/epx/docs/25-2/engineering-reference/ideal-loads-air-system.html). The analytical appendix stays optional.

## 9. Co-simulate the CDL thermostat with the EnergyPlus house

Step 1 proved the block on a temperature you typed in. Step 2 lets EnergyPlus compute the room, and lets the thermostat decide the heat.

`export_fmu.py` asks OpenModelica for an FMI 2.0 co-simulation FMU of `HeatingThermostat`:

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial04\export_fmu.py
~~~

The script writes `build/export_fmu.mos` (`buildModelFMU(..., version="2.0", fmuType="cs")`) and `build/HeatingThermostat.fmu`. Inputs are `TSet` and `TRoom` in kelvin. The output is the Boolean `heating`. The FMU is a binary for the machine that built it, so it stays gitignored.

`run_cosim.py` loads that FMU with FMPy and the Lesson 01 house (`house.idf` / `house.osm` from `build_model.py house`) with the EnergyPlus Python API that ships inside OpenStudio (EnergyPlus 25.2). FMPy is not in `requirements.txt`. Install it only for this co-simulation: `pip install FMPy`.

Each weather-run zone timestep is one interval \([t_k, t_{k+1}]\) of length \(dt=3600/N\) seconds, where \(N\) is `--steps-per-hour` (the alias is `--cadence`). The default \(N=6\) is 10 minutes. \(N=12\) is 5 minutes. That flag changes both clocks: the EnergyPlus zone timestep and the FMU communication interval. They stay locked. A 5-minute run is a different experiment from a 10-minute run, because the controller is sampled less often or more often and the zone heat balance takes a different step.

On each new zone timestep, after sizing and warmup, the runner does one exchange:

1. Read ZONE ONE air temperature at \(t_k\). That value is `T_in_C`, the temperature presented to the FMU.
2. Set `TSet` and `TRoom` in kelvin, then call `doStep(t_k, dt)` once. The first interval is `doStep(0, dt)`. The clock does not initialize and return, and it does not jump `doStep(0, 2 dt)`.
3. Read the Boolean `heating`. It is the CDL response to the \(t_k\) sensor value, applied on \([t_k, t_{k+1}]\). OpenModelica co-simulation FMUs only update the hysteresis output inside `doStep`, so reading it before the step returns the previous interval's command.
4. Apply that command for the whole interval. **ON** requests the upper-edge ideal-loads heating setpoint, 21.5 °C. **OFF** lowers the heating setpoint to −50 °C. The CDL block turns off only after the sensed temperature has crossed the upper edge (error &lt; −0.5 K). Ideal loads, while ON, is aiming at that same edge, so the room can sit at the edge with the command still ON. A fixed 5 kW heater, full on or full off, would be a different actuator.
5. At \(t_{k+1}\), record the zone temperature and an instantaneous API sample of the sensible heating rate (`heat_sample_W`, also written as the legacy column `heat_W`). With `--udp 127.0.0.1:8765`, send the Lesson 05 datagram. `heatW` is still that API sample, in watts. `cdlHeating` is added as `"ON"` or `"OFF"`. Lesson 05's own `live_stream.py` omits `cdlHeating`; the viewer then shows delivered watts and leaves the CDL command blank.

After EnergyPlus finishes, the runner reads `eplusout.sql` for the weather-run environment only (environment type 3, warmup flag 0, zone timestep, not the variable HVAC system substeps). It keeps `Zone Air System Sensible Heating Rate` (W, average) and `Zone Air System Sensible Heating Energy` (J, sum) for ZONE ONE, and the matching cooling variables when they are present. Cooling is reported on its own. The published heating curve and the weekly kWh use the interval-mean rate. The check is \(\sum W_{mean}\Delta t / 3.6\times 10^6\) against the reported joules, with each row's own interval length. The API sample is drawn as points so it is not mistaken for that mean. Delivered thermal watts are not electric input and not gas input. The Boolean command is not, by itself, proof that the coil ran.

An illustrative two-row reading of `cosim.csv` (these watts are labels for the columns, not a Chicago result):

| | sensor at \(t_k\) | CDL command | setpoint applied on \([t_k,t_{k+1}]\) | delivered sensible | room at \(t_{k+1}\) |
|---|---|---|---|---|---|
| \(t_k=0\), \(t_{k+1}=600\,\mathrm{s}\) | `T_in_C` = 18.0 °C | ON | 21.5 °C | `heat_mean_W` from SQL (the API sample is `heat_sample_W` at 600 s) | `zone_C` |
| \(t_k=600\,\mathrm{s}\), \(t_{k+1}=1200\,\mathrm{s}\) | `T_in_C` = previous `zone_C` | command from that sensor | 21.5 °C if ON, −50 °C if OFF | SQL mean over that 600 s | `zone_C` at 1200 s |

The command step plot uses `where="post"` from \(t_k\), so the first interval is on the chart. The PASS lines then report, as separate quantities, the switch count, the observed room range, the thermal kWh, and the fraction of time the command is ON. ON with little or zero delivered heat is allowed when the room is already warm. OFF is checked against a 50 W tolerance, because the heating setpoint is −50 °C and ideal-loads sensible heating should be about zero; the tolerance is there for solver residual. The 1R1C cycle period and the 20.5/21.5 °C band are not pass/fail limits for this EnergyPlus run. Under heating demand (outdoor below 15 °C and the sensed room below 21 °C) the ON intervals have to deliver at least 100 W more than the OFF intervals, which is the check that the actuator was not ignored.

~~~powershell
pip install FMPy
.\.venv\Scripts\python.exe labs\tutorial04\run_cosim.py
.\.venv\Scripts\python.exe labs\tutorial04\run_cosim.py --steps-per-hour 12
.\.venv\Scripts\python.exe labs\tutorial04\run_cosim.py --udp 127.0.0.1:8765
~~~

In Unity, turn on **Live UDP 8765** before the UDP command if you want the house to color itself during the week. The card's mode pill should read **LIVE CDL + ENERGYPLUS CO-SIM**. Delivered sensible watts and the CDL ON/OFF command are separate readouts. Space still plays the stored year; that mode pill reads **SAVED ANNUAL REPLAY**, which has hourly ideal-loads rates and no CDL command. The default run is January 1–7 at 6 zone timesteps per hour. Repeat it with `--steps-per-hour 12` when you want the 5-minute case. Plots:

~~~text
labs/tutorial04/images/cosim_january.png    outdoor air, ZONE ONE, deadband, CDL command held from t_k
labs/tutorial04/images/cosim_heating.png    command, SQL interval-mean kW, API sample at t_end
labs/tutorial04/energyplus/cosim/cosim.csv  the interval table (gitignored)
~~~

The two `cosim_*.png` files in the repository come from the 6-step `run_all.py` run on the reference Windows machine (OpenModelica with Buildings 13.0.1, OpenStudio 3.11.0 EnergyPlus, FMPy 0.3.32), after the interval-clock and SQL-energy corrections. Those runs printed:

| January 1-7 | 6 steps/hour (10 min) | 12 steps/hour (5 min) |
|---|---:|---:|
| Intervals on a uniform grid | 1,008 x 600 s | 2,016 x 300 s |
| CDL command switches | 389 | 771 |
| Observed room range (ZONE ONE) | 19.19-21.88 °C | 18.45-22.16 °C |
| Sensible heating, SQL interval means (equals the SQL joules) | 262.07 kWh | 217.83 kWh |
| Same total from end-of-interval API samples | 230.32 kWh (12.1% low) | 146.81 kWh (32.6% low) |
| Command ON fraction | 0.628 | 0.431 |

Every run also passed the OFF tolerance, the command-to-setpoint mapping and the actuator-effect check. The sample row is why the heating curve and the kWh come from the SQL means: a reading taken at the end of an interval is not that interval's average.

Look at the right half of the plots. From the interval ending Jan 4 23:00 to the end of the week the outdoor air stays between -22.8 and -3.3 °C, the ideal-loads system holds ZONE ONE at 21.49-21.50 °C (its ON setpoint), the sensed error sits at exactly -0.5 K, and the hysteresis keeps its previous output, so the command never switches OFF again and the delivered heat simply follows the load. That is the sampling-and-boundary lesson from the section above, seen in a real run: an ideal plant that lands exactly on the upper edge never crosses it.

![CDL command, SQL interval-mean heating and the API sample at the end of each interval](images/cosim_heating.png)

`run_all.py` runs the checkpoint test, the FMU export, and this January week, in that order. It stops at the first failure.

## Appendix. Optional 1R1C sanity check

Lessons 2 and 3 reduced the house to one UA and one C so the thermostat could be checked against an energy balance you can differentiate by hand. That plant is still here, and it is optional. It uses Lesson 02's envelope UA and C (116.03 W/K, 15,288,480 J/K, 5 kW heater), not Lesson 03's fitted tau, and it does not call EnergyPlus or SciPy.

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial04\run_rc_check.py
.\.venv\Scripts\python.exe labs\tutorial04\plot_figures.py
~~~

`run_rc_check.py` is the OpenModelica run of [HouseClosedLoop.mo](models/HouseClosedLoop.mo). `plot_figures.py` draws the same closed-form solution without OpenModelica. It freezes one reference scenario: the Lesson 02 envelope UA and C, a 5,000 W heater (the 500 W round-up of that UA at the weather-file cold 0.4th percentile), and outdoor temperatures 0 °C and −20.0 °C. It refuses to draw if the live envelope no longer matches that freeze, so the figure cannot mix a new UA with the old 5,000 W heater. The checked numbers are mild day (0°C) recovery 3.85 h, 11 cycles of 3.40 h, duty 0.487; cold sizing case (constant −20.0°C) recovery 24.73 h, 2 cycles of 18.74 h, duty 0.952.

Three different artifacts live next to each other. `thermostat_open_loop.png` is the native Modelica staircase (`ThermostatTest.mo`), reproduced by `plot_figures.py` without OpenModelica. `closed_loop.png` is the frozen 1R1C appendix, also from `plot_figures.py`, and `run_rc_check.py` is the OpenModelica integration of that same scenario. `cosim_january.png` and `cosim_heating.png` are the EnergyPlus co-simulation, and they are regenerated only by `run_cosim.py`.

![Open-loop staircase and the CDL heating command](images/thermostat_open_loop.png)

*The ThermostatTest input (top) and the hysteresis output (bottom). Switches at 60, 180, 360 and 480 s. Equality at ±0.5 K does not by itself change the output.*

![1R1C closed loop on a mild day and on the constant −20°C sizing case](images/closed_loop.png)

*Exact solution of the Lesson 02 energy balance with the same thermostat. This is the appendix, not the EnergyPlus co-simulation.*

The subsections that used to live here described that 1R1C loop in place. The plant equation, for the appendix only, is still:

~~~modelica
C*der(TRoomC) = UA*(TOutC - TRoomC) + QHeat;
~~~

### The 1R1C run, in detail

This is the appendix plant only. The lesson runner does not execute it.

The open-loop test feeds the thermostat made-up temperatures. Now the heater changes the room, and the room changes what the thermostat sees next. [HouseClosedLoop.mo](models/HouseClosedLoop.mo) connects the same CDL controller to the house:

~~~modelica
model HouseClosedLoop
  parameter Real UA(unit="W/K") = HouseData.UA;
  parameter Real C(unit="J/K") = HouseData.C;
  parameter Real QHeater(unit="W") = HouseData.QHeater;
  parameter Real TOutC = 0;
  parameter Real TStartC = 18;
  HeatingThermostat ctl;
  Buildings.Controls.OBC.CDL.Reals.Sources.Constant setpoint(
    k=Modelica.Units.Conversions.from_degC(HouseData.TSetC));
  Real TRoomC(start=TStartC, fixed=true);
  Real QHeat(unit="W");
  Real EHeat(unit="J", start=0, fixed=true);
  Boolean heating;
equation
  connect(setpoint.y, ctl.TSet);
  ctl.TRoom = Modelica.Units.Conversions.from_degC(TRoomC);
  heating = ctl.heating;
  QHeat = if heating then QHeater else 0;
  C*der(TRoomC) = UA*(TOutC - TRoomC) + QHeat;
  der(EHeat) = QHeat;
end HouseClosedLoop;
~~~

~~~mermaid
flowchart LR
    S["CDL Constant: 21 C"] --> T["HeatingThermostat (CDL)"]
    T -->|heating| H["Heater: 0 or 5,000 W"]
    H --> Z["House 1R1C: UA 116.03 W/K, C 15.3 MJ/K"]
    O["Outdoor temperature"] --> Z
    Z -->|TRoom| T
~~~

The controller uses CDL blocks. The house and heater use the native Modelica heat balance from Lesson 02. The house starts at 18°C, below the band, so the heater starts on. EHeat integrates the thermal power delivered to the room. Both runs use the same house, heater, thresholds and starting temperature.

| Run | Outdoor | Length | What it checks |
|---|---:|---:|---|
| Mild day | 0°C | 48 h | Recovery, band, cycle length and duty cycle |
| Cold sizing case | Constant −20.0°C (Chicago weather file’s cold 0.4th percentile) | 96 h | The 5 kW heater sized in Lesson 02 recovers and holds the house |

For each run Python checks the time to the lower threshold, the temperature band after recovery, and the heating and coasting times between successive switches. It checks the measured duty fraction, delivered heat divided by heater power × elapsed time over complete cycles, against the fraction calculated from the two stroke times.

Over a complete cycle the room returns to its starting temperature. The first law then gives $Q_{heater}D = UA(\overline{T}_{room}-T_{out})$, where $D$ is the fraction of time the heater is on and the bar is the **time average** of room temperature. Using the 21°C setpoint gives a quick estimate. The exact calculation below accounts for how long the room spends at each temperature.

~~~
PASS mild: outdoor 0.0 C, 18 C -> 20.5 C in 3.85 h, then held between 20.50 and 21.50 C
PASS mild: 11 full cycles of 3.40 h, duty 0.487 vs analytical 0.487
PASS design: outdoor -20.0 C, 18 C -> 20.5 C in 24.73 h, then held between 20.50 and 21.50 C
PASS design: 2 full cycles of 18.74 h, duty 0.952 vs analytical 0.952
PASS design: modeled heat loss at setpoint 4,757 W, delivered heater capacity 5,000 W
PASS: Lesson 4 complete. Outputs: labs/tutorial04/build/
~~~

On the **mild run (0°C)**, continuous heating would drive the room toward 0 + 5,000 / 116.03 = 43.09°C. Lesson 02's exponential gives a recovery time from 18°C to 20.5°C of τ × ln((43.09 − 18) / (43.09 − 20.5)) = 3.84 h. The first one-minute output sample inside the band occurs at 3.85 h. Heating from 20.5°C to 21.5°C takes τ × ln(22.59 / 21.59) ≈ 1.66 h. Coasting back takes τ × ln(21.5 / 20.5) ≈ 1.74 h. Together these give a 3.40 h cycle with the heater on for 48.7% of it.

In the **cold sizing case (−20°C)**, heat loss at the 21°C setpoint is 4,757 W. Only 243 W of the 5,000 W heater remains to warm the room at that instant. With a 4,000 W heater the highest attainable steady room temperature would be −20 + 4,000 / 116.03 ≈ 14.5°C. With that smaller heater, even continuous operation would allow the room to cool from its 18°C starting temperature.

To plot the mild day:

~~~python
import pandas as pd
import matplotlib.pyplot as plt
d = pd.read_csv("labs/tutorial04/build/HouseClosedLoop_mild/HouseClosedLoop_res.csv")
plt.plot(d.time / 3600, d.TRoomC, label="Room")
plt.axhline(20.5, linestyle="--")
plt.axhline(21.5, linestyle="--")
plt.xlabel("Hours")
plt.ylabel("Temperature (C)")
plt.legend()
plt.show()
~~~

The 3.40 h cycle belongs to this one-node house under constant forcing. The model couples the full slab heat capacity directly to the thermostat temperature and delivers heat instantly. Actual cycle times depend on the equipment capacity, sensor location, control settings, and how rapidly air and surfaces exchange heat. A measured cycle time would test those assumptions.

## 10. Why this matters for BAS interoperability

The portable controller has two real inputs and one Boolean output. The platform adapter is responsible for sensor units, point mapping, execution cadence and safe actuator integration.

A future Normal Framework JavaScript or Niagara wiresheet translation must preserve subtraction direction, strict threshold inequalities, initial state and memory across execution cycles. Test the same input sequence on each platform before claiming parity. Continuous event simulation and sampled BAS execution can differ in transition timing.

For formal CDL verification, consult the applicable edition of ASHRAE Standard 231 and the supported LBNL OpenBuildingControl translation tooling. Record the library version, translator version, supported constructs and validation results. This lab does not yet automate that process.

## 11. Files and troubleshooting

| File | Purpose |
|---|---|
| install.mos | Install pinned Buildings library |
| models/HeatingThermostat.mo | Portable controller candidate |
| models/ThermostatTest.mo | Native Modelica synthetic test at the house setpoint |
| models/HouseClosedLoop.mo | Thermostat + house 1R1C + 5 kW heater |
| run_all.py | House numbers, isolated compilation and Python assertions |
| build/ | Generated scripts, compiler files, logs and results (ignored) |

| Symptom | Action |
|---|---|
| omc not found | Check OMC_EXE and PATH |
| Buildings cannot load | Review install.mos diagnostics and library version |
| Unknown CDL class | Check the installed version against the documented block names |
| Simulation fails | Read build/<model>/compiler.log |
| HouseData.mo not found or EPW missing | Check ENERGYPLUS_DIR; the runner writes build/HouseData.mo with Lesson 02's house_rc.py |
| Closed-loop band or duty check fails | Compare build/house_rc.json with Lesson 02; check the heater is larger than the design load |
| Missing CSV column | Inspect CSV headers and compiler output |
| Checkpoint fails | Check sign convention, initialization, equality semantics and event records |

~~~powershell
git status --short
~~~

The lesson-local .gitignore excludes build/. Do not commit compiler-generated artifacts.

## 12. Exercises and completion criteria

- [ ] Install the pinned library and verify the loaded version.
- [ ] Explain the distinction between CDL controller and native Modelica test harness.
- [ ] Run all nine checkpoint assertions and the transition-time check successfully.
- [ ] Inspect the transition rows at 60, 180, 360 and 480 seconds.
- [ ] Plot temperature and heating command.
- [ ] Run the closed loop and reproduce the 3.84 h recovery and 48.7% duty cycle by hand.
- [ ] Set the heater to 4,000 W in a scratch copy of HouseClosedLoop.mo and predict what the cold sizing case (constant −20.0°C outdoors) does before running it.
- [ ] Predict the result if hysteresis is widened to ±1 K; adjust the test vectors and expectations before running.
- [ ] Explain why the same temperature can yield different outputs.
- [ ] Identify what extra safeguards would be needed for real equipment.

## Engineering deep dive — from a BAS sequence to executable CDL

### Why a thermostat needs memory

A simple comparison heating = (T_room < T_set) can chatter as noise moves the temperature across the setpoint. Hysteresis creates two thresholds and remembers the last output. It is a two-state controller, not a PI loop or a thermal model.

For e = T_set - T_room, positive error means the room is too cold. The subtraction direction matters: reversing the inputs reverses the control action. With 21°C setpoint, the room must be strictly colder than 20.5°C to turn on and strictly warmer than 21.5°C to turn off. At equality the previous state is retained. The total band is 1 K, not 0.5 K.

| Previous heating | e below -0.5 | e between -0.5 and +0.5 inclusive | e above +0.5 |
|---|---|---|---|
| OFF | OFF | OFF | ON |
| ON | OFF | ON | ON |

The initial previous state is false, but a sufficiently cold initial input can still cause heating to be true at initialization. Our test starts at zero error, so the expected initial output is false.

### Read the Modelica controller like a wiresheet

RealInput and BooleanOutput are typed interfaces. Reals.Subtract is a reusable arithmetic block. Reals.Hysteresis is a reusable stateful block. connect links the ports. The library supplies the block behavior; our composite describes how they are assembled. Unlike a native physics equation, this composition is intended to be portable across control platforms.

For intuition only, equivalent sampled logic in Python would be:

~~~python
def thermostat(setpoint, room, previous):
    error = setpoint - room
    if error > 0.5:
        return True
    if error < -0.5:
        return False
    return previous
~~~

This is explanatory pseudocode, not the actual CDL source or a tested translator. A BAS adapter must preserve previous state between scans. A continuous-time Modelica event and a discrete BAS scan can detect a threshold at different times.

### What the test harness and Python verifier do

The native Modelica harness is a signal generator, not a building. It supplies nine fixed temperature plateaus to the controller. There is no feedback from heating to room temperature yet. The Python runner compiles and simulates the harness, then checks the CSV against an independently written expected Boolean vector.

At t=90 s, room=20°C, error=1 K, so heating must be true. At t=150 s, room=21°C, error=0, so heating stays true. At t=270 s, room is again 21°C, but heating is false because it previously turned off. This demonstrates why memory is essential.

The runner also scans successive CSV rows for every change of heating state and checks that there are exactly four changes, within 0.001 s of 60, 180, 360 and 480 seconds. Midpoint assertions tolerate event-row duplication; transition checks intentionally retain the event rows. Do not deduplicate these rows before checking transitions.

~~~mermaid
flowchart LR
    A["Synthetic temperatures"] --> B["CDL controller"]
    B --> C["OpenModelica CSV"]
    C --> D["Python: nine checkpoints"]
    C --> E["Python: four transitions"]
~~~

The documented Windows run passed both checks. This verifies the selected test cases, not all possible inputs or formal Standard 231 conformance. A future translation to Normal Framework JavaScript or Niagara wiresheets should run the same test vectors and compare state, equality and initialization semantics.

### What closing the loop adds

In the appendix the Boolean output selects zero or the known 5 kW heating power, and the one-state house produces the next temperature. Controller action then affects the future sensor value. Lesson 03 fit only tau = C/UA while holding C fixed. The appendix uses the C and UA derived from the envelope in Lesson 02. Because that heater power is known, a run like the appendix is the kind of excitation that can separate C and UA in the one-state model. The EnergyPlus co-simulation in section 9 is a different plant: ideal loads, surface capacitance, gains and a cooling setpoint. Production sequences still require equipment interlocks, minimum run times, limits and fail-safe behavior.

## Next lesson

[Lesson 05](../tutorial05/README.md) draws this house. The saved year is an annual replay of the Lesson 01 ideal-loads run. The same viewer can listen to section 9: `run_cosim.py --udp 127.0.0.1:8765` sends delivered sensible watts and the CDL command as separate fields. Space still plays the stored year.

Further reading: [LBNL OpenBuildingControl](https://obc.lbl.gov/), [Modelica Buildings Library](https://simulationresearch.lbl.gov/modelica/), [ASHRAE standards](https://www.ashrae.org/technical-resources/standards-and-guidelines).
