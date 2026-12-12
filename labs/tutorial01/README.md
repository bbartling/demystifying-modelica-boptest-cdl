# Lesson 01 — OpenStudio model building on Lesson 00

[Course home](../../README.md) | [Previous: Lesson 00](../tutorial00/README.md) | [Next: Lesson 02](../tutorial02/README.md)

## Learning objectives

Lesson 00 wrote its one-zone box as plain IDF text. In this lesson you build the same box with the [OpenStudio SDK](https://openstudio.net/), check that it gives the same answer, and then make it look a little more like a building: a gable roof over an attic, a window and a door. By the end you should be able to:

- create spaces, surfaces, subsurfaces, constructions, loads, a thermostat and an ideal-loads system with the OpenStudio Python API;
- translate an OpenStudio model (`.osm`) to an EnergyPlus input file (`.idf`) and run it with the OpenStudio CLI;
- read monthly meters straight from EnergyPlus's SQLite output;
- explain why a roof, a window and a door change heating and cooling energy;
- point an AI agent at the model through the OpenStudio MCP server.

There is no Modelica here either. Lesson 02 starts the Modelica part of the course.

## Directory checklist — before and after running

~~~text
tutorial01/
  README.md
  paths.py          finds the OpenStudio CLI and the Lesson 00 weather file
  house_parameters.py loads shared house inputs and the optional Lesson 00 winner
  build_model.py    builds the box, the house or the free-floating house (Lessons 02-03) from ../house.json
  compare.py        reads the results and compares them with Lesson 00
  run_all.py
~~~

After `run_all.py`, these generated files also exist. Git ignores them.

~~~text
tutorial01/
  openstudio/
    box/box.osm  box.idf  box.osw  run/eplusout.sql ...
    house/house.osm  house.idf  house.osw  run/eplusout.sql ...
  results/
    monthly_comparison.csv
    monthly_comparison.png
    summary.csv
~~~

Lesson 01 reads `../tutorial00/results/truth_monthly.csv`, `utility_bills.csv` and, when it exists, `best_model.json` (the calibrated model Lesson 00 picked). If you have not run Lesson 00, `run_all.py` runs its `make_bills.py` first and the models use the `house.json` defaults; run `labs\tutorial00\run_all.py` first to get the programmatic hand-off.

## 1. Set up OpenStudio on Windows

You need everything from Lesson 00 (Git, Python, EnergyPlus 26.1 for its weather files) plus the OpenStudio SDK. This lesson was run with OpenStudio 3.11.0, which bundles EnergyPlus 25.2.0.

1. Open the [OpenStudio releases page](https://github.com/NatLabRockies/OpenStudio/releases) and download the Windows build of the latest stable release (not an alpha or RC), for example `OpenStudio-3.11.0+241b8abb4d-Windows.exe`.
2. Run the installer and keep the default folder, `C:\openstudio-3.11.0`. If you cannot run an installer, download the `-Windows.tar.gz` from the same release and extract it into `C:\openstudio-3.11.0` instead.
3. Check it in PowerShell:

~~~powershell
$env:OPENSTUDIO_DIR = "C:\openstudio-3.11.0"
& "$env:OPENSTUDIO_DIR\bin\openstudio.exe" --version             # 3.11.0+241b8abb4d
& "$env:OPENSTUDIO_DIR\bin\openstudio.exe" energyplus_version     # 25.2.0+cf7368216c
~~~

Then, from the repository root:

~~~powershell
$env:ENERGYPLUS_DIR = "C:\EnergyPlusV26-1-0"
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $py labs\tutorial01\run_all.py
~~~

Expected final line: `PASS: Lesson 1 complete`. Then run `git status --short`. It should print nothing.

**Which Python runs OpenStudio?** The OpenStudio CLI carries its own Python 3.12 with the `openstudio` module built in. `run_all.py` runs `build_model.py` through `openstudio execute_python_script`, so the course virtual environment needs nothing new. You can also `pip install openstudio==3.11.0` into a Python 3.8 to 3.13 environment and `import openstudio` directly. There is no wheel for Python 3.14 yet, which is why this lesson does not depend on one.

`paths.py` finds the CLI in this order: `OPENSTUDIO_DIR`, then `openstudio` on `PATH`, then the newest `C:\openstudio-*` folder. The weather file is found exactly as in Lesson 00 (it reuses Lesson 00's code), so both lessons use the Chicago O'Hare TMY3 file from the EnergyPlus 26.1 install.

## 2. Step 1: rebuild the Lesson 00 box

~~~powershell
$os = "$env:OPENSTUDIO_DIR\bin\openstudio.exe"
$epw = & $py -c "import sys; sys.path.insert(0, 'labs/tutorial01'); import paths; print(paths.epw_path())"
& $os execute_python_script labs\tutorial01\build_model.py box $epw labs\tutorial01\openstudio\box
~~~

[build_model.py](build_model.py) reads every dimension, construction, load and setpoint from [labs/house.json](../house.json), the one file that defines the house for the whole course. [house_parameters.py](house_parameters.py) layers Lesson 00's selected infiltration and lighting values over those defaults when `best_model.json` exists; otherwise it uses the defaults unchanged. For the box it uses the calibrated inputs Lesson 00 found (0.40 ACH, 8 W/m² lights) and the other shared inputs: a 10 m by 8 m by 3 m room, RSI 2.0 walls, an RSI 3.5 flat roof, an adiabatic 100 mm concrete floor, 6 W/m² plug load, 21 °C heating and 24 °C cooling.

| Lesson 00 IDF object | OpenStudio Python call |
|---|---|
| `Zone` and six `BuildingSurface:Detailed` | `Space.fromFloorPrint(points, 3.0, model)` plus a `ThermalZone` |
| `Material:NoMass`, `Material`, `Construction` | `MasslessOpaqueMaterial`, `StandardOpaqueMaterial`, `Construction` |
| `ZoneInfiltration:DesignFlowRate` | `SpaceInfiltrationDesignFlowRate` with `setAirChangesperHour(0.40)` |
| `Lights`, `ElectricEquipment` | `LightsDefinition` / `Lights`, `ElectricEquipmentDefinition` / `ElectricEquipment` |
| Thermostat objects | `ThermostatSetpointDualSetpoint` with two `ScheduleConstant` |
| `ZoneHVAC:IdealLoadsAirSystem` and its node wiring | `ZoneHVACIdealLoadsAirSystem(model).addToThermalZone(zone)` |

**Hand-off from Lesson 00.** Lesson 00 compares a grid search with SciPy Nelder-Mead and writes the winner (Guideline 14 monthly pass first, then lowest combined CV(RMSE)) to `../tutorial00/results/best_model.json`. `build_model.py` reads the winning `infiltration_ach` and `lighting_w_per_m2` from it and prints a banner such as `Loaded winning Tutorial 0 model (Grid Search, 6 runs): 0.400 ACH, 8.00 W/m2, GL14 pass=True` before building each model. Nothing is typed by hand: if a later Lesson 00 run picks SciPy's off-grid answer instead, Lesson 01 builds that model. If the file is missing, it falls back to the values in `house.json`. The same rule applies to the `freefloat` variant that Lessons 02 and 03 use (infiltration only, since it has no lights).

Two details keep the comparison fair. The ideal-loads system is told to bill heating as natural gas and cooling as electricity (`setHeatingFuelType`, `setCoolingFuelType`), as in Lesson 00, and dehumidification is off. The infiltration coefficients are set to 1, 0, 0, 0 so the air-change rate is constant. OpenStudio writes the node lists, equipment lists and connections for you, which is most of the IDF text Lesson 00 had to type by hand.

## 3. Step 2: add a roof, a window and a door

~~~powershell
& $os execute_python_script labs\tutorial01\build_model.py house $epw labs\tutorial01\openstudio\house
~~~

The "house" variant keeps the room exactly as it was and adds:

| Element | Geometry | Construction |
|---|---|---|
| Attic zone | gable roof, ridge running east-west, 2 m above the ceiling (about a 27° pitch) | unconditioned, 1.0 ACH of venting air |
| Ceiling / attic floor | the room's old roof, now an interzone pair made with `room.matchSurfaces(attic)` | the same RSI 3.5 insulation that was on the flat roof |
| Two roof slopes | 44.72 m² each | roof deck, RSI 0.15 |
| Two gable ends | 8 m² triangles on the east and west | RSI 0.5 |
| South window | 3.0 m by 1.5 m, sill at 0.9 m (4.5 m², 15% of the south wall) | simple glazing, U 2.8 W/m²K, SHGC 0.40, VT 0.6 |
| North door | 1.0 m by 2.1 m (2.1 m²) | RSI 0.4 |

Surfaces are lists of `Point3d` vertices, counterclockwise as seen from outside, so the outward normal points away from the zone. A window or door is a `SubSurface` placed in the plane of its wall with `setSurface(wall)`; EnergyPlus subtracts its area from the wall, so the south wall's net area drops from 30.0 to 25.5 m² and the north wall's from 30.0 to 27.9 m². The door sits 2 cm above the floor line. With its bottom edge exactly on the wall's bottom edge, EnergyPlus 25.2 warned that the wall "does not surround" the door.

The attic is marked `setPartofTotalFloorArea(False)`, so per-area reports still use the 80 m² room.

The script prints every surface with its boundary condition and gross and net area, which is the quickest way to check geometry without a viewer.

## 4. Step 3: translate to IDF and run

`build_model.py` saves three files per variant:

- `box.osm` / `house.osm`, the OpenStudio model;
- `box.idf` / `house.idf`, the EnergyPlus input from `openstudio.energyplus.ForwardTranslator().translateModel(model)`. Diff `box.idf` against Lesson 00's `../tutorial00/energyplus/truth/box.idf` to see what OpenStudio adds;
- `box.osw` / `house.osw`, a minimal OpenStudio Workflow file naming the seed model and the weather file, with no measures.

~~~powershell
& $os run -w labs\tutorial01\openstudio\box\box.osw
& $os run -w labs\tutorial01\openstudio\house\house.osw
~~~

`openstudio run` translates the model again, runs the EnergyPlus 25.2 bundled with OpenStudio and leaves the outputs in `openstudio/<variant>/run/`: `eplusout.err`, `eplustbl.htm` and `eplusout.sql`. On the reference machine each annual run took about 2 to 3 seconds. Both runs finished with 0 severe errors. The remaining warnings are OpenStudio's default life-cycle cost objects and monthly reports, which do not affect energy.

## 5. Step 4: compare with Lesson 00

~~~powershell
& $py labs\tutorial01\compare.py
~~~

[compare.py](compare.py) reads monthly meters from each OpenStudio `eplusout.sql` with one SQL query, converts joules to kWh and therms exactly as Lesson 00 does, and runs a matching Lesson 00 IDF reference using the same selected ACH and lighting. That makes the software parity comparison fair if the optimizer selected an off-grid pair. It also scores each model against Lesson 00's synthetic bills with the same Guideline 14 formulas and the **monthly** limits: |NMBE| <= 5% and CV(RMSE) <= 15% for each fuel. (Guideline 14's hourly limits, ±10% and 30%, apply only to hourly calibration data; there is no separate annual limit. See [Lesson 00, section 4](../tutorial00/README.md#4-guideline-14-monthly-statistics).)

`results/summary.csv` has one row per model with `calibration_source` (for example `Tutorial 00 best_model.json: Grid Search (6 runs)`), `infiltration_ach`, `lighting_w_per_m2`, annual kWh and therms, NMBE and CV(RMSE) per fuel, `gl14_monthly_nmbe_limit_pct` (5), `gl14_monthly_cvrmse_limit_pct` (15), and per-fuel and overall pass/fail. `results/monthly_comparison.png` shows the bills and the three models for each fuel, lists NMBE, CV(RMSE) and pass/fail against the monthly limits on each panel, and names the inherited Lesson 00 winner in its title.

Results from the reference run (Chicago O'Hare TMY3; the bills are Lesson 00's made-up example bills):

| Model | Electricity kWh | Gas therms | Elec NMBE % | Elec CV(RMSE) % | Gas NMBE % | Gas CV(RMSE) % | Meets monthly limits |
|---|---:|---:|---:|---:|---:|---:|---|
| Lesson 00 box (IDF, matched inputs, EnergyPlus 26.1) | 14,406.6 | 124.7 | 0.04 | 2.55 | 1.56 | 4.11 | yes |
| Lesson 01 box (OpenStudio, EnergyPlus 25.2) | 14,406.6 | 124.7 | 0.04 | 2.55 | 1.56 | 4.11 | yes |
| Lesson 01 house (roof, window, door) | 14,857.5 | 128.9 | -3.37 | 4.63 | -2.09 | 5.04 | yes |

Cooling electricity is 4,595.4 kWh for the box and 5,046.3 kWh for the house, up 9.8%. Lights and plugs are 9,811.2 kWh in both, because they are constant loads. Gas goes up 3.4%.

**The rebuild.** The OpenStudio box and the Lesson 00 box agree to 0.00% for both fuels at the precision printed by `compare.py`, even though they ran on different EnergyPlus versions. The displayed totals are 14,406.6 kWh and 124.7 therms for both models. That is the check that matters before you change anything: if the rebuild had not matched, any difference after adding the roof would be meaningless. `compare.py` fails if the two boxes are more than 2% apart in electricity or 5% in gas. The reference figures here are from the run where the grid search won; if a later calibration picks another pair, the comparison runner regenerates this matched-input IDF reference.

**What the house changed, and why.**

- *The window lets the sun in.* At an SHGC of 0.40, sunlight through 4.5 m² of south glass is extra heat in the room. In summer the ideal-loads system has to remove it, which is most of the cooling increase, from April to October in the monthly table. In winter that solar gain is useful and partly cancels the window's heat loss.
- *The window and door lose more heat than wall.* The window's U of 2.8 W/m²K is more than five times the wall's 0.5 W/m²K (RSI 2.0), and the door at RSI 0.4 is weaker too. Together they raise winter heat loss, which shows up as the higher gas use from November to April.
- *The attic changes what the ceiling sees.* In Lesson 00 the insulated roof faced the sky directly. Now the same RSI 3.5 layer faces an attic whose roof deck soaks up sun. On sunny summer days the attic can get hotter than the outdoor air, so more heat comes down through the ceiling. In winter the attic acts as a buffer between the ceiling and the cold sky. To measure this yourself, add the zone mean air temperature output for ATTIC and compare it with the outdoor air temperature.

The house still meets the Guideline 14 monthly limits against the Lesson 00 bills, so these are realistic changes that a monthly calibration would not catch. That is Lesson 00's warning in action: passing NMBE and CV(RMSE) does not prove the geometry or the inputs are right.

To isolate effects, use a scratch copy and change one feature at a time. Preserve valid surface boundaries and constructions, especially when removing the attic; rerun and check EnergyPlus diagnostics before comparing end uses. The combined comparison alone does not quantify each feature's individual contribution.

## 6. Open the model in the OpenStudio Application

`openstudio/house/house.osm` is a normal OpenStudio model, so you can open it in the free [OpenStudio Application](https://github.com/openstudiocoalition/OpenStudioApplication) to look at the geometry, constructions and loads, or keep editing it there. For SDK 3.11.0, OpenStudio Application 1.12.0-rc2 was run with this lesson's house model. It is a free download from the [OpenStudioApplication releases](https://github.com/openstudiocoalition/OpenStudioApplication/releases): download the `-Windows.zip` asset and extract it anywhere you can write, with no admin rights needed. It is a release candidate. The stable 1.11.x Windows installers, which are also built on SDK 3.11.0, are on the OpenStudio Coalition website, which asks you to create a free account first.

Open `labs\tutorial01\openstudio\house\house.osm` and go to the Geometry tab to see the gable roof, the south window and the north door:

![The Lesson 01 house model in the 3D geometry view of OpenStudio Application 1.12.0-rc2: gable roof, attic, and the south window](images/openstudio_app_house.png)

*The Lesson 01 house model (`house.osm`) in the Geometry tab of OpenStudio Application 1.12.0-rc2.*

## 7. Drive the model from an AI agent with the OpenStudio MCP server

[openstudio-mcp](https://github.com/NatLabRockies/openstudio-mcp) is a Model Context Protocol (MCP) server from the OpenStudio team. It gives an AI agent such as Cursor, Claude or Codex about 200 OpenStudio tools: load and save models, list and edit geometry, constructions, loads and HVAC, run simulations and pull results.

The project's main install path is Docker (`nrel/openstudio-mcp`). Without Docker it also runs as a plain Python package on Windows. These steps use Python 3.13, because the `openstudio` wheel it needs has no 3.14 build:

~~~powershell
cd $HOME\Documents
git clone --branch v1.3.1 https://github.com/NatLabRockies/openstudio-mcp.git
cd openstudio-mcp
uv venv --python 3.13 .venv
uv pip install --python .venv\Scripts\python.exe .
~~~

Then add a server to `%USERPROFILE%\.cursor\mcp.json`. Keep any servers already in the file. `OPENSTUDIO_MCP_INPUT_ROOT` is the folder the server may read models from; here it is this repository.

~~~json
{
  "mcpServers": {
    "openstudio-mcp": {
      "command": "C:\\Users\\<you>\\Documents\\openstudio-mcp\\.venv\\Scripts\\openstudio-mcp.exe",
      "args": [],
      "env": {
        "OPENSTUDIO_MCP_MODE": "prod",
        "OPENSTUDIO_MCP_RUN_ROOT": "C:/Users/<you>/Documents/openstudio-mcp-data/runs",
        "OPENSTUDIO_MCP_MEASURES_DIR": "C:/Users/<you>/Documents/openstudio-mcp-data/measures",
        "OPENSTUDIO_MCP_INPUT_ROOT": "C:/Users/<you>/Documents/demystifying-modelica-boptest-cdl",
        "PATH": "C:\\openstudio-3.11.0\\bin;C:\\Windows\\System32;C:\\Windows"
      }
    }
  }
}
~~~

Reload Cursor's MCP servers and check that `openstudio-mcp` shows its tools. These tools were tried against this lesson's `house.osm`:

| Tool | What it returned for `house.osm` |
|---|---|
| `load_osm_model` (`osm_path`) | loaded, 2 spaces, 2 thermal zones |
| `get_model_summary` | 11 surfaces, 2 subsurfaces, 7 constructions, 1 lights, 1 electric equipment, 1 zone HVAC |
| `list_subsurfaces` | `NorthDoor` (Door, 2.1 m²) on `NorthWall`; `SouthWindow` (FixedWindow, 4.5 m²) on `SouthWall` |
| `list_thermal_zones` | `ZONE ONE` with one piece of equipment, `ATTIC` with none |

Other tools that fit this lesson include `list_surfaces`, `get_surface_details`, `set_window_to_wall_ratio`, `create_subsurface`, `save_osm_model`, `run_simulation`, `get_run_status`, `extract_summary_metrics` and `compare_runs`. The 3D viewer tool `view_model` and the other common-measure tools need the measures that ship in the Docker image. In the plain Python install they report "Measure not found".

An example prompt for Cursor's agent:

~~~text
Use the openstudio-mcp server. Load
C:/Users/<you>/Documents/demystifying-modelica-boptest-cdl/labs/tutorial01/openstudio/house/house.osm,
list its surfaces and subsurfaces, then set the window-to-wall ratio of SouthWall to 0.30
with a 0.9 m sill. Save the model as house_wwr30, run an annual simulation with the
Chicago O'Hare EPW from my EnergyPlus install, and compare its EUI and end uses
with the original house.
~~~

Read what the agent did before you trust it, the same way you check a script: which surfaces it changed, which weather file it used, and whether the run finished without severe errors.

## 8. One-command run

~~~powershell
& $py labs\tutorial01\run_all.py
~~~

The runner prints the OpenStudio and EnergyPlus versions, builds and runs the box and the house, checks each `eplusout.err` for success, runs `compare.py` and ends with `PASS: Lesson 1 complete`. It took about 10 seconds on the reference machine.

## Troubleshooting

| Symptom | Check |
|---|---|
| OpenStudio CLI not found | Set `OPENSTUDIO_DIR` to the install folder, the one with `bin\openstudio.exe` |
| EnergyPlus or EPW not found | Set `ENERGYPLUS_DIR`, as in Lesson 00. Only its `WeatherData` folder is used here |
| `pip install openstudio` finds no version | Your Python is newer than the wheels (3.14). Use the CLI as `run_all.py` does, or a 3.13 environment |
| A run failed | Read `openstudio/<variant>/run/eplusout.err` and `run.log` |
| Missing Lesson 00 results | Run `labs\tutorial00\run_all.py`, or let `run_all.py` run `make_bills.py` |
| `git status` shows outputs | Do not commit `openstudio/` or `results/` |

## Next lesson

[Lesson 02 — Modelica and building physics](../tutorial02/README.md) goes the other direction: this same house reduced to one differential equation, with UA and C derived from the walls, window, door, ceiling, attic and slab above, checked against an analytical solution and against this house run free-floating in EnergyPlus. For that run, build_model.py has a third variant, `freefloat`: the house with no heating, cooling, lights or plugs, run for the first N days of January (`build_model.py freefloat <epw> <out_dir> <days>`) with hourly temperatures and window solar gain.

References: [OpenStudio releases](https://github.com/NatLabRockies/OpenStudio/releases), [openstudio-mcp](https://github.com/NatLabRockies/openstudio-mcp), [EnergyPlus documentation](https://bigladdersoftware.com/epx/docs/).
