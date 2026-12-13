# Lesson 6 — Alfalfa (EnergyPlus-backed REST, optional)

[Course home](../../README.md) | [Previous: Lesson 5](../tutorial05/README.md)

Run the **same** CDL / Guideline 36-style heating controller against an [Alfalfa](https://github.com/NREL/alfalfa) server. Alfalfa is EnergyPlus-backed with a REST “advance / read / write” shape similar to BOPTEST.

| Lesson | Backend | Env var |
| --- | --- | --- |
| [5 — BOPTEST](../tutorial05/README.md) | BOPTEST test case (often Modelica-emulator plants in the public suite) | `BOPTEST_URL` |
| **6 — Alfalfa** | EnergyPlus via Alfalfa | `ALFALFA_URL` |

Compare the two on your Windows lab PC: same controller (`HeatingThermostat` from Lessons 2–3), different black-box plant.

## Status

Placeholder + Python client stub. **Skips cleanly** (exit 0) when `ALFALFA_URL` is unset.

## Run on Windows (PowerShell)

~~~powershell
# Without a server: skip
.\.venv\Scripts\python.exe labs\tutorial06\run_all.py

# With Alfalfa
$env:ALFALFA_URL = "http://127.0.0.1:8000"
$env:ALFALFA_SIM_ID = "demo"
.\.venv\Scripts\python.exe labs\tutorial06\run_all.py
.\.venv\Scripts\python.exe labs\tutorial06\client.py
~~~

Edit `ENDPOINTS` and `KEYS` in [client.py](client.py) for your Alfalfa API version.

## Controller reuse

Both Lesson 5 and Lesson 6 import `HeatingThermostat` from [labs/tutorial03/reference.py](../tutorial03/reference.py) — the same rules as the Lesson 2 CDL block and the Normal Framework hook.
