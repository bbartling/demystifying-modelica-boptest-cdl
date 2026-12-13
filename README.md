# Demystifying Modelica, BOPTEST, and CDL for HVAC Controls

Video series on YouTube: [Talk Shop With Ben](https://www.youtube.com/@TalkShopWithBen).

Hands-on course for HVAC controls techs: **EnergyPlus** does the heat balance, you dial in common model parameters, write **ASHRAE CDL / Guideline 36-style** sequences, deploy them, and (optionally) drive **BOPTEST** or **Alfalfa** as black-box REST plants. One house through the whole course: [labs/house.json](labs/house.json).

## Lesson outline

| Lesson | Folder | What you do |
| --- | --- | --- |
| **0** | [labs/tutorial00](labs/tutorial00/README.md) | EnergyPlus does the heat balance. Grid search + SciPy `minimize` (Nelder-Mead) tune infiltration and lighting against Guideline 14 / G36-style setpoints and loads. |
| **1** | [labs/tutorial01](labs/tutorial01/README.md) | Build the house with the OpenStudio SDK (attic, window, door). |
| **2** | [labs/tutorial02](labs/tutorial02/README.md) | CDL control blocks + small G36-style heating sequence. Scripted test, export JSON/Python, FMU on the EnergyPlus house. **No Modelica physics.** |
| **3** | [labs/tutorial03](labs/tutorial03/README.md) | Deploy that sequence: Niagara starter `.bog` + Normal Framework JS hook. Check the `.bog` by hand in Workbench. |
| **4** | [labs/tutorial04](labs/tutorial04/README.md) | Unity / WebGL viewer over EnergyPlus (same viewer as the old Lesson 5). |
| **5** | [labs/tutorial05](labs/tutorial05/README.md) | BOPTEST black-box REST stub (same controller). Skips if `BOPTEST_URL` unset. |
| **6** | [labs/tutorial06](labs/tutorial06/README.md) | Alfalfa EnergyPlus REST stub (same controller). Skips if `ALFALFA_URL` unset. Compare with Lesson 5. |

EnergyPlus owns zone heat balance every timestep. Modelica appears only as **CDL** (ASHRAE 231P) control blocks—not room models, tau, or ODEs.

![Lesson 4 Unity viewer](labs/tutorial04/images/unity_dashboard.png)

## Prerequisites (Windows lab PC)

| Tool | Needed for |
| --- | --- |
| Windows, PowerShell, Git | All |
| Python 3.10+ (`.venv` from `requirements.txt`) | All |
| EnergyPlus 26.1 (`ENERGYPLUS_DIR`) | 0, 1, 2, 4 |
| OpenStudio SDK 3.11 (`OPENSTUDIO_DIR`) | 1, 2, 4 |
| OpenModelica 1.26 + Buildings 13.0.1 | 2 (CDL / FMU) |
| FMPy (`pip install FMPy`) | 2 cosim |
| Node.js (`node` on PATH) | 3 |
| Unity 6 | 4 optional viewer build |
| BOPTEST / Alfalfa server | 5 / 6 live runs only |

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

# Smoke: Lessons 0-3 end to end (no Unity, no BOPTEST/Alfalfa server required)
.\.venv\Scripts\python.exe run_all.py --smoke

# Or one lesson at a time
.\.venv\Scripts\python.exe labs\tutorial00\run_all.py
.\.venv\Scripts\python.exe labs\tutorial01\run_all.py
.\.venv\Scripts\python.exe labs\tutorial02\run_all.py
.\.venv\Scripts\python.exe labs\tutorial03\run_all.py
.\.venv\Scripts\python.exe labs\tutorial04\run_all.py
.\.venv\Scripts\python.exe labs\tutorial05\run_all.py   # SKIP without BOPTEST_URL
.\.venv\Scripts\python.exe labs\tutorial06\run_all.py   # SKIP without ALFALFA_URL
~~~

## Course runner

`run_all.py` discovers `labs/tutorialNN/run_all.py` in order.

~~~powershell
.\.venv\Scripts\python.exe run_all.py --smoke          # Lessons 0-3 only
.\.venv\Scripts\python.exe run_all.py                  # all lessons (5-6 skip without URLs)
.\.venv\Scripts\python.exe run_all.py --skip 4         # skip the viewer
.\.venv\Scripts\python.exe run_all.py --only 0 1
.\.venv\Scripts\python.exe run_all.py --list
.\.venv\Scripts\python.exe run_all.py --dry-run
~~~

Lessons 5 and 6 exit 0 with `SKIP` when their server URL env vars are unset. Lesson 4’s Unity/WebGL extras are listed by `--list` and are not started unless you pass `--unity` / `--webgl` to that lesson.

Fast checks (no EnergyPlus):

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
~~~

## License

[MIT](LICENSE)
