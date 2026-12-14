# Lesson 0 — EnergyPlus does the heat balance

[Course home](../../README.md) | [Next: Lesson 1](../tutorial01/README.md)

![The little house used throughout the course](../tutorial01/images/openstudio_app_house.png)

*This lesson starts with the flat-roof box. Lesson 1 adds the roof, window and door. The house is defined once in [labs/house.json](../house.json).*

## Purpose

EnergyPlus solves the building heat balance every timestep. You tune inputs and read meters — you do not write room ODEs or Modelica physics here. Step 1 calibrates infiltration and lighting against synthetic monthly bills (ASHRAE Guideline 14). Step 2 freezes that envelope and searches zone heating/cooling setpoints for lower site energy with a simple comfort-hour penalty.

## What you learn

Two different questions, two steps:

1. **Guideline 14 (calibrate the model)** — tune infiltration (ACH) and lighting (W/m²) so the EnergyPlus year matches synthetic monthly bills (NMBE / CV(RMSE)). Winner → `results/best_model.json` for Lesson 1.
2. **Guideline 36–style (tune the controls)** — freeze that calibrated envelope, then grid search + SciPy on zone heating/cooling setpoints to cut site energy while limiting hours outside a comfort band. Results → `results/g36_controls.json`.

| | Guideline 14 | Guideline 36 (this lab’s slice) |
| --- | --- | --- |
| Question | Does the **model** match the meter/bills? | What **control parameters** run the building best? |
| Knobs | ACH, lighting W/m² | Zone heat / cool setpoints (IdealLoads box) |
| Score | Monthly NMBE / CV(RMSE) vs bills | Site energy (kWh-eq) + comfort-hour penalty |
| Output | `best_model.json` | `g36_controls.json` |

`calibrate_scipy.py` prints a **grid vs SciPy** scorecard (runs, wall time, accuracy, monthly fuel charts in `results/grid_vs_scipy.png` and `results/monthly_fuel_comparison.png`).

## What EnergyPlus does under the hood (high level only)

Each timestep, EnergyPlus updates weather and internal loads, balances heat for each zone and surface (conduction, convection, radiation, solar, infiltration, HVAC), advances zone air temperature, and reports meters. You change inputs; EnergyPlus owns the balance.

## Prerequisites

- Python 3.10+ with repo `requirements.txt`
- EnergyPlus 26.1 (or set `ENERGYPLUS_DIR` to your install folder)
- Chicago EPW named in `house.json` (ships under `WeatherData` in the EnergyPlus install)

On Windows, PowerShell may show red `NativeCommandError` text when EnergyPlus writes progress to stderr even on success; the lesson uses exit codes and CSV output, not console color.

## Run it

~~~powershell
$env:ENERGYPLUS_DIR = "C:\EnergyPlusV26-1-0"
.\.venv\Scripts\python.exe labs\tutorial00\run_all.py
~~~

~~~bash
export ENERGYPLUS_DIR=/path/to/EnergyPlus-26-1
python labs/tutorial00/run_all.py
~~~

Set `LESSON00_VERBOSE_EP=1` to print the full EnergyPlus command line again.

**Expected final line:** `PASS: Lesson 0 complete`. Then `git status --short` should print nothing under `labs/tutorial00/results/`.

## Files

| File | Role |
| --- | --- |
| `make_idf.py` | Writes the one-zone IDF (optional setpoint / IdealLoads SAT knobs) |
| `make_bills.py` | Hidden “truth” year + noise → synthetic bills |
| `calibrate.py` | Baseline + 6-run grid search (G14) |
| `calibrate_scipy.py` | Nelder-Mead vs grid; writes `best_model.json` (G14) |
| `calibrate_g36.py` | Grid + SciPy on setpoints; writes `g36_controls.json` |
| `run_all.py` | G14 steps then G36 step |

## Guideline 14 (monthly)

| Limit | Monthly | Hourly (not scored in this lesson) |
| --- | ---: | ---: |
| \|NMBE\| | 5% | 10% |
| CV(RMSE) | 15% | 30% |

NMBE is bills minus model. Passing Guideline 14 does not prove the inputs are “true”; it only says the monthly match is good enough for this exercise. The scorecard uses the exercise’s **p = 1** convention for CV(RMSE).

## Next

[Lesson 1](../tutorial01/README.md) rebuilds the winning box with OpenStudio and adds the attic, window and door.