# Lesson 8 — BOPTEST (optional placeholder, coming later)

[Course home](../../README.md) | [Previous: Lesson 7](../tutorial07/README.md)

**Purpose.** This lesson is reserved for [IBPSA Project 1 BOPTEST](https://ibpsa.github.io/project1-boptest/): a web service that runs standardized virtual buildings and scores how well a controller meets energy and comfort KPIs. There is no client code, scripts, or tests here yet — only this outline.

**What BOPTEST is.** BOPTEST exposes a building test case (often FMU-backed) over REST. Your controller reads measurements, writes setpoints or actuator overrides each timestep, and the service returns repeatable KPIs. That is functional testing at the system level, after you already proved the CDL logic in Modelica (Lesson 2), EnergyPlus co-simulation (Lesson 3), and deployment targets (Lesson 4).

**How it will fit this course.** The same CDL thermostat you exported as an FMU and translated to Niagara / Normal Framework would be wired to BOPTEST control points instead of EnergyPlus actuators. You would map zone air temperature to `read` points, heating and cooling commands to `write` points, and compare annual energy and comfort metrics against published benchmarks for test cases such as the single-zone or multizone reference models.

**Prerequisites (future).** Lessons 0–4 complete; a running BOPTEST server URL; a Python or Node client (to be added in a later revision of this lesson).

**Run (today).**

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial08\run_all.py
~~~

~~~bash
python labs/tutorial08/run_all.py
~~~

**Expected output.** `SKIP: Lesson 8 (BOPTEST) is a placeholder…` and exit code 0. The course root `run_all.py` also marks this lesson as SKIP when it runs.

**What to look at.** This README only. Watch the main course repo for a future PR that adds a minimal BOPTEST client without changing the earlier lessons.