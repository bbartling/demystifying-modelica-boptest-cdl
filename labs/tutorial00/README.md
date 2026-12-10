# Lesson 00 — EnergyPlus and ASHRAE Guideline 14 calibration

[Course home](../../README.md) | [Next: Lesson 01](../tutorial01/README.md)

![The little house: a 10 m x 8 m x 3 m box with a gable roof over an attic, a south window and a north door, shown in the OpenStudio Application](../tutorial01/images/openstudio_app_house.png)

*This lesson's building: the 10 m × 8 m × 3 m box at the heart of the little house used throughout the course (Chicago O'Hare TMY3 weather). This lesson models the box alone; Lesson 01 adds the gable roof over an attic, the south window and the north door shown here, and Lessons 02–04 reduce that house to an RC model and control it. The house is defined once in [labs/house.json](../house.json).*

## Learning objectives

Build a one-zone EnergyPlus model, run it for a year, and compare it with monthly energy use using ASHRAE Guideline 14. This lesson has no Modelica. Lesson 01 rebuilds this box with the OpenStudio SDK, and Lesson 02 starts the same physics from a single equation in Modelica.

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

## 6. One-command run

~~~powershell
& $py labs\tutorial00\run_all.py
~~~

The runner calls `make_bills.py` and then `calibrate.py`. It ends with `PASS: Lesson 0 complete`.

## Troubleshooting

| Symptom | Check |
|---|---|
| EnergyPlus not found | Set `ENERGYPLUS_DIR` to the install folder |
| No EPW | Confirm `WeatherData` inside that folder |
| EnergyPlus failed | Read `energyplus/<case>/output/eplusout.err` |
| Missing bills | Run `make_bills.py` before `calibrate.py` |
| `git status` shows results | Do not commit `energyplus/` or `results/` |

## Next lesson

[Lesson 01 — OpenStudio model building on Lesson 00](../tutorial01/README.md) rebuilds this box with the OpenStudio SDK, checks that it gives the same answer, then adds a gable roof over an attic, a window and a door.

Reference: ASHRAE Guideline 14-2014, *Measurement of Energy, Demand, and Water Savings*, sections 4.2.11.3, 4.3.2.4, and Annex C. [EnergyPlus documentation](https://bigladdersoftware.com/epx/docs/).
