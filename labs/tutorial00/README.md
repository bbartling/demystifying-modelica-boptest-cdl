# Lesson 0 — EnergyPlus does the heat balance

[Course home](../../README.md) | [Next: Lesson 1](../tutorial01/README.md)

![The little house used throughout the course](../tutorial01/images/openstudio_app_house.png)

## Purpose

**Calibrate the model:** tune a one-zone EnergyPlus box against synthetic monthly bills (ASHRAE Guideline 14), then run a small Guideline 36–style setpoint search on that calibrated envelope. EnergyPlus owns all physics; you only tune ACH, lighting, and zone setpoints.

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
| Grid search (best of 6) | 6 | ~2 min | 0.40 | 8.00 | 6.66 | yes | **\*** |
| SciPy Nelder-Mead (best trial) | 30 | ~8 min | 0.397 | 7.76 | 6.82 | yes | |

Selection rule: monthly Guideline 14 pass on **both** fuels first, then lowest combined CV(RMSE). On this reference machine the grid winner is written to `results/best_model.json`.

Charts: `results/grid_vs_scipy.png`, `results/monthly_fuel_comparison.png`. Table: `results/grid_vs_scipy.csv`.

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

Lesson 1 — OpenStudio (`labs/tutorial01/README.md`).