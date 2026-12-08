# Demystifying Modelica, BOPTEST, and CDL for HVAC Controls

Hands-on building physics and HVAC controls labs using open-source tools: Modelica, EnergyPlus, SciPy, and eventually ASHRAE CDL and BOPTEST.

## Labs

| Tutorial | Focus | Tools |
| --- | --- | --- |
| [Tutorial 01](labs/tutorial01/README.md) | Room cooling and heating, equation balance, analytical validation, Chicago week EnergyPlus comparison | OpenModelica, EnergyPlus, Python |
| [Tutorial 02](labs/tutorial02/README.md) | 14-day EnergyPlus reference, SciPy thermal time constant calibration, hold-out validation, Python-to-OMC numerical parity | OpenModelica, EnergyPlus, SciPy |

## Quick start for Day 2 (PowerShell)

    git clone https://github.com/bbartling/demystifying-modelica-boptest-cdl.git
    cd demystifying-modelica-boptest-cdl
    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe labs\tutorial02\run_all.py

Requires OpenModelica (omc), EnergyPlus 26.1 with its 1ZoneUncontrolled example and Chicago weather, and Python. See the [Day 2 instructions](labs/tutorial02/README.md) for executable paths, individual steps and physics explanations.

BOPTEST and CDL labs are not implemented yet. Tutorial 02 uses an intentionally simplified 1R1C model and approximate hourly input alignment as an educational exercise, not a calibrated real-building model.

All compiler-generated C sources, executables, CSV results, EnergyPlus output, optimization data, and plots are ignored by Git. Tutorial 01's source files are preserved.

## License

[MIT](LICENSE)
