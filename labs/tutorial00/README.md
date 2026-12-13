# Lesson 0 — EnergyPlus does the heat balance

[Course home](../../README.md) | [Next: Lesson 1](../tutorial01/README.md)

![The little house used throughout the course](../tutorial01/images/openstudio_app_house.png)

*This lesson starts with the flat-roof box. Lesson 1 adds the roof, window and door. The house is defined once in [labs/house.json](../house.json).*

## What you learn

EnergyPlus does the heat balance every timestep. You do not write ODEs or Modelica room models.

Two different questions, two steps:

1. **Guideline 14 (calibrate the model)** — tune infiltration (ACH) and lighting (W/m²) so the EnergyPlus year matches synthetic monthly bills (NMBE / CV(RMSE)). Winner → `results/best_model.json` for Lesson 01.
2. **Guideline 36–style (tune the controls)** — freeze that calibrated envelope, then grid search + SciPy on zone heating/cooling setpoints to cut site energy while limiting hours outside a comfort band. Results → `results/g36_controls.json`.

| | Guideline 14 | Guideline 36 (this lab’s slice) |
| --- | --- | --- |
| Question | Does the **model** match the meter/bills? | What **control parameters** run the building best? |
| Knobs | ACH, lighting W/m² | Zone heat / cool setpoints (IdealLoads box) |
| Score | Monthly NMBE / CV(RMSE) vs bills | Site energy (kWh-eq) + heavy comfort-hour penalty; candidates with too many uncomfortable hours are rejected |
| Output | `best_model.json` | `g36_controls.json` (also annotated on `best_model.json`) |

This IdealLoads box has no real AHU, so there is no full G36 SAT reset or trim-and-respond here — only the zone dual setpoints the house model supports. Real G36 sequences show up later with CDL.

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

Step 2 is intentionally small (4 grid + ≤8 SciPy EnergyPlus years) so the whole lesson stays in the couple-of-minutes range on a lab PC.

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

| Limit | Monthly | Hourly (not used here) |
| --- | ---: | ---: |
| \|NMBE\| | 5% | 10% |
| CV(RMSE) | 15% | 30% |

NMBE is bills minus model. Passing Guideline 14 does not prove the inputs are “true”; it only says the monthly match is good enough for this exercise.

## Next

[Lesson 1](../tutorial01/README.md) rebuilds the winning box with OpenStudio and adds the attic, window and door.
