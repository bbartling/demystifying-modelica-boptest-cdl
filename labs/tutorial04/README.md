# Lesson 04 — Introduction to ASHRAE CDL: heating thermostat

[Course home](../../README.md) | [Previous: Lesson 03](../tutorial03/README.md)

## Learning objectives

Build a portable HVAC control sequence using elementary blocks from the LBNL Modelica Buildings Library. Learn typed connectors, signal flow, hysteresis, Boolean memory, initialization, simulation events and independent functional verification.

Unlike Lessons 2 and 3, this lesson focuses on the controller rather than building physics. No EnergyPlus installation is required. The lab was run on Windows with OpenModelica 1.26.3, Buildings Library 13.0.1 and Python 3.14: all nine checkpoints and all four transition times passed, and the whole runner took 10 to 20 seconds.

## Directory checklist — before and after running

Immediately after cloning:

~~~text
tutorial04/
  .gitignore
  README.md
  install.mos
  run_all.py
  models/
    HeatingThermostat.mo
    ThermostatTest.mo
~~~

After running the simulation:

~~~text
tutorial04/
  build/
    simulate.mos
    compiler.log
    ThermostatTest_res.csv
    ... additional compiler-generated files
~~~

The Buildings Library is installed in OpenModelica's library location, not copied into this lesson. The plotting examples display figures interactively; they do not automatically save PNG files. build/ is ignored.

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

Adjust the installation path if necessary. The runner prefers OMC_EXE over PATH. The Lesson 4 runner itself uses only the Python standard library, so any Python 3 interpreter can run it.

## 3. Install the Buildings Library

~~~powershell
omc .\labs\tutorial04\install.mos
~~~

The script updates the OpenModelica package index and requests Buildings 13.0.1 using exactMatch. Review the returned Boolean values and diagnostic strings; installation requires network access. OpenModelica's library manager installs packages and dependencies in its library location, not in the lesson source tree.

If the requested version cannot be installed, inspect the package manager diagnostics rather than silently switching library versions. OMEdit's library manager is another option. The simulation log prints the loaded Buildings version; confirm that it matches 13.0.1.

Reference: [Buildings 13.0.1 CDL real blocks](https://simulationresearch.lbl.gov/modelica/releases/v13.0.1/help/Buildings_Controls_OBC_CDL_Reals.html).

## 4. Define the sequence before writing code

The controller receives a room temperature and heating setpoint, both expressed in degrees Celsius in this lab. Their difference is numerically the same in kelvins.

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
  Buildings.Controls.OBC.CDL.Interfaces.RealInput TSet;
  Buildings.Controls.OBC.CDL.Interfaces.RealInput TRoom;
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

The setpoint stays at 21°C. Each input lasts 60 seconds, and we test the output at the midpoint of each interval to avoid ambiguity from pre-event and post-event CSV rows.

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

The runner (run_all.py) creates build/simulate.mos, loads Buildings and the two local models, checks the test model and requests a 540-second CSV simulation with one-second output intervals. It runs OMC with build as its working directory and captures compiler.log. It removes stale result CSVs before running.

Python checks simulation success, the final timestamp, nine independently specified Boolean checkpoints (one per plateau) and the exact transition times. Expected final messages:

~~~
PASS: all nine thermostat checkpoints
PASS: transitions at 60, 180, 360, 480 s
~~~

The runner also stops with a clear message if Buildings 13.0.1 did not load. As a sanity check that the test can fail, changing uHigh from 0.5 to 0.4 in a scratch copy makes a checkpoint assertion fail. This is a functional test of a simulated sequence with synthetic inputs, not a formal verification.

~~~powershell
Get-Content .\labs\tutorial04\build\compiler.log -Tail 40
Import-Csv .\labs\tutorial04\build\ThermostatTest_res.csv |
    Select-Object -First 10 time,TSet,TRoom,heating
~~~

To inspect transition records:

~~~powershell
Import-Csv .\labs\tutorial04\build\ThermostatTest_res.csv |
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
import pandas as pd
import matplotlib.pyplot as plt
d = pd.read_csv("labs/tutorial04/build/ThermostatTest_res.csv")
plt.step(d.time, d.TRoom, where="post", label="Room")
plt.plot(d.time, d.TSet, label="Setpoint")
plt.axhline(20.5, linestyle="--")
plt.axhline(21.5, linestyle="--")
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

## 9. Why this matters for BAS interoperability

The portable controller has two real inputs and one Boolean output. The platform adapter is responsible for sensor units, point mapping, execution cadence and safe actuator integration.

A future Normal Framework JavaScript or Niagara wiresheet translation must preserve subtraction direction, strict threshold inequalities, initial state and memory across execution cycles. Test the same input sequence on each platform before claiming parity. Continuous event simulation and sampled BAS execution can differ in transition timing.

For formal CDL verification, consult the applicable edition of ASHRAE Standard 231 and the supported LBNL OpenBuildingControl translation tooling. Record the library version, translator version, supported constructs and validation results. This lab does not yet automate that process.

## 10. Files and troubleshooting

| File | Purpose |
|---|---|
| install.mos | Install pinned Buildings library |
| models/HeatingThermostat.mo | Portable controller candidate |
| models/ThermostatTest.mo | Native Modelica synthetic test |
| run_all.py | Isolated compilation and Python assertions |
| build/ | Generated scripts, compiler files, logs and results (ignored) |

| Symptom | Action |
|---|---|
| omc not found | Check OMC_EXE and PATH |
| Buildings cannot load | Review install.mos diagnostics and library version |
| Unknown CDL class | Check the installed version against the documented block names |
| Simulation fails | Read build/compiler.log |
| Missing CSV column | Inspect CSV headers and compiler output |
| Checkpoint fails | Check sign convention, initialization, equality semantics and event records |

~~~powershell
git status --short
~~~

The lesson-local .gitignore excludes build/. Do not commit compiler-generated artifacts.

## 11. Exercises and completion criteria

- [ ] Install the pinned library and verify the loaded version.
- [ ] Explain the distinction between CDL controller and native Modelica test harness.
- [ ] Run all nine checkpoint assertions and the transition-time check successfully.
- [ ] Inspect the transition rows at 60, 180, 360 and 480 seconds.
- [ ] Plot temperature and heating command.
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

### What changes in Lesson 5?

A closed-loop simulation feeds heating back into a room energy balance. The Boolean output can select zero or a known heating power, and the room model produces the next temperature. Unlike Lesson 4's synthetic test, controller action then affects the future sensor value. C and UA must be separately assumed or identified before predicting a known heating power response. Production sequences also require equipment interlocks, limits and fail-safe behavior.

## Next lesson

Lesson 05 will connect this controller to the reduced-order room model, introduce a heating actuator and simulate closed-loop behavior. Lesson 03 identified only tau = C/UA, so a heating response requires separately assumed or identified C and UA. We will make that assumption explicit rather than claiming both were calibrated.

Further reading: [LBNL OpenBuildingControl](https://obc.lbl.gov/), [Modelica Buildings Library](https://simulationresearch.lbl.gov/modelica/), [ASHRAE standards](https://www.ashrae.org/technical-resources/standards-and-guidelines).
