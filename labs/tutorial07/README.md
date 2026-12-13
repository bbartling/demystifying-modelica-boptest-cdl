# Lesson 7 — Alfalfa (EnergyPlus-backed REST, optional)

[Course home](../../README.md) | [Previous: Lesson 6](../tutorial06/README.md)

Run the **same** CDL / Guideline 36-style heating controller against an [Alfalfa](https://github.com/NREL/alfalfa) server. Alfalfa is EnergyPlus-backed with a REST "advance / read / write" shape similar to BOPTEST.

| Lesson | Backend | Env var |
| --- | --- | --- |
| [6 — BOPTEST](../tutorial06/README.md) | BOPTEST test case (often Modelica-emulator plants in the public suite) | `BOPTEST_URL` |
| **7 — Alfalfa** | EnergyPlus via Alfalfa | `ALFALFA_URL` |

Compare the two on your Windows lab PC: same controller (`HeatingThermostat` from Lessons 2–4), different black-box plant.

## Status

Placeholder + Python client stub. **Skips cleanly** (exit 0) when `ALFALFA_URL` is unset.

## Run on Windows (PowerShell)

~~~powershell
# Without a server: skip
.\.venv\Scripts\python.exe labs\tutorial07\run_all.py

# With Alfalfa
$env:ALFALFA_URL = "http://127.0.0.1:8000"
$env:ALFALFA_SIM_ID = "demo"
.\.venv\Scripts\python.exe labs\tutorial07\run_all.py
.\.venv\Scripts\python.exe labs\tutorial07\client.py
~~~

Edit `ENDPOINTS` and `KEYS` in [client.py](client.py) for your Alfalfa API version. The stub maps CDL heat/cool Booleans to `heating_availability` / `cooling_availability` (plus setpoint holds).

## Controller reuse

Lessons 6 and 7 import `HeatingThermostat` from [labs/tutorial04/reference.py](../tutorial04/reference.py) — the same rules as the Lesson 2 CDL block, the Lesson 3 graph JSONL, and the Lesson 4 Normal Framework hook.

## BOPTEST vs Alfalfa (short comparison)

| | BOPTEST (Lesson 6) | Alfalfa (Lesson 7) |
| --- | --- | --- |
| Setup effort | Docker / hosted test case; set `BOPTEST_URL` | Alfalfa stack + model upload; set `ALFALFA_URL` |
| What's inside | Often Modelica plant emulators in the public suite | EnergyPlus (or similar) behind a REST API |
| API style | REST: advance step, read measurements, write inputs | REST: advance / read / write (shape similar; endpoints differ) |
| Ease of understanding | Great for published control benchmarks | Closer to "my EnergyPlus model on a server" |

## Closing note: digital twin direction

In theory the same per-timestep loop — **read sensors → run CDL → write commands** — works against real building data. Real-world IoT wiring is not built in this course, but that loop is the direction: one portable CDL sequence, many plants (EnergyPlus co-sim, BOPTEST, Alfalfa, then the site).
