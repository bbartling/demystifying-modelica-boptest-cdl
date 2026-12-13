# Lesson 1 — Build the house with OpenStudio

[Course home](../../README.md) | [Previous: Lesson 0](../tutorial00/README.md) | [Next: Lesson 2](../tutorial02/README.md)

![OpenStudio Application view of the house](images/openstudio_app_house.png)

*Same house as everywhere else in the course, from [labs/house.json](../house.json).*

## What you learn

OpenStudio is the middle layer: you edit the model in the SDK (or Application), OpenStudio writes an IDF, EnergyPlus runs the heat balance.

This lesson:

1. Reads Lesson 0’s `best_model.json` when present (ACH and lights)
2. Builds the flat-roof box and the full house (gable roof, attic, south window, north door)
3. Checks that the OpenStudio box matches a plain EnergyPlus IDF at the same inputs

No Modelica. No calibration math beyond what Lesson 0 already did.


## What is the heat balance? (high level)

A zone's **heat balance** is the bookkeeping of energy into and out of the air (and surfaces): conduction through walls, solar through windows, internal gains, infiltration, and HVAC. **EnergyPlus solves that balance every timestep** so zone temperatures and loads stay consistent with the weather and the controls.

You do not write the heat-balance equations in this course. OpenStudio builds the model; EnergyPlus does the solving. Later lessons treat EnergyPlus as the **plant**: it returns temperatures (sensors); your CDL sequence returns commands (actuators).


## Run it

~~~powershell
$env:OPENSTUDIO_DIR = "C:\openstudio-3.11.0"
.\.venv\Scripts\python.exe labs\tutorial01\run_all.py
~~~

Expected: `PASS: the OpenStudio rebuild reproduces the Lesson 00 box` and `PASS: Lesson 1 complete`.

## Files

| File | Role |
| --- | --- |
| `build_model.py` | OpenStudio SDK: `box` / `house` |
| `house_parameters.py` | Overlay Lesson 0 winner on `house.json` |
| `compare.py` | Box vs EnergyPlus IDF; print house totals |
| `run_all.py` | Build, run, compare |

## Next

[Lesson 2](../tutorial02/README.md) — ASHRAE CDL on this EnergyPlus house (controller in the loop; EnergyPlus is the plant).
