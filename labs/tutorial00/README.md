# Lesson 00 — EnergyPlus and ASHRAE Guideline 14 calibration

[Course home](../../README.md) | [Next: Lesson 01](../tutorial01/README.md)

![The little house: a 10 m x 8 m x 3 m box with a gable roof over an attic, a south window and a north door, shown in the OpenStudio Application](../tutorial01/images/openstudio_app_house.png)

*This lesson's building: the 10 m × 8 m × 3 m box at the heart of the little house used throughout the course (Chicago O'Hare TMY3 weather). This lesson models the box alone; Lesson 01 adds the gable roof over an attic, the south window and the north door shown here, and Lessons 02–04 reduce that house to an RC model and control it. The house is defined once in [labs/house.json](../house.json).*

## Learning objectives

Build a one-zone EnergyPlus model, run it for a year, and compare it with monthly energy use using ASHRAE Guideline 14. This lesson has no Modelica. Lesson 01 rebuilds this box with the OpenStudio SDK, and Lesson 02 starts the same physics from a single equation in Modelica.

You calibrate two inputs two ways, a 6-run grid search and `scipy.optimize.minimize` (Nelder-Mead, 30 runs), compare their accuracy, run counts and runtime against the Guideline 14 monthly limits, and let the code pick the winner and hand it to Lesson 01 in `results/best_model.json`.

The monthly "utility bills" in this lesson are made-up example bills. They are not real meter data and they are not from a real building.

## Directory checklist — before and after running

~~~text
tutorial00/
  README.md
  energyplus_paths.py
  make_idf.py
  run_energyplus.py
  make_bills.py
  calibrate.py
  calibrate_scipy.py
  run_all.py
~~~

After `run_all.py`, these generated files also exist. Git ignores them.

~~~text
tutorial00/
  energyplus/
    truth/box.idf
    truth/output/eplusout.csv
    ach0.40_lights8/ ...
  results/
    utility_bills.csv
    truth_monthly.csv
    grid.csv
    scorecard.csv
    monthly_comparison.csv
    modeled_vs_bills.png
    scipy_history.csv
    grid_vs_scipy.csv
    grid_vs_scipy.png
    monthly_fuel_comparison.csv
    monthly_fuel_comparison.png
    best_model.json
~~~

## 1. Set up the Windows engineering workstation

Install Git, Python 3.10 or newer, and [EnergyPlus](https://energyplus.net/) 26.1. OpenModelica is not used in this lesson. The original experiments used EnergyPlus 26.1.0 and Python 3.14.

In PowerShell, from the repository root:

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:ENERGYPLUS_DIR = "C:\EnergyPlusV26-1-0"
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $py labs\tutorial00\run_all.py
~~~

Expected final line: `PASS: Lesson 0 complete`. Then run `git status --short`. It should print nothing.

EnergyPlus is located the same way as Lesson 02 (`energyplus_paths.py`):

1. `ENERGYPLUS_DIR`, if set.
2. `energyplus` on `PATH`.
3. A common install folder such as `C:\EnergyPlusV*` (Windows), `/Applications/EnergyPlus-*`, or `/usr/local/EnergyPlus-*`.

The weather file is chosen in this order:

1. `WeatherData/USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw` inside that install, the same file Lessons 01, 02 and 03 use.
2. If that file is missing, the first `*.epw` in `WeatherData` when the names are sorted.

On the run used to write the numbers below, step 1 found the Chicago O'Hare TMY3 file shipped with EnergyPlus 26.1.0.

## 2. The one-zone model

~~~mermaid
flowchart LR
  W["EPW weather"] --> E["EnergyPlus box"]
  E --> K["Monthly kWh"]
  E --> T["Monthly therms"]
  K --> G["Guideline 14"]
  T --> G
  B["Synthetic bills"] --> G
~~~

[make_idf.py](make_idf.py) writes a plain-text IDF. The zone is a 10 m by 8 m by 3 m box (80 m²). Walls are a no-mass layer with RSI 2.0 m²K/W. The roof is RSI 3.5. The floor is 100 mm of concrete and adiabatic. There are no windows.

An ideal-loads system holds 21 °C heating and 24 °C cooling. Heating fuel is natural gas. Cooling fuel is electricity. Lights and a constant 6 W/m² equipment load are also electric. Infiltration is a constant air-change rate (the temperature and wind coefficients are 0).

Two inputs are left free:

| Input | Baseline (starting guess) | Hidden model used only to make the bills |
|---|---:|---:|
| Infiltration | 1.20 ACH | 0.40 ACH |
| Lights | 14 W/m² | 8 W/m² |

~~~powershell
& $py labs\tutorial00\make_idf.py
& $py labs\tutorial00\run_energyplus.py
~~~

`run_energyplus.py` runs the baseline for the weather-file year and prints annual kWh and therms. Joules from the facility meters are converted with 1 kWh = 3.6e6 J and 1 therm = 105,505,585.262 J (100,000 Btu).

## 3. Synthetic bills

~~~powershell
& $py labs\tutorial00\make_bills.py
~~~

`make_bills.py` runs the hidden model, then multiplies each month by `1 + noise`. Noise is normal with standard deviation 0.02, from NumPy's Generator with seed 14. Electricity and gas use independent draws. Negative results would be clipped to zero; with this seed they stay positive.

The script prints `SYNTHETIC example bills, not real utility data.` The CSV is `results/utility_bills.csv`. On this run the hidden model used about 14,407 kWh and 124.7 therms. The noisy bills sum to about 14,412 kWh and 126.5 therms.

## 4. Guideline 14 monthly statistics

ASHRAE Guideline 14-2014, section 4.2.11.3, defines CV(RMSE) and NMBE. For a calibrated simulation it says to compare the simulation (`yhat`) with the utility data (`y`) using `p = 1`. Section 4.3.2.4 says the computer model shall have an NMBE of 5% and a CV(RMSE) of 15% relative to monthly calibration data, and 10% and 30% if hourly calibration data are used. Annex C states the same hourly band as MBE within ±10% and CV(RMSE) within ±30%, and the monthly band as 5% MBE and 15% CV(RMSE). This lesson therefore treats the monthly test as

$$|\mathrm{NMBE}| \le 5\%,\qquad \mathrm{CV(RMSE)} \le 15\%$$

| ASHRAE Guideline 14 calibration data | NMBE limit | CV(RMSE) limit | Used in |
|---|---:|---:|---|
| **Monthly** (12 utility bills) | ±5% | 15% | Lessons 00 and 01: every pass/fail, plot, CSV and `best_model.json` in this course |
| **Hourly** (interval meter or trend data) | ±10% | 30% | Not used here; noted in the plot legends and `best_model.json` for reference |

There is no separate **annual** (yearly) limit. NMBE and CV(RMSE) are defined over the monthly or hourly intervals, so a single annual total cannot be scored with them. NMBE already measures the year-total bias: an NMBE of +2% means the model is about 2% low over the year. Annual totals are still shown for context, for example in the legend of the monthly fuel comparison plot. Each fuel (electricity and gas) is checked on its own, and the model passes only if both fuels pass both tests.

and records the hourly limits, which this lesson does not score, as ±10% and 30%.

With `n` months and `p = 1`:

$$\mathrm{NMBE}=100\times\frac{\sum_{i=1}^{n}(y_i-\hat{y}_i)}{(n-p)\,\bar{y}}$$

$$\mathrm{CV(RMSE)}=100\times\frac{1}{\bar{y}}\sqrt{\frac{\sum_{i=1}^{n}(y_i-\hat{y}_i)^2}{n-p}}$$

`y` is the synthetic bill and `yhat` is the model. A positive NMBE means the model is below the bills. `n = 12`, so the divisor is 11, not 12.

### Worked electricity example (baseline)

From `results/monthly_comparison.csv` on this run, the bills minus baseline electricity sum to -5,716.41 kWh. The mean bill is 1,201.04 kWh.

$$\mathrm{NMBE}=100\times\frac{-5716.41}{11\times 1201.04}=-43.27\%$$

That is outside ±5%. The same file gives CV(RMSE) = 44.84%, outside 15%. Gas is farther off (NMBE -120.38%, CV(RMSE) 167.73%). The baseline fails.

## 5. A small grid search

[calibrate.py](calibrate.py) runs six models: infiltration 0.40, 0.80, and 1.20 ACH, crossed with lights of 8 and 14 W/m². It keeps the pair with the smallest sum of the two CV(RMSE) values.

On this run that pair is 0.40 ACH and 8 W/m², which is the hidden model. What remains is the 2% noise.

| Role | Fuel | NMBE % | CV(RMSE) % | Meets monthly limits |
|---|---|---:|---:|---|
| Baseline (1.20 ACH, 14 W/m²) | Electricity | -43.27 | 44.84 | no |
| Baseline | Gas | -120.38 | 167.73 | no |
| Calibrated (0.40 ACH, 8 W/m²) | Electricity | 0.04 | 2.55 | yes |
| Calibrated | Gas | 1.56 | 4.11 | yes |

The figure `results/modeled_vs_bills.png` shows synthetic bills as bars and the baseline and calibrated models as lines.

Meeting these two percentages does not prove the inputs are the true inputs. Another pair of mistakes can land inside the same band, especially with only 12 points. The limits also say nothing about comfort, peak demand, or whether a control sequence is right. They only say the monthly fuel totals are close. Lesson 01 rebuilds this calibrated box in OpenStudio and adds a roof, a window and a door. Lesson 02 goes the other direction: one differential equation, checked against an analytical solution, before any calibration.

## Engineering deep dive — from calibration to performance contracting

ACH means air changes per hour. The 240 m³ box at 0.40 ACH exchanges 96 m³/h (0.0267 m³/s). At an illustrative air density of 1.2 kg/m³ and specific heat of 1005 J/(kg K), infiltration contributes about 32 W/K to heat loss. At 1.20 ACH this rises to about 96 W/K. These are sensible-load estimates, not complete EnergyPlus calculations.

Lighting at 8 W/m² over 80 m² draws 640 W; at 14 W/m² it draws 1120 W. The difference is 480 W, or 4204.8 kWh over 8760 hours if continuously on. Lighting also changes internal heat gains, so reducing lighting can increase heating and decrease cooling.

The grid search tests six combinations, scoring each fuel separately. Its objective is the sum of the two CV(RMSE) percentages, not the Guideline 14 pass/fail test itself. A successful fit is assessed separately using both NMBE and CV(RMSE) for each fuel. The synthetic truth is deliberately on the grid, making this a reproducible introductory exercise, not a blind field calibration.

For an ESCO project, calibration is only one step. Establish a baseline using actual bills, billing dates, corresponding weather, operating schedules and documented equipment; develop energy conservation measures (ECMs); simulate changes under comparable conditions; apply tariffs and quantify uncertainty; then develop a measurement and verification plan. Monthly energy agreement does not establish peak-demand savings, demand flexibility, equipment sizing or guaranteed savings. Those require additional evidence. Ideal loads here are not a detailed model of actual HVAC equipment efficiency.

### Exercises

- Calculate infiltration heat loss at a 20 K temperature difference for both ACH values.
- Inspect grid.csv and explain why lighting and infiltration affect both fuels.
- Remove the hidden parameter pair from the grid in a scratch copy and see whether another pair meets the limits.
- Explain why a TMY weather file and synthetic bills cannot validate savings at a real building.

## 6. SciPy `minimize` as a second calibration method

[calibrate_scipy.py](calibrate_scipy.py) keeps the same building, bills, and objective (electricity CV(RMSE) + gas CV(RMSE)) and replaces the nested grid loops with `scipy.optimize.minimize`. It starts at the baseline (1.20 ACH, 14 W/m²), scales both parameters to [0, 1], and uses **Nelder-Mead** with a starting simplex of (1.20, 14), (0.40, 14) and (1.20, 8), capped at 30 EnergyPlus runs (`maxfev=30`). Each trial is one annual EnergyPlus simulation, scored with the Guideline 14 monthly limits.

### Grid search vs SciPy Nelder-Mead: results

Reference run on the Windows workstation (EnergyPlus 26.1, Chicago O'Hare TMY3, synthetic bills). Runtimes vary by machine; run counts and metrics are deterministic.

| Method | EnergyPlus runs | Time (s) | ACH | W/m² | Elec NMBE % | Elec CV(RMSE) % | Gas NMBE % | Gas CV(RMSE) % | Score (sum of CVs) | First GL14 pass | GL14 monthly | Winner |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| Baseline | 1 | n/a | 1.200 | 14.00 | -43.27 | 44.84 | -120.38 | 167.73 | 212.57 | - | fail | |
| Grid Search (best) | 6 | about 21 | 0.400 | 8.00 | 0.04 | 2.55 | 1.56 | 4.11 | 6.66 | run 1 | pass | **yes** |
| SciPy Nelder-Mead (best) | 30 | about 95 | 0.397 | 7.76 | 1.93 | 3.34 | 0.21 | 3.48 | 6.82 | run 20 | pass | |

What the numbers say:

- **Both methods pass** Guideline 14 monthly on both fuels (|NMBE| <= 5%, CV(RMSE) <= 15%).
- **Grid search wins here**, with a score of 6.66 against 6.82, because the hidden truth (0.40 ACH, 8 W/m²) was placed on a grid point on purpose. Its first grid case is already the truth.
- **SciPy found an off-grid answer** (0.397 ACH, 7.76 W/m²) without being told where to look. It has a lower gas NMBE (+0.21% vs +1.56%) but a higher electricity NMBE (+1.93% vs +0.04%). It first reached the Guideline 14 region on run 20 and kept refining until its 30-run budget ran out. In a real building the true values are not on any grid, so this is the method that scales to more parameters.
- **Cost:** about 3 to 3.5 seconds per EnergyPlus run on the reference machine. A grid with 3 values per parameter costs 3^k runs for k parameters (729 runs for 6 parameters); Nelder-Mead grows much more slowly.
- `success=False` with "Maximum number of function evaluations has been exceeded" is expected: the budget, not SciPy's tolerance, stops the search. Acceptance is the Guideline 14 check on the best trial, not the optimizer's `success` flag.

### Why Nelder-Mead beat Powell

Powell was tried first. Lighting adds electricity and internal heat (so less gas), while infiltration adds heating gas, so a little too much of one can be traded against a little too little of the other. The error surface is a long diagonal valley, and the two inputs have very different ranges (about 0.1 to 2 ACH and 4 to 20 W/m²). Powell searches along one direction at a time and kept zig-zagging across that valley; even with both inputs scaled to [0, 1] it stalled on a ridge near 0.6 ACH, 12 W/m² and had not reached Guideline 14 after 40 runs. Nelder-Mead moves a triangle (simplex) of three points that can stretch and turn along the diagonal, so it walked down the valley and passed Guideline 14 on run 20.

### Outputs

- `results/scipy_history.csv`: every SciPy trial (ACH, W/m², NMBE and CV(RMSE) per fuel, score, `meets_gl14_monthly`).
- `results/grid_vs_scipy.csv`: one row per method with `runs`, `runtime_s`, `s_per_run`, best inputs, NMBE and CV(RMSE) per fuel, `total_score`, `gl14_monthly_nmbe_limit_pct` (5), `gl14_monthly_cvrmse_limit_pct` (15), per-fuel and overall pass/fail, `first_gl14_pass_run` and `winner`.
- `results/grid_vs_scipy.png`: four panels. (a) The parameter space with the 6 grid points, the 30 SciPy trials, the start, the hidden truth, both bests and the winner, with a zoom on the calibrated corner. (b) Convergence: best score so far vs EnergyPlus run number, with the first Guideline 14 pass marked. (c) CV(RMSE) and (d) |NMBE| per fuel for each method, with the monthly limit lines (hourly limits in the legend). The title gives the run counts, runtimes and the winner.
- `results/monthly_fuel_comparison.csv` and `.png`: monthly electricity and gas for the bills, baseline, grid best and SciPy best. The legend gives each method's run count and inputs and marks the winner; the box on each panel lists NMBE, CV(RMSE) and pass/fail against the monthly limits.
- `results/best_model.json`: the winning calibrated model.

### Programmatic hand-off: `best_model.json`

The winner is chosen in code, not by hand: **Guideline 14 monthly pass first, then the lowest combined CV(RMSE)**. It is written to `results/best_model.json` (trimmed):

~~~json
{
  "method": "Grid Search",
  "infiltration_ach": 0.4,
  "lighting_w_per_m2": 8.0,
  "elec_nmbe_pct": 0.04, "elec_cvrmse_pct": 2.55,
  "gas_nmbe_pct": 1.56, "gas_cvrmse_pct": 4.11,
  "total_cvrmse_score": 6.66,
  "gl14_pass": true,
  "gl14_basis": "monthly",
  "gl14_monthly_nmbe_limit_pct": 5.0, "gl14_monthly_cvrmse_limit_pct": 15.0,
  "gl14_hourly_nmbe_limit_pct": 10.0, "gl14_hourly_cvrmse_limit_pct": 30.0,
  "n_runs": 6,
  "elapsed_s": 21.4,
  "selection_rule": "Guideline 14 monthly pass first, then lowest elec CV(RMSE) + gas CV(RMSE)",
  "scipy_method": "Nelder-Mead",
  "candidates": [
    {"method": "Grid Search", "n_runs": 6, "total_cvrmse_score": 6.66, "gl14_pass": true, "first_gl14_pass_run": 1},
    {"method": "SciPy Nelder-Mead", "n_runs": 30, "total_cvrmse_score": 6.82, "gl14_pass": true, "first_gl14_pass_run": 20}
  ]
}
~~~

The chain through the course:

1. **Lesson 00** runs the grid search and SciPy and writes the winner to `best_model.json`.
2. **Lesson 01** `build_model.py` reads it and builds the OpenStudio box and house with the winning ACH and lighting. It prints `Loaded winning Tutorial 0 model (Grid Search, 6 runs): 0.400 ACH, 8.00 W/m2, GL14 pass=True`, and `compare.py` records the source in `summary.csv` and in the plot title.
3. **Lessons 02 and 03** build their free-floating house with the same `build_model.py`, so they inherit the winning infiltration too.
4. If `best_model.json` is missing, every lesson falls back to `labs/house.json` (0.40 ACH, 8 W/m²).

Any later script can do the same:

~~~python
import json
from pathlib import Path
best = json.loads(Path("labs/tutorial00/results/best_model.json").read_text())
ach, lights = best["infiltration_ach"], best["lighting_w_per_m2"]
~~~

### Choosing a SciPy `minimize` solver for HVAC energy simulations

EnergyPlus is a black box: each call is a full simulation, and the optimizer never sees equations or derivatives. If you do not pass `method`, SciPy picks BFGS, L-BFGS-B or SLSQP (depending on bounds and constraints). All three are gradient-based, which is the wrong default for EnergyPlus.

**Best picks (derivative-free, bounded)**

| Solver | Use it when |
|---|---|
| `Nelder-Mead` | Best default for 2-6 coupled HVAC parameters (used here). Give it a sensible `initial_simplex`, bounds and a `maxfev` budget. |
| `Powell` | Good for loosely coupled parameters. On coupled diagonal valleys like this one it can stall, even with inputs scaled to [0, 1]. |
| `COBYQA` / `COBYLA` | Derivative-free and supports bounds plus inequality constraints (for example, a minimum ventilation or capacity limit). COBYQA is the newer successor to COBYLA. |

**Use with caution (finite-difference gradients):** `L-BFGS-B`, `SLSQP`, `BFGS`, `CG`, `TNC`. Their default finite-difference step (about `1e-8`) is far smaller than EnergyPlus solver tolerance and thermostat deadband noise, so the estimated gradient is mostly noise. If you use one, pass a coarse `eps` (for example 0.02) on normalized [0, 1] inputs.

**Skip for black-box EnergyPlus:** `Newton-CG`, `dogleg`, `trust-ncg`, `trust-exact`, `trust-krylov`, `trust-constr`. They need an analytical Jacobian (`jac`) and often a Hessian (`hess`), which a simulation does not provide.

Optimizer convergence and Guideline 14 acceptance are different things. Always score the best simulated trial with NMBE and CV(RMSE) for each fuel.

## 7. One-command run

~~~powershell
& $py labs\tutorial00\run_all.py
~~~

The runner calls `make_bills.py`, then `calibrate.py` (grid search), then `calibrate_scipy.py` (SciPy `minimize`, the comparison and `best_model.json`). It checks that `best_model.json` exists and passes Guideline 14, prints the winning model, and ends with `PASS: Lesson 0 complete` in about 2 minutes on the reference machine.

## Troubleshooting

| Symptom | Check |
|---|---|
| EnergyPlus not found | Set `ENERGYPLUS_DIR` to the install folder |
| No EPW | Confirm `WeatherData` inside that folder |
| EnergyPlus failed | Read `energyplus/<case>/output/eplusout.err` |
| Missing bills | Run `make_bills.py` before `calibrate.py` |
| `git status` shows results | Do not commit `energyplus/` or `results/` |
| SciPy prints `success=False` | Expected: the 30-run budget stopped it. Check the GL14 pass on the best trial instead |
| Lesson 01 uses unexpected inputs | Rerun Lesson 00, or delete `results/best_model.json` to fall back to `house.json` |

## Next lesson

[Lesson 01 — OpenStudio model building on Lesson 00](../tutorial01/README.md) rebuilds this box with the OpenStudio SDK, checks that it gives the same answer, then adds a gable roof over an attic, a window and a door.

Reference: ASHRAE Guideline 14-2014, *Measurement of Energy, Demand, and Water Savings*, sections 4.2.11.3, 4.3.2.4, and Annex C. [EnergyPlus documentation](https://bigladdersoftware.com/epx/docs/).
