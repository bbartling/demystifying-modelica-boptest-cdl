# Lesson 7 — Scale the same CDL

[Course home](../../README.md) | [Previous: Lesson 6](../tutorial06/README.md) | [Next: Lesson 8](../tutorial08/README.md)

## Purpose

Apply one CDL thermostat pattern to offices and schools: one controller instance per zone or VAV, explicit point mapping, and realistic runtime expectations on any BAS or IoT stack.

## Prerequisites

Lessons 2–4 (CDL, co-simulation, deployment graph).

## Run

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial07\run_all.py
~~~

~~~bash
python labs/tutorial07/run_all.py
~~~

**Expected:** `PASS: Lesson 7 complete`.

## One CDL instance per zone

Duplicate the `HeatingThermostat` block per conditioned zone. Each instance gets its own `TRoom`, setpoints, and Boolean outputs. **Do not** share hysteresis state across zones — the Lesson 2 `try_fmu.py --two-rooms` exercise shows why.

## Point mapping (Brick / 223P)

Name tags so role is obvious: `zone_temperature`, `heating_setpoint`, `cooling_setpoint`, `heating_command`, `cooling_command`. Brick classes or 223P relations document which AHU serves which VAV. Units at every boundary (°C vs °F).

## Measured runtime (reference)

On a typical lab PC, one Lesson 3 January+July co-simulation at **6 steps/hour** is on the order of **tens of seconds to a few minutes** for **one zone** (EnergyPlus + FMPy per step). Scaling is roughly **linear in zone count × steps per hour** if you run independent co-sim loops. A 50-zone year at the same cadence is nominally ~50× that wall time before parallelization or reduced reporting.

## NF hook shared state warning

`normal_hook.js` keeps **one** `heating` / `cooling` pair in module scope. Serving multiple zones requires **separate state per zone** (object per zone or map keyed by zone id). The graph and CDL are per-zone; only the deployment wrapper must multiply memory.

## Next

Lesson 8 — BOPTEST placeholder (`labs/tutorial08/README.md`).