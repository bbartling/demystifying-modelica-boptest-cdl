# Demystifying Modelica, BOPTEST, and CDL for HVAC Controls

Video series on YouTube: [Talk Shop With Ben](https://www.youtube.com/@TalkShopWithBen).

Hands-on course for HVAC controls techs: **EnergyPlus** does the heat balance, you dial in common model parameters, write **ASHRAE CDL / Guideline 36-style** sequences (sensor/setpoint in, commands out — no heat-balance inputs), turn CDL into **JSON / graph JSONL**, deploy to Niagara and Normal Framework, view the house in Unity, then drive the **same controller** against **BOPTEST** and **Alfalfa**. One house: [labs/house.json](labs/house.json).

## Lesson outline

| Lesson | Folder | What you do |
| --- | --- | --- |
| **0** | [labs/tutorial00](labs/tutorial00/README.md) | EnergyPlus heat balance. Step 1: grid + SciPy tune ACH/lights to Guideline 14. Step 2: on that model, tune G36-style zone setpoints (energy + comfort). |
| **1** | [labs/tutorial01](labs/tutorial01/README.md) | OpenStudio house + high-level heat-balance idea (EnergyPlus solves it every timestep). |
| **2** | [labs/tutorial02](labs/tutorial02/README.md) | External CDL thermostat: EnergyPlus is the building; CDL decides heat/cool; Python flips IdealLoads availability each timestep (same loop as a BAS / digital twin). |
| **3** | [labs/tutorial03](labs/tutorial03/README.md) | CDL → JSON → graph JSONL (nodes/edges for pybog / Normal Framework). Fixture if modelica-json missing. |
| **4** | [labs/tutorial04](labs/tutorial04/README.md) | Deploy from that graph JSONL: Niagara starter `.bog` + Normal Framework JS hook. |
| **5** | [labs/tutorial05](labs/tutorial05/README.md) | Unity / WebGL viewer (`UnityViewer/` folder name kept; lesson number only). |
| **6** | [labs/tutorial06](labs/tutorial06/README.md) | BOPTEST REST stub (same controller). Skips if `BOPTEST_URL` unset. |
| **7** | [labs/tutorial07](labs/tutorial07/README.md) | Alfalfa REST stub (same controller). Skips if `ALFALFA_URL` unset. Comparison table + digital-twin note. |

EnergyPlus owns zone heat balance every timestep. Modelica appears as **CDL** control blocks—not room models, tau, or ODEs.

![Lesson 5 Unity viewer](labs/tutorial05/images/unity_dashboard.png)

## Prerequisites (Windows lab PC)

| Tool | Needed for |
| --- | --- |
| Windows, PowerShell, Git | All |
| Python 3.10+ (`.venv` from `requirements.txt`) | All |
| EnergyPlus 26.1 (`ENERGYPLUS_DIR`) | 0, 1, 2, 5 |
| OpenStudio SDK 3.11 (`OPENSTUDIO_DIR`) | 1, 2, 5 |
| OpenModelica 1.26 + Buildings 13.0.1 | 2 (CDL / FMU) |
| FMPy (`pip install FMPy`) | 2 cosim |
| Node.js (`node` on PATH) | 4 (JS smoke); optional modelica-json via `MODELICA_JSON_CMD` for 3 |
| Unity 6 | 5 optional viewer build |
| BOPTEST / Alfalfa server | 6 / 7 live runs only |

## Quick start (PowerShell)

~~~powershell
git clone https://github.com/bbartling/demystifying-modelica-boptest-cdl.git
cd demystifying-modelica-boptest-cdl
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

$env:ENERGYPLUS_DIR = "C:\EnergyPlusV26-1-0"
$env:OPENSTUDIO_DIR = "C:\openstudio-3.11.0"
$env:OPENMODELICAHOME = "C:\Program Files\OpenModelica1.26.3-64bit"
$env:Path = "$env:OPENMODELICAHOME\bin;$env:Path"

omc .\labs\tutorial02\install.mos   # once: Buildings Library for Lesson 2

# Smoke: Lessons 0-5 (no BOPTEST/Alfalfa server required)
.\.venv\Scripts\python.exe run_all.py --smoke

# Or one lesson at a time
.\.venv\Scripts\python.exe labs\tutorial00\run_all.py
.\.venv\Scripts\python.exe labs\tutorial01\run_all.py
.\.venv\Scripts\python.exe labs\tutorial02\run_all.py
.\.venv\Scripts\python.exe labs\tutorial03\run_all.py
.\.venv\Scripts\python.exe labs\tutorial04\run_all.py
.\.venv\Scripts\python.exe labs\tutorial05\run_all.py
.\.venv\Scripts\python.exe labs\tutorial06\run_all.py   # SKIP without BOPTEST_URL
.\.venv\Scripts\python.exe labs\tutorial07\run_all.py   # SKIP without ALFALFA_URL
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

Lessons 6 and 7 exit 0 with `SKIP` when their server URL env vars are unset. Lesson 5's Unity/WebGL extras are listed by `--list` and are not started unless you pass flags to that lesson.

Fast checks (no EnergyPlus):

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
~~~

## License

[MIT](LICENSE)
