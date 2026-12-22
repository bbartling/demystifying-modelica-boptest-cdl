# Lesson 1 — Build the house with OpenStudio

[Course home](../../README.md) | [Previous: Lesson 0](../tutorial00/README.md) | [Next: Lesson 2](../tutorial02/README.md)

![OpenStudio Application view of the house](images/openstudio_app_house.png)

*The house adds an attic, window and door to the box in [house.json](../house.json).*

## What you learn

OpenStudio is the middle layer: you edit the model in the SDK (or Application), OpenStudio writes an IDF, EnergyPlus runs the heat balance.

This lesson:

1. Reads Lesson 0’s `best_model.json` when present (ACH and lights)
2. Builds the flat-roof box and the full house (gable roof, attic, south window, north door)
3. Checks that the OpenStudio box matches a plain EnergyPlus IDF at the same inputs

The check compares **annual electricity for the box** within 2%. Both models use the original 21/24°C schedules and an all-electric packaged terminal heat pump (no natural gas). The detailed house inherits the fitted infiltration and lighting when available. It has different heat losses and gains, so its results can differ even with the same settings.

![Monthly electricity — OpenStudio box vs EnergyPlus reference IDF](images/monthly_comparison.png)

*Same tuned infiltration and lighting from Lesson 0; monthly shapes should line up within the lesson tolerances.*

## Read the months, not only the year

`compare.py` also writes `results/monthly_residuals.csv`: model minus bill for each month. In our run with the Lesson 0 fit:

| Model | Annual difference | Lowest month | Highest month |
| --- | ---: | ---: | ---: |
| Flat-roof box | −0.1% | November −5.5% | April +6.1% |
| Detailed house | +1.6% | November −4.4% | April +8.9% |

The box matches the year almost exactly because high and low months cancel. An annual match alone does not show that heating, cooling and base load are each right.

The bills are synthetic: Lesson 0 made them with EnergyPlus. This is a check of the method and of two model files against each other. It is not a calibration to a real house.

EnergyPlus accounts for heat through surfaces, sunlight, air exchange, internal gains and HVAC. [Lesson 2](../tutorial02/README.md) keeps that calculation in EnergyPlus and changes who calls for heating and cooling.

## Prerequisites

- Lesson 0 `best_model.json` (runner can invoke `make_bills.py` if missing)
- OpenStudio SDK 3.11 (`OPENSTUDIO_DIR`) with bundled EnergyPlus for compares
- EnergyPlus 26.1 for the reference IDF path (`ENERGYPLUS_DIR`)

## Run it

~~~powershell
$env:OPENSTUDIO_DIR = "C:\openstudio-3.11.0"
$env:ENERGYPLUS_DIR = "C:\EnergyPlusV26-1-0"
.\.venv\Scripts\python.exe labs\tutorial01\run_all.py
~~~

~~~bash
export OPENSTUDIO_DIR=/path/to/openstudio-3.11.0
export ENERGYPLUS_DIR=/path/to/EnergyPlus-26-1
python labs/tutorial01/run_all.py
~~~

**Expected:** `PASS: the OpenStudio rebuild reproduces the Lesson 00 box` and `PASS: Lesson 1 complete`.

## Files

| File | Role |
| --- | --- |
| `build_model.py` | OpenStudio SDK: `box` / `house` |
| `house_parameters.py` | Overlay Lesson 0 winner on `house.json` |
| `compare.py` | Box vs EnergyPlus IDF; print house totals |
| `run_all.py` | Build, run, compare |

## Next

[Lesson 2](../tutorial02/README.md) — ASHRAE CDL on this EnergyPlus house (controller in the loop; EnergyPlus is the plant).
