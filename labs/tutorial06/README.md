# Lesson 6 — BOPTEST (black-box REST, optional)

[Course home](../../README.md) | [Previous: Lesson 5](../tutorial05/README.md) | [Next: Lesson 7](../tutorial07/README.md)

Drive a **BOPTEST** server as a black box over its **REST API**, using the same CDL / Guideline 36-style heating controller from [Lesson 2](../tutorial02/README.md) through [Lesson 4](../tutorial04/README.md).

You do **not** need Modelica physics, heat-balance equations, or solver talk. The server owns the building. You read sensors, compute the next heating command, write actuators, and advance time.

Compare with [Lesson 7 (Alfalfa)](../tutorial07/README.md): same controller pattern, EnergyPlus-backed Alfalfa instead of a BOPTEST test case.

## Status

Placeholder + Python client stub. CI and default local runs **skip cleanly** when `BOPTEST_URL` is not set (exit 0).

## Run on Windows (PowerShell)

From the repository root, with the course venv:

~~~powershell
# Without a server (smoke / CI): skips the live client
.\.venv\Scripts\python.exe labs\tutorial06\run_all.py

# With a local or remote BOPTEST server
$env:BOPTEST_URL = "http://127.0.0.1:80"
.\.venv\Scripts\python.exe labs\tutorial06\run_all.py
.\.venv\Scripts\python.exe labs\tutorial06\client.py
~~~

## What the stub does

1. Reads `BOPTEST_URL`
2. Advances the simulation
3. GETs measurements, runs `HeatingThermostat` heat+cool Booleans (Lesson 4 `reference.py`) and maps them to heating/cooling override points (see `client.py` KEYS)
4. PUTs heating setpoint inputs

Edit `KEYS` in [client.py](client.py) to match your test-case point names.

## References

- [BOPTEST](https://ibpsa.github.io/project1-boptest/)
- Controller logic: [Lesson 2 CDL](../tutorial02/README.md), [Lesson 3 JSON](../tutorial03/README.md), [Lesson 4 deploy](../tutorial04/README.md)

## Next

[Lesson 7](../tutorial07/README.md) repeats the same controller against an Alfalfa EnergyPlus server so you can compare the two stacks.
