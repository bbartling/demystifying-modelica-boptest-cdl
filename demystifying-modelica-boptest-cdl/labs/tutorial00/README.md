# Lesson 0 — EnergyPlus does the heat balance

For the next step, see [field calibration and heat balance choices](../../../energyplus-twin/CALIBRATION.md) and the [offline meter-interval fitter](../../../energyplus-twin/examples/calibration/README.md). This lesson retains its original two-parameter synthetic comparison.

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

A real job starts with a plan: which numbers can twelve bills decide at all, and what stays fixed? The [plan for two fuels](../../../energyplus-twin/examples/calibration/RESULTS.md) shows that for a made building, with a second year that the fit did not see.

## Grid search vs SciPy (`calibrate_scipy.py`)

Same synthetic bills, same monthly Guideline 14 limits. The grid tries six fixed ACH/lighting pairs; SciPy `Nelder-Mead` starts at the baseline and explores until its evaluation budget.

**Reference run (Windows lab, EnergyPlus 26.1):**

| Method | Runs | Wall time | Best ACH | Best W/m² | Elec CV(RMSE) | GL14 pass | Winner |
| --- | ---: | --- | ---: | ---: | ---: | --- | --- |
| Baseline (not calibrated) | 1 | | 1.20 | 14.0 | 60.52 | no | |
| Grid search (best of 6) | 6 | ~35 s | 0.40 | 8.00 | 2.79 | yes | |
| SciPy Nelder-Mead (best trial) | 30 | ~156 s | 0.389 | 8.05 | 2.76 | yes | **\*** |

Run on 2026-12-23. NMBE was -0.20% for the grid and +0.07% for SciPy.

Selection rule: a monthly Guideline 14 pass on electricity first (the house is all-electric), then the lowest CV(RMSE). SciPy wins here by 0.03 points, which is too small to matter: it needed five times as many runs to find almost the same model. `results/best_model.json` holds the winner, here the SciPy fit, and Lesson 1 reads it.

Charts (regenerated under `results/` on each run; tracked copies for GitHub):

![Modeled vs synthetic monthly bills after calibration](images/modeled_vs_bills.png)

*Best grid-search model vs the synthetic electricity bills used as targets.*

![Grid search vs SciPy — monthly electricity CV(RMSE)](images/grid_vs_scipy.png)

*Same Guideline 14 gate: both methods pass, and SciPy is ahead by a hair on the reference machine.*

![Monthly electricity comparison for the SciPy best trial](images/monthly_fuel_comparison.png)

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
