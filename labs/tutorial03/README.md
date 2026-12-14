# Lesson 3 — CDL FMU drives EnergyPlus

[Course home](../../README.md) | [Previous: Lesson 2](../tutorial02/README.md) | [Next: Lesson 4](../tutorial04/README.md)

## Purpose

Run the Lesson 2 CDL FMU as the only controller while EnergyPlus models the house. Learn the exchange each zone timestep, how to read timing and lag in `cosim.csv`, and why this harness uses Python callbacks instead of FMI `ExternalInterface`.

## Prerequisites

- Lesson 2 FMU (`labs/tutorial02/build/HeatingThermostat.fmu`)
- FMPy, Lesson 1 house IDF
- EnergyPlus (`ENERGYPLUS_DIR` or OpenStudio-bundled EP for the viewer path)

## Run

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial03\run_all.py
~~~

~~~bash
python labs/tutorial03/run_all.py
~~~

**Expected:** `PASS: Lesson 3 complete` and plots under `labs/tutorial03/results/`.

## One zone timestep (plain language)

1. **Read** zone mean air temperature at the start of the step (`T_in_C` in CSV).
2. **FMU** — Write `TRoom`, `TSetHeat`, `TSetCool` (kelvin), call `doStep` once with `dt = 3600 / steps_per_hour`.
3. **Read** Boolean `heating` / `cooling` from the CDL block.
4. **Command** IdealLoads supply air (mass flow and temperature actuators) from those calls.
5. **EnergyPlus** integrates the plant and room to the end of the step (`zone_C`).

CDL decides **whether** to condition; EnergyPlus decides **how the room responds**.

## Timestep alignment

The house IDF from Lesson 1 uses `Timestep,4` (15-minute zone steps). For co-simulation the runner patches the IDF to **`Timestep,6`**, matching the default **`--steps-per-hour 6`** → **10-minute** steps (`dt = 600` s). Do not assume 4 steps/hour in this lesson unless you change both the patched IDF and the flag together.

## One-step lag

The FMU sees the temperature at **step start** (`T_in_C`). The room you care about for comfort is at **step end** (`zone_C`). On the next row, **`T_in_C` equals the previous row’s `zone_C`** (within the same weather period). That is the explicit one-step sampling lag.

**Example (reference January run, first heating day):**

| time | T_in_C | heating | heat_mean_W | zone_C |
| --- | ---: | --- | ---: | ---: |
| Jan 01 00:20 | 20.00 | 1 | ~4560 | 22.89 |
| Jan 01 00:30 | 22.89 | 0 | ~0 | … |

Heating was on for the first row; the room warmed; the next row’s `T_in_C` is 22.89 °C.

## Algebraic loops

An algebraic loop is when outputs must be solved simultaneously with inputs (controller needs room temp that already depends on the current HVAC command). This course **breaks the loop** by sampling temperature, holding commands until the next step, and letting EnergyPlus finish the step — a standard explicit exchange.

**CSV check:** when `heating` flips, `heat_mean_W` and `supply_flow_kg_s` respond on the **same** row; there is no same-timestep feedback column that disagrees with the prior command.

## Why Python callbacks, not FMI ExternalInterface

EnergyPlus’s `ExternalInterface` co-simulation is powerful but heavy for teaching. The Lesson 3 runner uses the **EnergyPlus Python API** (`pyenergyplus`): register `on_begin_zone_timestep` callbacks, call FMPy on the CDL FMU, and write to **EMS actuators** on IdealLoads. Same information exchange, easier to log to `cosim.csv` and to debug.

## Steps-per-hour experiment

After a pass, try:

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial03\run_cosim.py --controller fmu --steps-per-hour 12
~~~

The IDF `Timestep` patch updates to 12. Expect more switching rows and finer `cosim.csv` resolution; compare total heat energy and overshoot vs the default 6 steps/hour.

## Files to inspect

- `labs/tutorial03/energyplus/cosim/cosim.csv` — all columns in `run_cosim.CSV_FIELDS`
- `labs/tutorial03/results/cosim_january.png`

## Next

Lesson 4 — CDL to Niagara and Normal Framework (`labs/tutorial04/README.md`).