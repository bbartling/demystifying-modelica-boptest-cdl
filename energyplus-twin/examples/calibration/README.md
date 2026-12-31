# Offline billing calibration

This starter fits physical parameters against billing intervals. Keep actual bills and site models outside the repository. `synthetic_bills.csv` contains the synthetic Lesson 0 bill values from `data/guideline14.json`, assigned to 2025 for this example. The bundled house was previously calibrated on all 12 bills. The split demonstrates the workflow retrospectively and cannot establish independent validation.

## A complete plan for two fuels

[`billing_plan.py`](billing_plan.py) goes through all steps for a made building with gas heating: which numbers bills can decide, what stays fixed and why, a fit from three starts, a second year that was not used, and a pair of numbers that look alike in a bill. [RESULTS.md](RESULTS.md) has the outcome. It takes a few minutes and ends with a candidate file. It publishes nothing. [Tutorial 0](../../../demystifying-modelica-boptest-cdl/labs/tutorial00/README.md) introduces the same fit for one fuel and one year.

## Input and API

CSV columns are `start,end,fuel,kwh,split`. Dates use YYYY-MM-DD, with an exclusive end. Fuel is `electricity` or `gas`, and split is `train` or `validation`. Supply finite nonnegative kWh, with gas converted to kWh on a consistent heating-value basis. Zero-use months are valid. Each fuel must have a positive mean training bill for normalization. Intervals must not overlap within a fuel. Each included fuel needs both splits, and all validation intervals must follow all training intervals. The program rejects missing periods in simulator output. Gaps between bills are allowed.

Import `read_bills` and `fit` from `calibration_fit.py`. Supply `simulate(params)` returning a mapping from exact `(start, end, fuel)` strings to simulated kWh. It must run your physical model over the actual dates and aggregate its meter data to the requested intervals. Select parameters with `{name: (initial, lower, upper)}`. For example, `fit(bills, simulate, {"ach": (0.4, 0.1, 1.5)}, prior_weight=0.01)`. The bounded SciPy optimizer uses training bills only. Its loss averages squared errors normalized by each fuel's mean training bill, then averages across fuels. The optional prior penalizes squared displacement from initial values scaled by parameter ranges.

The report gives MAE, NMBE and CVRMSE for each fuel and split. Error is measured minus simulated. NMBE and CVRMSE use n-p in the denominator and mean measured kWh for normalization. Training p is the number of fitted parameters, including for each fuel, and validation p is zero. Normalized metrics are null for nonpositive degrees of freedom or zero mean measured use. Sparse flags fewer than 12 intervals or n-p <= 1. These metrics alone cannot establish that parameters are identifiable.

## Local EnergyPlus example

Install SciPy and EnergyPlus 26.1. Use the bundled house with matching Chicago EPW. Run from a writable directory, supplying paths appropriate to your installation.

```powershell
python energyplus-twin/examples/calibration/house_monthly.py energyplus-twin/examples/calibration/synthetic_bills.csv --energyplus C:/EnergyPlusV26-1-0/energyplus.exe --weather C:/EnergyPlusV26-1-0/WeatherData/USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw
```

Use `--parameter ach --parameter plugs_w_m2` to choose parameters, and `--prior-weight 0.01` for optional regularization. Default parameters are infiltration and lighting density. Bounded Nelder-Mead uses unit-scaled parameters and a 10% initial simplex. Set `--max-evaluations` to limit optimizer calls. One additional simulation computes the final report. Each evaluation runs a fresh annual EnergyPlus simulation in a temporary workspace directory. This can take minutes. Check the success flag before using a fit. The example supports one year of calendar-month electricity intervals only. It labels typical-year weather months with the bill dates, so it cannot reproduce actual weather or leap-day consumption. For actual bills, use a matching historical weather file, explicit calendar and interval aggregation in a site-specific simulator. The example does not fit gas or write to a building controller.
