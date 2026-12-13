# Lesson 5 — BOPTEST (black-box REST, optional)

[Course home](../../README.md) | [Previous: Lesson 4](../tutorial04/README.md) | [Next: Lesson 6](../tutorial06/README.md)

Drive a **BOPTEST** server as a black box over its **REST API**, using the same CDL / Guideline 36-style heating controller from [Lesson 2](../tutorial02/README.md) and [Lesson 3](../tutorial03/README.md).

You do **not** need Modelica physics, heat-balance equations, or solver talk. The server owns the building. You read sensors, compute the next heating command, write actuators, and advance time.

Compare with [Lesson 6 (Alfalfa)](../tutorial06/README.md): same controller pattern, EnergyPlus-backed Alfalfa instead of a BOPTEST test case.

## Status

Placeholder + Python client stub. CI and default local runs **skip cleanly** when `BOPTEST_URL` is not set (exit 0).

## Run on Windows (PowerShell)

From the repository root, with the course venv:

~~~powershell
# Without a server (smoke / CI): skips the live client
.\.venv\Scripts\python.exe labs\tutorial05\run_all.py

# With a local or remote BOPTEST server
$env:BOPTEST_URL = "http://127.0.0.1:80"
.\.venv\Scripts\python.exe labs\tutorial05\run_all.py
.\.venv\Scripts\python.exe labs\tutorial05\client.py
~~~

## What the stub does

1. Reads `BOPTEST_URL`
2. Advances the simulation
3. GETs measurements, runs `HeatingThermostat` (Lesson 3 `reference.py`)
4. PUTs heating setpoint inputs

Edit `KEYS` in [client.py](client.py) to match your test-case point names.

## References

- [BOPTEST](https://ibpsa.github.io/project1-boptest/)
- Controller logic: [Lesson 2 sequence export](../tutorial02/README.md), [Lesson 3 deploy](../tutorial03/README.md)

## Next

[Lesson 6](../tutorial06/README.md) repeats the same controller against an Alfalfa EnergyPlus server so you can compare the two stacks.
