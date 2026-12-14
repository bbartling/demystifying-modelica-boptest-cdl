# Lesson 2 — CDL basics and the FMU

[Course home](../../README.md) | [Previous: Lesson 1](../tutorial01/README.md) | [Next: Lesson 3](../tutorial03/README.md)

## Purpose

Learn ASHRAE CDL as control-only logic: read a CDL block in Modelica, compose instances, export it as an FMU, and bench-test it **without** EnergyPlus. All heat balance stays in EnergyPlus (Lesson 3 onward).

## Prerequisites

- OpenModelica + Buildings 13.0.1 (`omc labs/tutorial02/install.mos` once)
- Python 3.10+, `pip install FMPy`
- Lesson 0 optional (`g36_controls.json` only changes setpoints in exports)

## Run

~~~powershell
omc .\labs\tutorial02\install.mos
.\.venv\Scripts\python.exe -m pip install FMPy
.\.venv\Scripts\python.exe labs\tutorial02\run_all.py
~~~

~~~bash
omc labs/tutorial02/install.mos
python -m pip install FMPy
python labs/tutorial02/run_all.py
~~~

**Expected:** `PASS: Lesson 2 complete`.

## Vocabulary

| Term | Meaning |
| --- | --- |
| **Block** | A CDL type (e.g. `Hysteresis`) with parameters |
| **Port** | Inputs/outputs on the block boundary (`RealInput`, `BooleanOutput`) |
| **Instance** | One placed block inside your sequence (`hysHea`) |
| **Parameter** | Fixed tuning on an instance (`uLow`, `uHigh`) |
| **Composition** | Wiring instances together with `connect()` — no heat-balance equations |

## Walk through `HeatingThermostat.mo`

Open [models/HeatingThermostat.mo](models/HeatingThermostat.mo).

1. **`block HeatingThermostat`** — The sequence name. Anything under `Buildings.Controls.OBC.CDL` is CDL; there is no `der()` or room capacitance here.
2. **Ports (lines 3–15)** — Three `RealInput` sensors/setpoints in **kelvin** on the wire (displayed as °C). Two `BooleanOutput` calls: `heating` and `cooling`. CDL rule: only control signals cross this boundary.
3. **Instances (lines 17–27)** — Two `Subtract` blocks (heat error = `TSetHeat - TRoom`, cool error = `TRoom - TSetCool`) and two `Hysteresis` blocks with **`uLow=-0.5`, `uHigh=0.5`, `pre_y_start=false`**. That is a ±0.5 K band around each setpoint in error space (±1 K total width between off and on).
4. **`equation` / `connect` (lines 28–37)** — Each `connect(A, B)` joins an output port to an input. Trace heating: `TSetHeat` and `TRoom` → `errHea` → `hysHea` → `heating`. Cooling mirrors with `errCoo` / `hysCoo` → `cooling`.

`sequence.json` and `sequence.py` under `results/` are **generated** by `export_sequence.py` from this file (readable mirrors, not separate sources of truth).

## FMU lab

See [FMU.md](FMU.md) for export details, port list, and `try_fmu.py` scenarios. Co-simulation with EnergyPlus is **Lesson 3** only ([FMU.md § 2C](FMU.md#2c-connect) points to `labs/tutorial03`).

## Modify your own CDL (exercise)

1. Edit `hysHea` and `hysCoo` to `uLow=-1, uHigh=1` (±1 K band in error space).
2. Re-export so the band is baked in: `python labs/tutorial02/export_fmu.py` **and** `python labs/tutorial02/export_sequence.py`. If you skip `export_fmu.py`, the old ±0.5 K parameters stay inside `build/HeatingThermostat.fmu` and `try_fmu.py` will disagree with the `.mo`.
3. Bench **single points** (full `try_fmu.py` without `--point` still runs; expectations follow the `.mo`):

| Band | Command | Expected heating |
| --- | --- | --- |
| ±0.5 K (default) | `python labs/tutorial02/try_fmu.py --point 23 24 22` | ON (error +1 K > 0.5) |
| ±1 K (after edit + re-export) | same command | OFF (error +1 K is not > 1) |
| ±1 K (after edit + re-export) | `python labs/tutorial02/try_fmu.py --point 24 26 22` | ON (error +2 K > 1; cool SP must stay ≥1 K above heat SP) |

A wider band turns heat **on later** (you need a larger drop below setpoint) and **off later** (room can stay warmer while still on).

`run_all.py` open-loop checks also read `uLow`/`uHigh` from the `.mo`; transition-time tables apply only at the default ±0.5 K.

Revert the parameters when you finish so Lesson 4 graph fixtures match.

## What to look at

- Open-loop Modelica checkpoints in the runner log
- `build/HeatingThermostat.fmu` (gitignored binary)
- `results/sequence.json`

## Next

[Lesson 3 — CDL FMU drives EnergyPlus](../tutorial03/README.md)