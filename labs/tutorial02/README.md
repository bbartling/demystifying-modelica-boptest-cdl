# Tutorial 02 — EnergyPlus, Modelica, and SciPy thermal calibration

This Day 2 lab follows [Tutorial 01](../tutorial01/README.md), but is self-contained. It uses the official EnergyPlus 26.1.0 one-zone example and Chicago O'Hare TMY3 weather to estimate a simplified building's effective thermal time constant. No Modelica Buildings Library needed.

## Windows quick start

Prerequisites: EnergyPlus (for example C:\EnergyPlusV26-1-0), OpenModelica (omc on PATH or OMC_EXE), and Python 3.10+. The original Day 1 Windows experiment ran on OpenModelica 1.26.3, EnergyPlus 26.1.0, and Python 3.14. Day 2's new integrated scripts have not yet been executed on Windows.

From the cloned repo root, use PowerShell:

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe labs\tutorial02\run_all.py

If needed:

    $env:ENERGYPLUS_DIR = "C:\EnergyPlusV26-1-0"
    $env:OMC_EXE = "C:\Program Files\OpenModelica1.26.3-64bit\bin\omc.exe"

For an already cloned repository, merge the pull request and run git pull, or check out its branch before running Day 2.

## Step-by-step debugging

Run individual steps from the repo root if you want to understand each stage:

    .\.venv\Scripts\python.exe labs\tutorial02\scripts\generate_energyplus.py
    .\.venv\Scripts\python.exe labs\tutorial02\scripts\calibrate.py
    .\.venv\Scripts\python.exe labs\tutorial02\scripts\run_modelica.py
    .\.venv\Scripts\python.exe labs\tutorial02\scripts\compare_models.py

The pipeline first generates a modified copy of EnergyPlus's 1ZoneUncontrolled.idf, then runs January 1–14 for 336 hourly records. Days 1–7 are the calibration period. Days 8–14 are validation data that are not used in optimization. It regenerates a plain WeatherData.mo package, so you never need to hand-type weather arrays.

SciPy uses the exact interval solution for the equation:

    dT_room/dt = (T_out - T_room)/tau
    tau = C/UA

With zero known heating input, C and UA cannot be identified separately from indoor/outdoor temperatures alone. Only their ratio tau can be estimated. The first hourly EnergyPlus zone temperature is used as the initial state; it is excluded from the calibration error. The model is propagated continuously into the validation week without resetting its state.

Python quickly fits tau using scipy.optimize.minimize_scalar, then OpenModelica independently simulates both baseline (5000 seconds) and fitted models with runtime parameter overrides. Numerical parity must have max absolute Python-Modelica error below 0.01 C. This does NOT require the simplified model to match EnergyPlus within 0.01 C.

## Generated artifacts and source code

- models/RoomWeather.mo — handwritten source Modelica; remains clean
- scripts/generate_energyplus.py — EnergyPlus IDF and hourly data generator
- scripts/calibrate.py — analytical RC solver, SciPy calibration, RMSE objective
- scripts/run_modelica.py — isolated OMC execution via cwd; logs in build/
- scripts/compare_models.py — test Python/Modelica parity and EnergyPlus metrics
- run_all.py — complete one-command sequence
- build/baseline and build/calibrated — all generated C files, executables, logs, and CSVs
- data/weather.csv, data/WeatherData.mo, data/calibration.json — generated inputs
- results/metrics.csv, results/comparison.csv and three PNG plots — generated comparisons

The build/, data/, energyplus/, and results/ folders for this lab are excluded by .gitignore.

## Methodology limitations

EnergyPlus's hourly reported zone and outdoor temperatures are *averages*, not instantaneous interval-boundary samples. Here the hourly values are treated as boundary samples and linearly interpolated in Python and Modelica. The first hourly average zone temperature initializes the reduced model, which is not the true start-of-run state. Thus this is an intentionally approximate introductory calibration, not physically exact time alignment.

Solar gains, surface radiation, multilayer wall heat storage, and warmup conditions are missing from the 1R1C model. A fitted time constant cannot perfectly replace missing physics. A one-week holdout of the same TMY file also does not prove real-world generalization. Future tutorials should use instantaneous aligned output, known heating excitation, seasonally distinct validation, solar input, and then a 2R2C model.

Day 1's seven-day RMSE (~9.66 F) is a historical starting point, not directly comparable to the Day 2 14-day metrics without recalculation on a common period.
