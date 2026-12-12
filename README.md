# Demystifying Modelica, BOPTEST, and CDL for HVAC Controls

Video series on YouTube: [Talk Shop With Ben](https://www.youtube.com/@TalkShopWithBen), starting with [the series video](https://youtu.be/x9L6it51Tdg).

These labs teach building heat transfer and HVAC controls with EnergyPlus, OpenStudio, Modelica, SciPy and the ASHRAE Control Description Language (CDL). Each lesson has a runner and a guide to the engineering, code and results. The Building Optimization Testing Framework (BOPTEST) is planned for a later lesson.

The whole course follows one building: a 10 m × 8 m × 3 m box with a gable roof over an unconditioned attic, a south window and a north door, in Chicago O'Hare TMY3 weather. Lesson 00 calibrates the box, Lesson 01 adds the roof, window and door, Lessons 02 and 03 practice on a one-state Modelica stand-in, Lesson 04 puts a CDL thermostat back on the EnergyPlus house, and Lesson 05 draws that house. Its dimensions, constructions and setpoints live in one file, [labs/house.json](labs/house.json).

## How the lessons fit together

EnergyPlus is the building. The Modelica 1R1C model in Lessons 2 and 3 is a small stand-in so you can learn tau and, in the Lesson 4 appendix, see a CDL thermostat on a plant you can solve by hand. Unity only draws. It does not run a heat balance.

| Lesson | Building physics | SciPy | ASHRAE CDL | Handoff |
| --- | --- | --- | --- | --- |
| [00](labs/tutorial00/README.md) | EnergyPlus, the flat-roof box | Yes. Grid search and Nelder-Mead, scored against synthetic monthly bills | No | `best_model.json`: the winning ACH and lighting |
| [01](labs/tutorial01/README.md) | EnergyPlus, built with the OpenStudio SDK | No | No | The house: gable roof, attic, south window, north door |
| [02](labs/tutorial02/README.md) | EnergyPlus is the reference. A Modelica 1R1C (one UA, one C) is the stand-in | No | No | UA, C, tau = C/UA, and a 5 kW heater |
| [03](labs/tutorial03/README.md) | EnergyPlus is still the reference. The 1R1C stand-in is what gets adjusted | Yes, offline only. `minimize_scalar` tunes the single number tau on week 1 | No | A fitted tau. After the fit, SciPy is done |
| [04](labs/tutorial04/README.md) | EnergyPlus again, the Lesson 01 house | No | Yes. `HeatingThermostat.mo`, checked on its own, then exported as an FMU | January 1–7 of that house under the CDL controller, with an optional UDP stream Lesson 05 already understands |
| [05](labs/tutorial05/README.md) | EnergyPlus. Unity is the dashboard | No | No | Zone and surface colors from a year of results, or from live datagrams |

Lessons 2 and 3 exist so the time constant and the thermostat are visible before the plant gets detailed. tau = C/UA is how slowly that stand-in forgets its temperature. Lesson 4 leaves the stand-in behind: OpenModelica writes the CDL block as an FMI 2.0 co-simulation FMU, and `run_cosim.py` steps that FMU on every EnergyPlus zone timestep, passing zone air temperature in and writing the heating setpoint the ideal-loads system follows.

Lesson 5 is the screen on top of EnergyPlus. Stored hourly results replay the year. Live mode listens for the same JSON datagrams `live_stream.py` sends, and Lesson 4 can send those datagrams while the co-simulation runs (`--udp 127.0.0.1:8765`). Future Lesson 6 scales the same idea up to full LBNL BOPTEST: CDL controllers on EnergyPlus test cases, with this viewer still on the live stream.

![The Lesson 01 house in the Lesson 05 Unity viewer with the house dashboard](labs/tutorial05/images/unity_dashboard.png)

*The house used throughout the course, in the Lesson 05 Unity viewer at the coldest January hour (-22.6 °C outdoors, 3,737 W of delivered heat). The OpenStudio view of the same house is in [Lesson 01](labs/tutorial01/README.md); Lesson 00 starts with the simpler flat-roof box.*

## Start with the heat balance

You can follow the first pass with algebra and unit conversions. The differential equations and optimizer derivations in the lesson deep dives are a second pass. Keep one question in mind as the tools change. **What physical quantity did the model predict, and what evidence would let you check it?**

| Idea | A check you can do before running a solver |
|---|---|
| Power and energy | A heater delivering 5 kW for 30 minutes supplies 2.5 kWh of heat. Calculating purchased energy also requires an equipment model or an assumed efficiency. |
| Air changes per hour (ACH) | The room holds 240 m³ of air. At 0.40 ACH, the modeled outdoor airflow is 96 m³/h. At a given airflow, colder outdoor air takes more heat to bring up to room temperature. |
| Heat loss, $UA$ | Each kelvin of indoor–outdoor difference costs this simplified house about 116 W. With a 21 K difference, the model loses about 2.44 kW. The units are W/K × K = W. This effective conductance includes infiltration as well as heat flow through the envelope. |
| Heat storage, $C$ | At the same instant, switching on the 5 kW heater leaves about 2.56 kW to warm the house. Divide by 15.29 MJ/K and multiply by 3,600 s/h to predict an initial rise of about 0.60 K/h. The warming slows as heat loss rises. |
| Thermostat memory | At 21°C, could the heat be on? Yes. It could also be off. Trace the last crossing of the 20.5°C or 21.5°C threshold to decide. |

The source of the comparison changes along the way. Lesson 00 scores against synthetic bills made by the same simulator. Lesson 01 compares two implementations of the box at matching inputs. Lessons 02–03 compare a one-temperature approximation with an EnergyPlus house, including a separate week for judging the fit. Lesson 04 checks specified switching behavior and a closed-form heat balance. Lesson 05 displays EnergyPlus outputs. Field validation would require independent building measurements.

## Lessons

| Lesson | Focus | Tools | Run it |
| --- | --- | --- | --- |
| [Lesson 00](labs/tutorial00/README.md) | One-zone EnergyPlus model, synthetic monthly bills, ASHRAE Guideline 14 NMBE and CV(RMSE); grid search vs SciPy `minimize` (Nelder-Mead) calibration, with the winner picked in code and saved to `best_model.json` | EnergyPlus, Python, SciPy | `labs\tutorial00\run_all.py` |
| [Lesson 01](labs/tutorial01/README.md) | The Lesson 00 winning model (read from `best_model.json`) rebuilt with the OpenStudio SDK, then a gable roof over an attic, a window and a door; optional OpenStudio MCP server for AI agents | OpenStudio SDK, EnergyPlus, Python | `labs\tutorial01\run_all.py` |
| [Lesson 02](labs/tutorial02/README.md) | The house as one UA and one C derived from its envelope, heater sized from the design load, analytical validation, comparison with the free-floating house in EnergyPlus for a Chicago week | OpenModelica, EnergyPlus, OpenStudio SDK, Python | `labs\tutorial02\run_all.py` |
| [Lesson 03](labs/tutorial03/README.md) | 14 days of the free-floating house in EnergyPlus, SciPy calibration of the house time constant from its physics value, hold-out validation, Python-to-OpenModelica numerical parity | OpenModelica, EnergyPlus, OpenStudio SDK, SciPy | `labs\tutorial03\run_all.py` |
| [Lesson 04](labs/tutorial04/README.md) | ASHRAE CDL heating thermostat, checked on a scripted temperature staircase, exported as an FMI co-simulation FMU, then run on the Lesson 01 house in EnergyPlus. Optional 1R1C appendix | OpenModelica, Buildings Library, EnergyPlus, FMPy | `labs\tutorial04\run_all.py` |
| [Lesson 05](labs/tutorial05/README.md) (optional) | Concept lesson: Unity as a front end for EnergyPlus and OpenStudio. The house exported from IDF and SQL to a Unity viewer coloured by zone air and inside surface temperature, a live EnergyPlus Python API stream, and the OpenStudio SDK called from C# | EnergyPlus (bundled with OpenStudio), OpenStudio SDK, Python, Unity 6, .NET | `labs\tutorial05\run_all.py` |

## Prerequisites

| Requirement | Needed for | Notes |
| --- | --- | --- |
| Windows with PowerShell and Git | All | The commands in the lessons are PowerShell |
| Python 3.10 or newer | All | Tested with 3.14, NumPy, pandas 3, SciPy and Matplotlib from `requirements.txt` |
| [OpenModelica](https://openmodelica.org/download/) 1.26.3 | Lessons 2, 3, and 4 | `omc` on PATH, or set `OMC_EXE`. Lessons 0 and 1 do not use it |
| [EnergyPlus](https://energyplus.net/) 26.1 | All lessons | Lesson 0 writes a one-zone IDF and runs a full year. Lessons 1 to 4 read the Chicago weather file from it. Lesson 4 also co-simulates the house with the EnergyPlus that ships inside OpenStudio (it has the Python API). Set `ENERGYPLUS_DIR` if the weather file is not found |
| [OpenStudio SDK](https://github.com/NatLabRockies/OpenStudio/releases) 3.11.0 | Lessons 1, 2, 3, 4 and 5 | `openstudio` on PATH, the default `C:\openstudio-3.11.0` folder, or set `OPENSTUDIO_DIR`. The bundled EnergyPlus 25.2 runs the house models and is the engine Lesson 4 co-simulates (it includes `pyenergyplus`). The weather file comes from the EnergyPlus 26.1 installation. |
| Modelica Buildings Library 13.0.1 | Lesson 4 | Installed once with `omc labs\tutorial04\install.mos` (needs network access). The CDL thermostat and its FMU export both load it |
| [FMPy](https://github.com/CATIA-Systems/FMPy) | Lesson 4 co-simulation | `pip install FMPy` inside the course virtual environment. It is not listed in `requirements.txt`, and the unit tests do not import it. It steps the exported thermostat FMU |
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

Each runner prints its checks and exits non-zero on failure. Allow several minutes for the full course. Lesson 00 alone runs a synthetic billing year, a six-case grid and a budgeted 30-evaluation search. Simulation results and compiler products are ignored by Git.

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

`--only` and `--skip` select top-level runners. A selected lesson can still prepare a prerequisite. For example, on a fresh checkout Lesson 05 builds the Lesson 01 house, and Lesson 01 generates synthetic bills if needed. Lessons 02 and 03 each build their own free-floating reference.

The fast tests cover the command-line runner and engineering calculations. Install `requirements.txt` first. The simulation runs in the lesson commands above exercise the external engines.

~~~bash
python -m unittest discover -s tests -v
~~~

## What to expect

- **Lesson 0:** synthetic monthly bills (not real utility data). Baseline electricity NMBE -43.27% and CV(RMSE) 44.84% fail the Guideline 14 monthly limits (|NMBE| <= 5%, CV(RMSE) <= 15%; the hourly limits of 10% and 30% are not used). The grid search (6 runs) at 0.40 ACH and 8 W/m² passes (electricity NMBE 0.04%, CV(RMSE) 2.55%; gas NMBE 1.56%, CV(RMSE) 4.11%). SciPy Nelder-Mead (30 runs) also passes at 0.397 ACH and 7.76 W/m² (electricity 1.93% / 3.34%, gas 0.21% / 3.48%), first reaching the Guideline 14 region on run 20. The grid search wins on combined CV(RMSE) (6.66 vs 6.82) and is written to `labs/tutorial00/results/best_model.json`, which Lessons 01 to 03 read.
- **Lesson 1:** the OpenStudio rebuild of the calibrated box matches the Lesson 00 box at the same ACH and lighting. Both report 14,406.6 kWh and 124.7 therms (Lesson 01 README, matched-input outputs). Adding the attic roof, a south window and a north door raises annual electricity to 14,858.1 kWh (cooling up 9.8%) and gas to 128.8 therms (up 3.3%); the house still meets the Guideline 14 monthly limits against the Lesson 00 bills.
- **Lesson 2:** from the house envelope, UA = 116.03 W/K and C = 15,288,480 J/K, so tau = 36.60 h; the Chicago weather file’s cold 0.4th percentile of −20.0 °C sizes a 5,000 W heater (design load 4,757 W). The analytical check passes (maximum error 0.0004 °F for cooling and heating). With no tuning, the 1R1C house tracks the free-floating EnergyPlus house over Jan 1–7 with RMSE 1.47 °C (2.65 °F) and bias −0.24 °C.
- **Lesson 3:** starting from the physics tau of 36.60 h, calibration on week 1 gives 32.91 h (implied UA 129.04 W/K); calibration-week RMSE 1.470 → 1.437 °C and held-out week 2 RMSE 2.816 → 2.787 °C; Python and Modelica agree to about 1e-6 °C.
- **Lesson 4:** the open-loop CDL test passes all nine checkpoints at the 21 °C setpoint and switches at 60, 180, 360 and 480 s. The runner then exports that thermostat as an FMI 2.0 co-simulation FMU and runs it on the Lesson 01 house in the OpenStudio-bundled EnergyPlus for January 1–7 (`pip install FMPy` first). The co-simulation prints its own PASS lines (uniform grid, finite sensors and heating, command-to-setpoint mapping, OFF-state tolerance, actuator effect, then switch count, room range, thermal kWh and command-on fraction as separate numbers). On the reference Windows machine the 6-step week gives 1,008 intervals, 389 switches, a 19.19-21.88 °C room and 262.07 kWh of sensible heat from the SQL interval means (end-of-interval API samples would give 230.32 kWh); the 12-step week gives 2,016 intervals, 771 switches, 18.45-22.16 °C and 217.83 kWh. The committed `cosim_*.png` come from that 6-step run. The optional 1R1C appendix (`run_rc_check.py`, frozen 5,000 W / −20.0 °C scenario) is separate: at 0 °C outdoors, recovery 3.85 h, 3.40 h cycles, duty 0.487; at a constant −20 °C, recovery 24.73 h.

On the Windows machine that has OpenModelica, OpenStudio and FMPy, from the repository root:

~~~powershell
.\.venv\Scripts\python.exe -m pip install FMPy
.\.venv\Scripts\python.exe labs\tutorial04\export_fmu.py
.\.venv\Scripts\python.exe labs\tutorial04\run_cosim.py --steps-per-hour 6
.\.venv\Scripts\python.exe labs\tutorial04\run_cosim.py --steps-per-hour 12
~~~

The 6-step run rewrites `labs\tutorial04\images\cosim_january.png`, `cosim_heating.png`, and `labs\tutorial04\energyplus\cosim\cosim.csv`. Copy those three files aside before the 12-step command: that command writes the same paths again. Quote the PASS lines from each run. The appendix recovery hours are a different plant.
- **Lesson 5 (optional):** the house runs a full year in 3.5 s; 2 zones and 13 surfaces get 8,760 hourly values. At the coldest January hour (-22.6 °C outdoors) the room air is held at 21.0 °C but the window's inside face is 4.6 °C and the attic is -23.4 °C; the attic reaches 59.56 °C in August. The live stream delivers 672 of 672 timesteps for Jan 1-7, and the OpenStudio C# SDK loads the house and translates it to 77 IDF objects with 0 errors. The viewer has a drone fly-around and BAS-style analytics popups (zone temperature trend and box plot).

![Zone air temperature trend popup in the Lesson 05 viewer](labs/tutorial05/images/unity_trend.png)

Lessons 2 and 3 use an intentionally simplified 1R1C model and approximate hourly input alignment as an educational exercise, not a calibrated real-building model. Lesson 4 checks a CDL thermostat built from Buildings Library blocks and then co-simulates it with the EnergyPlus house; it is not a formal ASHRAE Standard 231 conformance check.

Compiler output, EnergyPlus runs, FMUs, and working-copy plots are ignored by Git, including the generated `HouseData.mo` and `WeatherData.mo` packages. The figures embedded from `labs/tutorial02/images`, `labs/tutorial03/images`, and `labs/tutorial04/images` are tracked so the comparisons are visible on GitHub.

## Planned PyBog lesson

Reuse the Lesson 04 thermostat and its nine room-temperature inputs. Export the controller as a CXF JSON-LD graph, generate a Niagara wire sheet with PyBog, and replay the inputs on a test station. Compare the initial heating call, the two exact deadband boundaries, and the four transitions with the OpenModelica reference. Record the station scan interval so readers can interpret any timing difference. The current labs provide the reference trace. Station results belong in the future lesson.

## License

[MIT](LICENSE)
