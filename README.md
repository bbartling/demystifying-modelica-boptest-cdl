# Demystifying Modelica, BOPTEST, and CDL for HVAC Controls

Video series on YouTube: [Talk Shop With Ben](https://www.youtube.com/@TalkShopWithBen).

**Read the whole course as a paper:** [paper/demystifying-modelica-boptest-cdl.pdf](paper/demystifying-modelica-boptest-cdl.pdf) (Lessons 0-12, with a BOPTEST 0.9.0 catalog and a VAV reheat bench design, plus short notes on the shared Lessons 9/10 viewer and the Lesson 14 design; rebuild with `python scripts/build_paper.py`). The limits of BOPTEST and Alfalfa (Lesson 13) and the EnergyPlus `set_actuator` / `get_actuator` points tables are included.

**The goal is a building digital twin:** a physics simulation dialed in to a real building's fuel use, meters and BAS sensors. The course builds the parts and tests each one. EnergyPlus models the house and you write the thermostat.

1. [Read the thermostat](labs/tutorial02/README.md). ASHRAE Control Description Language (CDL) describes how control blocks connect. OpenModelica packages the sequence as a [Functional Mock-up Unit (FMU)](labs/tutorial02/FMU.md).
2. [Run it against the house](labs/tutorial03/README.md). Python passes EnergyPlus sensor readings to the FMU and applies its calls to a simulated air supply. Check what EnergyPlus delivered.
3. [Trace the same wires](labs/tutorial04/README.md) into a graph, a JavaScript template and a Niagara example. These are offline checks. [Unity](labs/tutorial05/README.md) can display simulated telemetry.

For a controls-first introduction, run `python run_all.py --only 2 3` after setup. Without Lesson 0 results the house uses 21°C heating and 24°C cooling.

## Lessons

| Lesson | Topic |
| --- | --- |
| [0](labs/tutorial00/README.md) | Fit synthetic bills using Guideline 14 metrics |
| [1](labs/tutorial01/README.md) | OpenStudio house |
| [2](labs/tutorial02/README.md) | **CDL basics and FMU** |
| [3](labs/tutorial03/README.md) | CDL FMU drives EnergyPlus |
| [4](labs/tutorial04/README.md) | CDL → pybog / NF hook |
| [5](labs/tutorial05/README.md) | Optional Unity viewer |
| [6](labs/tutorial06/README.md) | Generated code walkthrough |
| [7](labs/tutorial07/README.md) | Test independent thermostat memory in two FMU instances |
| [8](labs/tutorial08/README.md) | **CDL functional performance testing:** EnergyPlus `set_actuator`/`get_actuator` heat-pump blast + live Normal Framework hook |
| [9](labs/tutorial09/README.md) | BOPTEST Docker (`bestest_hydronic_heat_pump`) + Flask + default [R3F digital twin](labs/twin_viewer/README.md) (Unity legacy at `/unity/` with [`twin_ui.js`](labs/tutorial09/twin_ui.js)), Lesson 2 CDL thermostat as supervisor |
| [10](labs/tutorial10/README.md) | Normal Framework serves the R3F twin (`static/index.html`) and legacy Unity at `static/unity/`, BOPTEST through an NF hook, `boptest-sdk` audit, FPT checks, split-host bench; optional live bench sensor vs BOPTEST twin delta |
| [11](labs/tutorial11/README.md) | EnergyPlus BAS points list for six stock HVAC systems, six per-system readable/writable matrices verified on EnergyPlus 26.1.0 (155 readable, 78 writable rows), and a [VAV reheat box](labs/tutorial11/VAV_REHEAT.md) driven from its boundaries in EnergyPlus and BOPTEST |
| [12](labs/tutorial12/README.md) | **Offline field-comparison pilot:** replay a synthetic, anonymized heating log against the CDL sequence and a BOPTEST twin |
| [13](labs/tutorial13/README.md) | Upstream Alfalfa: what it does well and its hard limitations (reading lesson) |
| [14](labs/tutorial14/README.md) | **EnergyPlus digital twin:** Chicago TMY3, Lesson 0 house in Docker (`docker compose up`, port 5010); CDL thermostat on an edge Normal Framework hook; React 3D viewer over HTTP; optional Python or FMU controller clients; Postgres design for later |

## What has been tested, and on what

| Evidence | Lessons | Not shown |
| --- | --- | --- |
| EnergyPlus runs with a compiled CDL FMU | 3, 8 | A real house. The bills in Lesson 0 are synthetic |
| EnergyPlus design-day probes | 11 | How equipment on a site will respond |
| Real BOPTEST 0.9.0 in Docker | 9, the VAV box in 11, and the plant behind 10 | A real building |
| Live Normal Framework on a 1 GB Raspberry Pi, with Docker BOPTEST as the plant | 10: the functional test passed [10 of 10 checks](labs/tutorial10/evidence/fpt_live_nf_2026-12-23.json) on 2026-12-23, and the Unity viewer showed live samples in a browser. RAM is tight: 105 MB available at the lowest | Field equipment, long runs or several viewers at once |
| Test doubles for BOPTEST and Normal Framework (what CI runs) | 9, 10 | Plant behavior |
| Offline replay of saved files | 12 | A field result. The log is synthetic and uses the same plant model as the twin |

No lesson has commanded equipment in a building.

## Walkthrough anchors (GitHub browser)

| Artifact | Path |
| --- | --- |
| CDL thermostat source | [`labs/tutorial02/models/HeatingThermostat.mo`](labs/tutorial02/models/HeatingThermostat.mo) |
| Normal Framework hook (tracked; `house.json` 21/24 °C defaults) | [`labs/tutorial04/normal_hook.js`](labs/tutorial04/normal_hook.js) |
| Lesson 8 CDL schedule | [`labs/tutorial08/models/BlastTest.mo`](labs/tutorial08/models/BlastTest.mo) |
| Lesson 8 runner, NF hook & app package | [`labs/tutorial08/blast.py`](labs/tutorial08/blast.py), [`labs/tutorial08/normal_hook.js`](labs/tutorial08/normal_hook.js), [`labs/tutorial08/nf_app/app.json`](labs/tutorial08/nf_app/app.json) |
| Lesson 14 twin server & shared CDL core | [`labs/tutorial14/twin_server/`](labs/tutorial14/twin_server), [`labs/tutorial14/controller/thermostat_core.js`](labs/tutorial14/controller/thermostat_core.js), [`labs/tutorial10/nf_app/hooks/eplus_twin.js`](labs/tutorial10/nf_app/hooks/eplus_twin.js) |

![Lesson 8 blast test — zone temperature follows heat-pump actuator overrides, then native thermostat](labs/tutorial08/images/blast.png)

*Lesson 8 (EnergyPlus 25.2 via OpenStudio, `Little House PTHP`): hours 1–2 forced heating (~30–34 °C supply at ~0.329 kg/s), hours 3–4 forced cooling fan/mode check, hour 5+ control relinquished to the native 21 °C / 24 °C thermostat. [Full walkthrough](labs/tutorial08/README.md).*

![Lesson 5 Unity viewer](labs/tutorial05/images/unity_dashboard.png)

## Prerequisites

| Tool | Needed for |
| --- | --- |
| Windows, PowerShell, or Linux/macOS shell, Git | All |
| Python 3.10+ (`.venv`, `requirements.txt`; course tests pass on 3.12 and **3.14.11**) | All |
| EnergyPlus 26.1 (`ENERGYPLUS_DIR`, Chicago EPW in install `WeatherData`) | 0, 1, 3, 5, 11 |
| OpenStudio SDK 3.11 (`OPENSTUDIO_DIR`; it brings its own EnergyPlus 25.2, which runs the OpenStudio models) | 1, 3, 5, 8 |
| OpenModelica + Buildings 13.0.1 | 2 (CDL / FMU), 8 |
| FMPy | 2, 3, 7, 8; optional FMU comparison in 4 |
| Node.js | 4, 8; hook and viewer tests for 10 and 12 |
| Docker (Lesson 14 twin: linux/amd64, ~175 MB EnergyPlus on first build; BOPTEST 0.9.0: ~10 GB free, x86 only) | 14; 9, 10, VAV box in 11 optional |
| A Normal Framework server | 10; optional live step in 8 |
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

## Windows bootstrap

~~~powershell
powershell -ExecutionPolicy Bypass -File .\scripts\bootstrap.ps1
~~~

Installs anything missing (EnergyPlus 26.1, OpenStudio 3.11, OpenModelica, Buildings 13.0.1, modelica-json, and a Python 3.12 `.venv` with pybog from PyPI), then smoke-tests every lesson and prints PASS, FAIL or SKIP per lesson. The exit code is nonzero if a lesson fails. OpenModelica may show a Windows admin prompt.

| Flag | Effect |
| --- | --- |
| `-SkipInstall` / `-TestOnly` | Skip installs; check tools and run the smoke tests |
| `-WithWorkbench` | Optional Niagara Workbench check; off by default and skipped if Workbench is absent |
| `-WithUnity` | Optional Unity editor build for Lesson 5; off by default. Otherwise Lesson 5 uses the prebuilt WebGL viewer |

Lesson 4 targets Normal Framework JavaScript hooks by default.

## Course runner

~~~powershell
.\.venv\Scripts\python.exe run_all.py --smoke    # Lessons 0-5
.\.venv\Scripts\python.exe run_all.py --list
.\.venv\Scripts\python.exe run_all.py
~~~

~~~bash
./.venv/bin/python run_all.py --smoke
./.venv/bin/python run_all.py --verify
~~~

`--smoke` runs Lessons 0–5. For Lessons 9–11, first start BOPTEST as shown in [Lesson 9](labs/tutorial09/README.md). [Lesson 8](labs/tutorial08/README.md) is optional (EnergyPlus + FMU + Node + Normal Framework hook); the root runner executes it when tools are present and skips cleanly when they are not. [Lesson 9](labs/tutorial09/README.md) runs BOPTEST when the Docker service is reachable and otherwise reports **SKIP**; [Lesson 10](labs/tutorial10/README.md) packages the Normal Framework app and runs its FPT when `NF_URL` is set (otherwise **SKIP**). [Lesson 12](labs/tutorial12/README.md) needs no service and always runs. [Lesson 13](labs/tutorial13/README.md) is a reading lesson, and the server of [Lesson 14](labs/tutorial14/README.md) starts with `docker compose`; the root runner has neither. Lesson 5 Unity/WebGL extras are listed by `--list` but not started by the root runner.

Unit tests (no EnergyPlus):

~~~powershell
.\.venv\Scripts\python.exe run_all.py --verify
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
~~~

## License

[MIT](LICENSE)