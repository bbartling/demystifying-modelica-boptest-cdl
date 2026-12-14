# Demystifying Modelica, BOPTEST, and CDL for HVAC Controls

Video series on YouTube: [Talk Shop With Ben](https://www.youtube.com/@TalkShopWithBen).

**EnergyPlus models the building. You write the thermostat.** Start with a simple box from [house.json](labs/house.json), add an attic, window and door, then watch the air temperature respond to calls from a Modelica controller.

**[What is an FMU, and how does it control an EnergyPlus house?](labs/tutorial02/FMU.md)** A Functional Mock-up Unit packages the thermostat so another program can run it. Build one, change its setpoints, and try two rooms with independent memory. Then [compare its decisions with the JavaScript hook](labs/tutorial04/README.md#compare-the-two-paths).

## Lessons and what a pass means

| Lesson | What runs |
| --- | --- |
| [0 · Model and setpoints](labs/tutorial00/README.md) | Match synthetic monthly bills, then search constant setpoints using real EnergyPlus runs. |
| [1 · OpenStudio](labs/tutorial01/README.md) | Compare annual electricity and gas for two versions of the box. Build a more detailed house. |
| [2 · Thermostat](labs/tutorial02/README.md) | [Build and test the FMU](labs/tutorial02/FMU.md#2a-build), then drive EnergyPlus IdealLoads and verify the response. |
| [3 · Graph](labs/tutorial03/README.md) | Check a hand-written JSON example against the Modelica source and produce graph JSONL. |
| [4 · Integration examples](labs/tutorial04/README.md) | Inspect a Niagara starter archive and run a JavaScript template in Node. Workbench and Normal Framework remain unverified. |
| [5 · Viewer](labs/tutorial05/README.md) | Check annual data and a local live stream. Unity and WebGL builds are optional. |
| [6 · BOPTEST](labs/tutorial06/README.md) and [7 · Alfalfa](labs/tutorial07/README.md) | Optional client stubs with placeholder points and a Python example controller. |

[ASHRAE Standard 231](https://data.ashrae.org/standard231/) describes control logic. The thermostat needs two setpoints and one temperature. EnergyPlus handles the heat balances. The course does not implement full Guideline 36 or establish field savings.

**For a larger building**, start with one air handler and a few VAV boxes. Model the equipment in EnergyPlus, check the actual [available actuators](https://bigladdersoftware.com/epx/docs/25-2/ems-application-guide/ems-application-guide.html), and assign one controller per command. Verify airflow, loads, timing and overrides before adding more zones and plant equipment. The house has no VAV, fan, boiler or chiller dynamics to validate those loops.

![Lesson 5 Unity viewer](labs/tutorial05/images/unity_dashboard.png)

## Prerequisites (Windows lab PC)

| Tool | Needed for |
| --- | --- |
| Windows, PowerShell, Git | All |
| Python 3.10+ (`.venv` from `requirements.txt`) | All |
| EnergyPlus 26.1 (`ENERGYPLUS_DIR`) | 0 and 1 for the box, 0/1/2/5 for Chicago weather |
| OpenStudio SDK 3.11 (`OPENSTUDIO_DIR`) | 1, 2, 5 including bundled EnergyPlus 25.2 for OpenStudio models |
| OpenModelica 1.26 + Buildings 13.0.1 | 2 (CDL / FMU) |
| FMPy (`pip install FMPy`) | 2 cosim |
| Node.js (`node` on PATH) | 4 (JS smoke); optional modelica-json via `MODELICA_JSON_CMD` for 3 |
| Unity 6 | 5 optional viewer build |
| BOPTEST / Alfalfa server | 6 / 7 optional stub requests only |

## Quick start (PowerShell)

~~~powershell
git clone https://github.com/bbartling/demystifying-modelica-boptest-cdl.git
cd demystifying-modelica-boptest-cdl
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt FMPy

$env:ENERGYPLUS_DIR = "C:\EnergyPlusV26-1-0"
$env:OPENSTUDIO_DIR = "C:\openstudio-3.11.0"
$env:OPENMODELICAHOME = "C:\Program Files\OpenModelica1.26.3-64bit"
$env:Path = "$env:OPENMODELICAHOME\bin;$env:Path"

omc .\labs\tutorial02\install.mos   # once: Buildings Library for Lesson 2

# Smoke: Lessons 0-5 (no BOPTEST/Alfalfa server required)
.\.venv\Scripts\python.exe run_all.py --smoke

~~~

## Course runner

`run_all.py` discovers `labs/tutorialNN/run_all.py` in order.

~~~powershell
.\.venv\Scripts\python.exe run_all.py --smoke          # Lessons 0-5 (no servers)
.\.venv\Scripts\python.exe run_all.py                  # all lessons (6-7 skip without URLs)
.\.venv\Scripts\python.exe run_all.py --skip 5         # skip the viewer
.\.venv\Scripts\python.exe run_all.py --only 0 1
.\.venv\Scripts\python.exe run_all.py --list
.\.venv\Scripts\python.exe run_all.py --dry-run
~~~

Lessons 6 and 7 report `SKIP` when their server URL env vars are unset. A successful request loop is marked `STUB`. A request failure fails the run. Lesson 5's Unity/WebGL extras are listed by `--list` and are not started unless you pass flags to that lesson.

Fast checks (no EnergyPlus):

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
~~~

## License

[MIT](LICENSE)
