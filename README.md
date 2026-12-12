# Demystifying Modelica, BOPTEST, and CDL for HVAC Controls

Video series on YouTube: [Talk Shop With Ben](https://www.youtube.com/@TalkShopWithBen), starting with [the series video](https://youtu.be/x9L6it51Tdg).

Hands-on building physics and HVAC controls labs using open-source tools: EnergyPlus, OpenStudio, Modelica, SciPy, and ASHRAE CDL. Each lesson is a self-contained, runnable lab with a README that explains the engineering, the code and how to check the results. BOPTEST is planned for a later lesson.

The whole course follows one building: a 10 m × 8 m × 3 m box with a gable roof over an unconditioned attic, a south window and a north door, in Chicago O'Hare TMY3 weather. Lesson 00 calibrates the box, Lesson 01 adds the roof, window and door, Lesson 02 reduces the house to one UA and one C, Lesson 03 calibrates its time constant, and Lesson 04 controls its heater with a CDL thermostat. Its dimensions, constructions and setpoints live in one file, [labs/house.json](labs/house.json).

![The little house used throughout the course](labs/tutorial01/images/openstudio_app_house.png)

*The little house used throughout the course*

## Lessons

| Lesson | Focus | Tools | Run it |
| --- | --- | --- | --- |
| [Lesson 00](labs/tutorial00/README.md) | One-zone EnergyPlus model, synthetic monthly bills, ASHRAE Guideline 14 NMBE and CV(RMSE); grid search vs SciPy `minimize` (Nelder-Mead) calibration, with the winner picked in code and saved to `best_model.json` | EnergyPlus, Python, SciPy | `labs\tutorial00\run_all.py` |
| [Lesson 01](labs/tutorial01/README.md) | The Lesson 00 winning model (read from `best_model.json`) rebuilt with the OpenStudio SDK, then a gable roof over an attic, a window and a door; optional OpenStudio MCP server for AI agents | OpenStudio SDK, EnergyPlus, Python | `labs\tutorial01\run_all.py` |
| [Lesson 02](labs/tutorial02/README.md) | The house as one UA and one C derived from its envelope, heater sized from the design load, analytical validation, comparison with the free-floating house in EnergyPlus for a Chicago week | OpenModelica, EnergyPlus, OpenStudio SDK, Python | `labs\tutorial02\run_all.py` |
| [Lesson 03](labs/tutorial03/README.md) | 14 days of the free-floating house in EnergyPlus, SciPy calibration of the house time constant from its physics value, hold-out validation, Python-to-OpenModelica numerical parity | OpenModelica, EnergyPlus, OpenStudio SDK, SciPy | `labs\tutorial03\run_all.py` |
| [Lesson 04](labs/tutorial04/README.md) | Introduction to ASHRAE CDL: a heating thermostat at the house setpoint built from Buildings Library blocks, tested against nine independent checkpoints, then closed-loop with the house and its 5 kW heater | OpenModelica, Modelica Buildings Library | `labs\tutorial04\run_all.py` |
| [Lesson 05](labs/tutorial05/README.md) (optional) | Concept lesson: Unity as a front end for EnergyPlus and OpenStudio. The house exported from IDF and SQL to a Unity viewer coloured by zone air and inside surface temperature, a live EnergyPlus Python API stream, and the OpenStudio SDK called from C# | EnergyPlus (bundled with OpenStudio), OpenStudio SDK, Python, Unity 6, .NET | `labs\tutorial05\run_all.py` |

## Prerequisites

| Requirement | Needed for | Notes |
| --- | --- | --- |
| Windows with PowerShell and Git | All | The commands in the lessons are PowerShell |
| Python 3.10 or newer | All | Tested with 3.14, NumPy, pandas 3, SciPy and Matplotlib from `requirements.txt` |
| [OpenModelica](https://openmodelica.org/download/) 1.26.3 | Lessons 2, 3, and 4 | `omc` on PATH, or set `OMC_EXE`. Lessons 0 and 1 do not use it |
| [EnergyPlus](https://energyplus.net/) 26.1 | All lessons | Lesson 0 writes a one-zone IDF and runs a full year. Lessons 1 to 4 read the Chicago weather file from it (Lesson 4 uses it to size the heater). Set `ENERGYPLUS_DIR` if it is not found |
| [OpenStudio SDK](https://github.com/NatLabRockies/OpenStudio/releases) 3.11.0 | Lessons 1, 2, and 3 | `openstudio` on PATH, the default `C:\openstudio-3.11.0` folder, or set `OPENSTUDIO_DIR`. It bundles EnergyPlus 25.2, which runs the house models; the weather file still comes from the EnergyPlus 26.1 install |
| Modelica Buildings Library 13.0.1 | Lesson 4 | Installed once with `omc labs\tutorial04\install.mos` (needs network access) |
| [Unity](https://unity.com/download) 6 (6000.4.6f1 tested) | Lesson 5, optional | Only for the viewer; `run_all.py` does not need it. Set `UNITY_EXE` if it is not under the Unity Hub folder |
| [.NET SDK](https://dotnet.microsoft.com/download) (10.0 tested) | Lesson 5, optional | Only for the OpenStudio C# probe; the NuGet restore downloads about 680 MB |

## Quick start (PowerShell)

~~~powershell
git clone https://github.com/bbartling/demystifying-modelica-boptest-cdl.git
cd demystifying-modelica-boptest-cdl
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Adjust the paths to your installed versions
$env:OPENMODELICAHOME = "C:\Program Files\OpenModelica1.26.3-64bit"
$env:Path = "$env:OPENMODELICAHOME\bin;$env:Path"
$env:ENERGYPLUS_DIR = "C:\EnergyPlusV26-1-0"
$env:OPENSTUDIO_DIR = "C:\openstudio-3.11.0"

omc .\labs\tutorial04\install.mos        # one time: Buildings Library for Lesson 4

.\.venv\Scripts\python.exe labs\tutorial00\run_all.py
.\.venv\Scripts\python.exe labs\tutorial01\run_all.py
.\.venv\Scripts\python.exe labs\tutorial02\run_all.py
.\.venv\Scripts\python.exe labs\tutorial03\run_all.py
.\.venv\Scripts\python.exe labs\tutorial04\run_all.py
.\.venv\Scripts\python.exe labs\tutorial05\run_all.py        # optional concept lesson
.\.venv\Scripts\python.exe run_all.py                       # every lesson, in order
~~~

Each runner prints `PASS` lines and exits non-zero on failure. On the reference Windows machine (OpenModelica 1.26.3, EnergyPlus 26.1.0, Python 3.14) each lesson finishes in under a minute (Lessons 2, 3 and 4 took about 37, 27 and 47 seconds). Run `git status --short` afterwards: it should print nothing.

## Run every lesson

`run_all.py` in the repository root runs `labs/tutorial00/run_all.py` through `labs/tutorial05/run_all.py` in that order. It launches each one with the same Python you used to start it, and with that lesson's folder as the working directory, so the command is the same in PowerShell, Command Prompt, and a Unix shell.

~~~powershell
.\.venv\Scripts\python.exe run_all.py
.\.venv\Scripts\python.exe run_all.py --skip 2 3
~~~

~~~bash
python run_all.py
python run_all.py --skip 2 3
python run_all.py --skip 02 03
python run_all.py --skip tutorial02 tutorial03
python run_all.py --skip tutorial2
python run_all.py --skip lesson2
python run_all.py --skip 2,3
python run_all.py --skip 2 --skip 3
python run_all.py --only 0 1
python run_all.py --list
python run_all.py --dry-run
python run_all.py --continue-on-error
~~~

A selector is a lesson number (`2` or `02`), `tutorial02`, `tutorial2`, or `lesson2`. Spaces, commas, and a repeated `--skip` or `--only` all select the same lessons. `--only` runs the chosen lessons in course order. An unknown name exits with status 2 and prints the known lesson keys. `--skip` together with `--only` is the same kind of error.

The runner stops when a lesson exits non-zero. `--continue-on-error` runs the remaining lessons anyway. Either way it finishes with a summary of PASS, SKIP, FAIL, and NOT-RUN (lessons left unstarted after a failure) and the elapsed time for each lesson that actually ran. The process exits non-zero when any lesson failed.

`python run_all.py --list` prints every discovered runner. Lesson 05 is marked optional because its README is a concept lesson, and the default run still includes `labs/tutorial05/run_all.py`. Skip it with `--skip 5`. The list also names scripts this runner leaves for you to start from the lesson READMEs: Lesson 03 `scripts/free_fit.py`, and Lesson 05 `build_viewer.py`, `build_webgl.py`, `flask_app.py`, and `csharp_probe`. Those are the Unity viewer, the WebGL build, and the OpenStudio C# probe.

The checks for this script are in `tests/` and do not start EnergyPlus:

~~~bash
python -m unittest discover -s tests -v
~~~

## What to expect

- **Lesson 0:** synthetic monthly bills (not real utility data). Baseline electricity NMBE -43.27% and CV(RMSE) 44.84% fail the Guideline 14 monthly limits (|NMBE| <= 5%, CV(RMSE) <= 15%; the hourly limits of 10% and 30% are not used). The grid search (6 runs) at 0.40 ACH and 8 W/m² passes (electricity NMBE 0.04%, CV(RMSE) 2.55%; gas NMBE 1.56%, CV(RMSE) 4.11%). SciPy Nelder-Mead (30 runs) also passes at 0.397 ACH and 7.76 W/m² (electricity 1.93% / 3.34%, gas 0.21% / 3.48%), first reaching the Guideline 14 region on run 20. The grid search wins on combined CV(RMSE) (6.66 vs 6.82) and is written to `labs/tutorial00/results/best_model.json`, which Lessons 01 to 03 read.
- **Lesson 1:** the OpenStudio rebuild of the calibrated box matches Lesson 00 (14,406.9 kWh and 124.7 therms against 14,406.6 kWh and 124.7 therms). Adding the attic roof, a south window and a north door raises annual electricity to 14,858.1 kWh (cooling up 9.8%) and gas to 128.8 therms (up 3.3%); the house still meets the Guideline 14 monthly limits against the Lesson 00 bills.
- **Lesson 2:** from the house envelope, UA = 116.03 W/K and C = 15,288,480 J/K, so tau = 36.60 h; the Chicago weather file’s cold 0.4th percentile of −20.0 °C sizes a 5,000 W heater (design load 4,757 W). The analytical check passes (maximum error 0.0004 °F for cooling and heating). With no tuning, the 1R1C house tracks the free-floating EnergyPlus house over Jan 1–7 with RMSE 1.46 °C (2.63 °F) and bias −0.23 °C.
- **Lesson 3:** starting from the physics tau of 36.60 h, calibration on week 1 gives 32.91 h (implied UA 129.05 W/K); calibration-week RMSE 1.463 → 1.431 °C and held-out week 2 RMSE 2.816 → 2.788 °C; Python and Modelica agree to about 1e-6 °C.
- **Lesson 4:** nine of nine thermostat checkpoints at the 21 °C house setpoint pass and the output switches at exactly 60, 180, 360 and 480 s. Closed loop with the house: at 0 °C outdoors it recovers from 18 °C in 3.85 h, holds 20.5–21.5 °C and cycles every 3.40 h at a 0.487 duty cycle, matching UA × 21 / 5,000; at a constant −20 °C outdoors the heater recovers in 24.73 h and holds the band.
- **Lesson 5 (optional):** the house runs a full year in 3.5 s; 2 zones and 13 surfaces get 8,760 hourly values. At the coldest January hour (-22.6 °C outdoors) the room air is held at 21.0 °C but the window's inside face is 4.6 °C and the attic is -23.4 °C; the attic reaches 59.56 °C in August. The live stream delivers 672 of 672 timesteps for Jan 1-7, and the OpenStudio C# SDK loads the house and translates it to 77 IDF objects with 0 errors.

Lessons 2 and 3 use an intentionally simplified 1R1C model and approximate hourly input alignment as an educational exercise, not a calibrated real-building model. Lesson 4 is a functional test of a CDL-style controller built from Buildings Library blocks; it is not a formal ASHRAE Standard 231 conformance check.

All compiler-generated C sources, executables, CSV results, EnergyPlus output, optimization data and plots are ignored by Git, including the generated `HouseData.mo` and `WeatherData.mo` packages.

## Planned PyBog lesson

Reuse the Lesson 04 thermostat and its nine room-temperature inputs. Export the controller as a CXF JSON-LD graph, generate a Niagara wire sheet with PyBog, and replay the inputs on a test station. Compare the initial heating call, the two exact deadband boundaries, and the four transitions with the OpenModelica reference. Record the station scan interval so readers can interpret any timing difference. The current labs provide the reference trace. Station results belong in the future lesson.

## License

[MIT](LICENSE)
