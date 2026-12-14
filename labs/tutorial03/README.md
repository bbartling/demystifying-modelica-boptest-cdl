# Lesson 3 — CDL FMU drives EnergyPlus

[Course home](../../README.md) | [Previous: Lesson 2](../tutorial02/README.md) | [Next: Lesson 4](../tutorial04/README.md)

**Purpose.** Run the Lesson 2 FMU as the real thermostat while EnergyPlus solves the house heat balance. You see what crosses the boundary each zone timestep and how to read `cosim.csv` for lag, timestep alignment, and actuation.

**Prerequisites.** Lesson 2 FMU, FMPy, Lesson 1 house IDF, EnergyPlus (set `ENERGYPLUS_DIR` or use the OpenStudio bundle via Lesson 5 helpers).

**Run (Windows).**

~~~powershell
.\.venv\Scripts\python.exe -m pip install FMPy
.\.venv\Scripts\python.exe labs\tutorial03\run_all.py
~~~

**Run (Linux/macOS).**

~~~bash
python -m pip install FMPy
python labs/tutorial03/run_all.py
~~~

**Expected output.** `PASS: Lesson 3 complete` and plots under `labs/tutorial03/results/`.

**What to look at.** `energyplus/cosim/cosim.csv` — `T_in_C` is the temperature at the **start** of the step fed to CDL; `zone_C` is at the **end**. Compare `heating`/`cooling` columns with `heat_mean_W` / `cool_mean_W`. The IDF `Timestep` and co-simulation `steps_per_hour` must align (default 4 zone timesteps per hour unless you change both sides).

**Next.** [Lesson 4 — CDL to Niagara and Normal Framework](../tutorial04/README.md).