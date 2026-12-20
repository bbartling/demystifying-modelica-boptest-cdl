# Lesson 9 — BOPTEST & `nf-boptest-sdk` (optional placeholder)

[Course home](../../README.md) | [Previous: Lesson 8](../tutorial08/README.md)

## Purpose

Reserve the final capstone slot for [IBPSA BOPTEST](https://ibpsa.github.io/project1-boptest/) and Normal Framework's `nf-boptest-sdk`: repeatable virtual buildings, REST control points, and standardized KPI scoring. No BOPTEST client ships in this repository yet.

## How it will fit

In [Lesson 8](../tutorial08/README.md), you took a CDL functional performance test (`BlastTest.mo`), drove the little-house heat pump through EnergyPlus `set_actuator` / `get_actuator` calls, and boiled the exact same sequence down into a live Normal Framework hook (`cdl-fpt-demo`).

Lesson 9 closes the loop by running that same CDL / Normal Framework hook pattern against a published BOPTEST test case via `nf-boptest-sdk` — swapping the local EnergyPlus actuators for BOPTEST `read`/`write` endpoints and comparing energy, comfort, and peak-demand KPIs against benchmark baselines.

## Run today

`labs/tutorial09/run_all.py` exists **only** so the course runner can report `SKIP` with exit code 0. It is not part of the active CDL lab chain yet.

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial09\run_all.py
~~~

~~~bash
python labs/tutorial09/run_all.py
~~~

**Expected:** `SKIP: Lesson 9 (BOPTEST + nf-boptest-sdk) is a placeholder…`
