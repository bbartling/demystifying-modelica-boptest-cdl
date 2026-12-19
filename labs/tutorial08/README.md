# Lesson 8 — BOPTEST (optional placeholder)

[Course home](../../README.md) | [Previous: Lesson 7](../tutorial07/README.md) | [Next: Lesson 9](../tutorial09/README.md)

## Purpose

Reserve a slot for [IBPSA BOPTEST](https://ibpsa.github.io/project1-boptest/): repeatable virtual buildings, REST control points, and KPI scoring. No BOPTEST client ships in this repository yet.

## How it will fit

The same CDL sequence you exported as an FMU (Lesson 2), validated in EnergyPlus (Lesson 3), and deployed to Niagara / NF (Lesson 4) would map to BOPTEST `read`/`write` points instead of the Lesson 3 thermostat and heat-pump availability actuators. You would compare energy and comfort metrics against published test-case benchmarks.

## Run today

`labs/tutorial08/run_all.py` exists **only** so the course runner can report `SKIP` with exit code 0. It is not part of the CDL lab chain.

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial08\run_all.py
~~~

~~~bash
python labs/tutorial08/run_all.py
~~~

**Expected:** `SKIP: Lesson 8 (BOPTEST) is a placeholder…`

## Next

[Lesson 9 — custom CDL for functional testing](../tutorial09/README.md)