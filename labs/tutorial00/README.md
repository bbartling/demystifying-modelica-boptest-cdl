# Lesson 0 — EnergyPlus does the heat balance

[Course home](../../README.md) | [Next: Lesson 1](../tutorial01/README.md)

![The little house used throughout the course](../tutorial01/images/openstudio_app_house.png)

*This lesson starts with the flat-roof box. Lesson 1 adds the roof, window and door. The house is defined once in [labs/house.json](../house.json).*

## What you learn

EnergyPlus does the heat balance every timestep. You do not write ODEs or Modelica room models.

You:

1. Build a one-zone EnergyPlus box from `labs/house.json`
2. Make synthetic monthly “bills” (example data, not a real meter)
3. Tune two common inputs — infiltration (ACH) and lighting (W/m²) — with a grid search and SciPy `optimize.minimize` (Nelder-Mead)
4. Score both against ASHRAE Guideline 14 monthly limits and save the winner to `results/best_model.json`

Those two knobs are the same kind of dials you use when you calibrate or commission an energy model (setpoints, schedules, infiltration, internal loads, sizing). Later lessons keep this winner when they build the OpenStudio house.

## What EnergyPlus does under the hood (high level only)

Each timestep, EnergyPlus:

- Updates weather and scheduled loads
- Balances heat for each zone and surface (conduction, convection, radiation, solar, infiltration, HVAC)
- Advances zone air temperature and reports meters

You change inputs. EnergyPlus owns the balance. That is all this course needs from the physics side.

## Run it

~~~powershell
$env:ENERGYPLUS_DIR = "C:\EnergyPlusV26-1-0"
.\.venv\Scripts\python.exe labs\tutorial00\run_all.py
~~~

Expected final line: `PASS: Lesson 0 complete`. Then `git status --short` should print nothing.

## Files

| File | Role |
| --- | --- |
| `make_idf.py` | Writes the one-zone IDF |
| `make_bills.py` | Hidden “truth” year + noise → synthetic bills |
| `calibrate.py` | Baseline + 6-run grid search |
| `calibrate_scipy.py` | Nelder-Mead vs grid; writes `best_model.json` |
| `run_all.py` | Runs the three steps in order |

## Guideline 14 (monthly)

| Limit | Monthly | Hourly (not used here) |
| --- | ---: | ---: |
| \|NMBE\| | 5% | 10% |
| CV(RMSE) | 15% | 30% |

NMBE is bills minus model. Passing Guideline 14 does not prove the inputs are “true”; it only says the monthly match is good enough for this exercise.

## Next

[Lesson 1](../tutorial01/README.md) rebuilds the winning box with OpenStudio and adds the attic, window and door.
