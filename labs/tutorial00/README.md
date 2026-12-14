# Lesson 0 — EnergyPlus does the heat balance

[Course home](../../README.md) | [Next: Lesson 1](../tutorial01/README.md)

EnergyPlus models a flat-roof box. Try two separate experiments.

1. **Calibrate the model.** Change infiltration (air changes per hour) and lighting (W/m²). Compare monthly electricity and gas to noisy synthetic bills. The grid includes the exact inputs used to create the bills, 0.40 ACH and 8 W/m². This makes it a reproducible practice problem.
2. **Try controls.** Freeze those inputs. Test constant heating and cooling setpoints with EnergyPlus's own IdealLoads thermostat. Rank feasible trials by site energy in kWh-equivalent plus 500 kWh-equivalent per hour outside 20–26°C. Reject trials over 24 such hours.

~~~powershell
$env:ENERGYPLUS_DIR = "C:\EnergyPlusV26-1-0"
.\.venv\Scripts\python.exe labs\tutorial00\run_all.py
~~~

## How to read the results

- `results/best_model.json` records the monthly Guideline 14-style screen for **each fuel**. Absolute normalized mean bias must be at most 5% and CV(RMSE) at most 15%. Positive bias means the model ran low. Both use 12 months and the exercise's p = 1 convention.
- `results/g36_controls.csv` contains the trials. `results/g36_controls.json` contains the selection. Compare it to the 21/24°C trial. A search that exhausts its budget can find a feasible pair without finding an optimum.
- In the reference run, 21.125/25.5°C gave zero **hourly mean air temperatures** outside the range. This says nothing about short swings or humidity. Lesson 2 changes the building, the controller and the sampling interval.

Monthly agreement alone cannot identify the true inputs, prove savings or validate operation minute by minute. This is a setpoint exercise inspired by Guideline 36. The box has no VAV or central plant sequence.
