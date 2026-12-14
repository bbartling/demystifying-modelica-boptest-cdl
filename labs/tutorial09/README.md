# Lesson 9 — Custom CDL for functional testing (optional placeholder)

[Course home](../../README.md) | [Previous: Lesson 8](../tutorial08/README.md)

## Purpose

Outline a **future** course direction: authoring your own ASHRAE CDL sequences for **automated functional performance testing** of HVAC (startup, interlocks, economizer prove-out, VAV minimum flow, and similar tests) and for **digital twins** where **EnergyPlus holds all physics** and CDL holds all control logic.

This lesson is documentation only. There is no exporter, simulator hook, or test harness in the repository yet.

## What you would build later

- CDL sequences beyond a zone thermostat (staging, occupancy, SAT reset slices)
- Golden input traces and expected Boolean / analog outputs per timestep
- Parity checks across FMU, Niagara wire sheets, NF hooks, and test runners
- Clear separation: plant model supplies temperatures and powers; CDL supplies commands only

## Run today

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial09\run_all.py
~~~

~~~bash
python labs/tutorial09/run_all.py
~~~

The course root runner reports **SKIP** for this lesson.

**Expected:** `SKIP: Lesson 9 is a roadmap placeholder…`