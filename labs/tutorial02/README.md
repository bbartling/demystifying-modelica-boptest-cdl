# Lesson 2 — ASHRAE CDL and a small Guideline 36-style sequence

[Course home](../../README.md) | [Previous: Lesson 1](../tutorial01/README.md) | [Next: Lesson 3](../tutorial03/README.md)

![CDL thermostat on the EnergyPlus house](images/cosim_january.png)

*CDL heating command switching the Lesson 1 house in EnergyPlus (January 1–7).*

## What you learn

**CDL** (Control Description Language, ASHRAE Standard 231P) is how ASHRAE writes portable control sequences in Modelica *blocks* — not building physics.

In this lesson you:

1. Build a heating thermostat from Buildings Library CDL blocks (subtract + hysteresis)
2. Test it on a **scripted** room-temperature staircase (no plant model)
3. Export the same sequence as readable **JSON** and **Python** (`results/sequence.json`, `results/sequence.py`)
4. Export an FMU and run it on the **EnergyPlus** house (Lesson 1 IDF is the plant)

Guideline 36 zone heating uses a setpoint and a deadband so equipment does not chatter. This lab is that idea as one CDL block. Full G36 (occupied/setback, OA lockouts, AHU staging) is the direction of travel for [Lesson 5 / BOPTEST](../tutorial05/README.md).

## What this lesson is not

- No Modelica room / thermal-mass / tau models
- No ODE or solver discussion
- EnergyPlus (or a script) supplies temperatures; CDL only decides on/off

## Run it

Install Buildings Library once:

~~~powershell
omc .\labs\tutorial02\install.mos
.\.venv\Scripts\python.exe -m pip install FMPy
.\.venv\Scripts\python.exe labs\tutorial02\run_all.py
~~~

Expected: nine checkpoint `PASS` lines, sequence export `PASS` lines, co-simulation `PASS` lines, then `PASS: Lesson 2 complete`.

## Sequence in plain language

Setpoint is 21 °C from `labs/house.json`. Total deadband 1 K.

- Heating **off** → turn **on** only when room is below 20.5 °C
- Heating **on** → turn **off** only when room is above 21.5 °C
- In between, keep the last command

The Modelica source is [models/HeatingThermostat.mo](models/HeatingThermostat.mo). After `run_all.py`, open `results/sequence.json` and `results/sequence.py` for the same rules without Modelica.

## Files

| File | Role |
| --- | --- |
| `models/HeatingThermostat.mo` | CDL block |
| `models/ThermostatTest.mo` | Scripted open-loop test |
| `export_sequence.py` | CDL → JSON + Python |
| `export_fmu.py` | FMI 2.0 co-simulation FMU |
| `run_cosim.py` | EnergyPlus + FMPy on the Lesson 1 house |
| `house_setpoint.py` | Reads setpoint from `house.json` only |
| `run_all.py` | Checkpoints → export → cosim |

Optional UDP into the Lesson 4 viewer:

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial02\run_cosim.py --udp 127.0.0.1:8765
~~~

## Next

[Lesson 3](../tutorial03/README.md) deploys this sequence as a Niagara .bog and a Normal Framework hook. [Lesson 4](../tutorial04/README.md) draws the house in Unity / WebGL.
