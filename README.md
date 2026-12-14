# Demystifying Modelica, BOPTEST, and CDL for HVAC Controls

Video series on YouTube: [Talk Shop With Ben](https://www.youtube.com/@TalkShopWithBen).

**EnergyPlus models the building. CDL models the control.** You read and write ASHRAE CDL blocks, export them as FMUs, co-simulate with EnergyPlus, and translate the same logic to Niagara and Normal Framework. No Modelica room heat-balance or ODE lessons.

## Where ME, OT, and software meet

**If the thermostat calls for heat, how do you know the room received it?**

* **Mechanical engineering** — EnergyPlus heat balances (high level only).
* **OT / IoT** — CDL Booleans, point mapping, deployment targets.
* **Software** — Graph JSONL, pybog, hooks, CSV evidence (`cosim.csv`).

**[FMU primer](labs/tutorial02/FMU.md)** — package CDL for bench test (Lesson 2) and co-simulation (Lesson 3).

## Lessons

| Lesson | Topic |
| --- | --- |
| [0](labs/tutorial00/README.md) | Guideline 14 calibration (grid vs SciPy) |
| [1](labs/tutorial01/README.md) | OpenStudio house |
| [2](labs/tutorial02/README.md) | **CDL basics and FMU** |
| [3](labs/tutorial03/README.md) | CDL FMU drives EnergyPlus |
| [4](labs/tutorial04/README.md) | CDL → pybog / NF hook |
| [5](labs/tutorial05/README.md) | Optional Unity viewer |
| [6](labs/tutorial06/README.md) | Generated code walkthrough |
| [7](labs/tutorial07/README.md) | Scale-out |
| [8](labs/tutorial08/README.md) | BOPTEST placeholder (SKIP) |
| [9](labs/tutorial09/README.md) | Custom CDL / functional testing placeholder (SKIP) |

![Lesson 5 Unity viewer](labs/tutorial05/images/unity_dashboard.png)

## Prerequisites

| Tool | Needed for |
| --- | --- |
| Windows, PowerShell, or Linux/macOS shell, Git | All |
| Python 3.10+ (`.venv`, `requirements.txt`) | All |
| EnergyPlus 26.1 (`ENERGYPLUS_DIR`, Chicago EPW in install `WeatherData`) | 0, 1, 3, 5 |
| OpenStudio SDK 3.11 (`OPENSTUDIO_DIR`) | 1, 5 |
| OpenModelica + Buildings 13.0.1 | 2 (CDL / FMU) |
| FMPy | 2–4 optional compare |
| Node.js | 4 |
| modelica-json + pybog (optional) | 4 primary `.bog` path — see Lesson 4 |
| Unity 6 | 5 optional |

## Quick start (Windows)

~~~powershell
git clone https://github.com/bbartling/demystifying-modelica-boptest-cdl.git
cd demystifying-modelica-boptest-cdl
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt FMPy

$env:ENERGYPLUS_DIR = "C:\EnergyPlusV26-1-0"
$env:OPENSTUDIO_DIR = "C:\openstudio-3.11.0"
omc .\labs\tutorial02\install.mos

.\.venv\Scripts\python.exe run_all.py --smoke
~~~

## Quick start (Linux / macOS)

~~~bash
git clone https://github.com/bbartling/demystifying-modelica-boptest-cdl.git
cd demystifying-modelica-boptest-cdl
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt FMPy

export ENERGYPLUS_DIR=/path/to/EnergyPlus-26-1
export OPENSTUDIO_DIR=/path/to/openstudio-3.11.0
omc labs/tutorial02/install.mos

./.venv/bin/python run_all.py --smoke
~~~

## Course runner

~~~powershell
.\.venv\Scripts\python.exe run_all.py --smoke    # Lessons 0-5
.\.venv\Scripts\python.exe run_all.py --list
.\.venv\Scripts\python.exe run_all.py
~~~

~~~bash
./.venv/bin/python run_all.py --smoke
~~~

Lessons 8–9 are documentation placeholders and report **SKIP**. Lesson 5 Unity/WebGL extras are listed by `--list` but not started by the root runner.

Unit tests (no EnergyPlus):

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
~~~

## License

[MIT](LICENSE)