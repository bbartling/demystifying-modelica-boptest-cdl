# Lesson 0 — EnergyPlus does the heat balance

[Course home](../../README.md) | [Next: Lesson 1](../tutorial01/README.md)

![The little house used throughout the course](../tutorial01/images/openstudio_app_house.png)

## Purpose

Calibrate the model by fitting a one-zone EnergyPlus box to synthetic monthly bills. Try different air leakage and lighting levels, then test pairs of constant heating and cooling setpoints. EnergyPlus calculates the temperatures and meter readings.

The grid includes the values used to create the bills. Passing the monthly Guideline 14 checks here shows how to compare simulated and target data. It does not validate a real building. The setpoint search is a separate exercise with a limited budget. The filename `g36_controls.json` is historical. This exercise does not implement Guideline 36.

## Prerequisites

- Python 3.10+ and `requirements.txt`
- EnergyPlus 26.1 (`ENERGYPLUS_DIR`) with Chicago EPW in `WeatherData` (name from `labs/house.json`)

## Run

~~~powershell
$env:ENERGYPLUS_DIR = "C:\EnergyPlusV26-1-0"
.\.venv\Scripts\python.exe labs\tutorial00\run_all.py
~~~

~~~bash
export ENERGYPLUS_DIR=/path/to/EnergyPlus-26-1
python labs/tutorial00/run_all.py
~~~

Set `LESSON00_VERBOSE_EP=1` to print the full EnergyPlus command and weather path. Quiet mode keeps the Guideline 14 scorecard readable (no `Weather file:` line after each run).

**Expected:** final line `PASS: Lesson 0 complete`.

## Grid search vs SciPy (`calibrate_scipy.py`)

Same synthetic bills, same monthly Guideline 14 limits. The grid tries six fixed ACH/lighting pairs; SciPy `Nelder-Mead` starts at the baseline and explores until its evaluation budget.

**Reference run (Windows lab, EnergyPlus 26.1):**

| Method | Runs | Wall time | Best ACH | Best W/m² | Elec CV(RMSE) + gas CV(RMSE) | GL14 pass | Winner |
| --- | ---: | --- | ---: | ---: | ---: | --- | --- |
| Grid search (best of 6) | 6 | ~24 s | 0.40 | 8.00 | 6.66 | yes | **\*** |
| SciPy Nelder-Mead (best trial) | 30 | ~87 s | 0.397 | 7.76 | 6.82 | yes | |

Selection rule: monthly Guideline 14 pass on **both** fuels first, then lowest combined CV(RMSE). On this reference machine the grid winner is written to `results/best_model.json`.

Charts (regenerated under `results/` on each run; tracked copies for GitHub):

![Modeled vs synthetic monthly bills after calibration](images/modeled_vs_bills.png)

*Best grid-search model vs the synthetic electricity and gas bills used as targets.*

![Grid search vs SciPy — monthly CV(RMSE) by fuel](images/grid_vs_scipy.png)

*Same Guideline 14 gate: both methods pass; the grid winner has slightly lower combined CV(RMSE) on the reference machine.*

![Monthly fuel comparison for the SciPy best trial](images/monthly_fuel_comparison.png)

Table: `results/grid_vs_scipy.csv`.

## Guideline 14 limits

| Metric | Monthly (this lesson) | Hourly (not scored here) |
| --- | ---: | ---: |
| \|NMBE\| | 5% | 10% |
| CV(RMSE) | 15% | 30% |

CV(RMSE) uses the exercise **p = 1** convention. Positive NMBE means the model ran lower than the bills.

## What EnergyPlus does (high level)

Each timestep it updates weather and schedules, balances heat for zones and surfaces (conduction, convection, radiation, solar, infiltration, HVAC), advances zone air temperature, and reports meters. You do not write ODEs or Modelica room models in this course.

## Files

| File | Role |
| --- | --- |
| `make_idf.py` | One-zone IDF |
| `make_bills.py` | Synthetic monthly bills |
| `calibrate.py` | Six-point grid (G14) |
| `calibrate_scipy.py` | SciPy vs grid comparison |
| `calibrate_g36.py` | Setpoint search → `g36_controls.json` |
| `run_all.py` | Runs the chain |

## Next

[Lesson 1 — OpenStudio](../tutorial01/README.md)