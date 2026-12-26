# Lesson 7 — Scale the same CDL

[Course home](../../README.md) | [Previous: Lesson 6](../tutorial06/README.md) | [Next: Lesson 8](../tutorial08/README.md)

**If two rooms both read 21°C, can one still need heat?** Give each room its own copy of the thermostat. One room just warmed up and the other cooled down. This bench test uses scripted sensors and the [Lesson 2 FMU](../tutorial02/FMU.md#2d-scale). Complete Lesson 2 first.

## Run

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial07\run_all.py
~~~

~~~bash
python labs/tutorial07/run_all.py
~~~

Look for different calls on the same temperature reading. `PASS` means the two FMU instances kept separate histories. It tells us nothing about the runtime of a large building.

## From one room to an air handler

A pair of heat and cool calls is enough for the ideal supply in Lesson 3. A VAV terminal also needs airflow control, minimum ventilation settings and often reheat. Start with one air handler and a few terminals in EnergyPlus. Check which sensors and actuators are available, who writes each command and what the equipment delivers. [Plan the next steps](../tutorial02/FMU.md#from-one-thermostat-to-a-100-zone-office) before adding the central plant.

## Point mapping (Brick / 223P)

Name tags so role is obvious: `zone_temperature`, `heating_setpoint`, `cooling_setpoint`, `heating_command`, `cooling_command`. Brick classes or 223P relations document which AHU serves which VAV. Units at every boundary (°C vs °F).

## How long will a larger model take?

Measure several sizes at the same timestep, weather period and reporting settings. A shared air handler couples the zones. Multiplying a one-room runtime by the number of rooms cannot predict the runtime of that system.

## NF hook shared state warning

`normal_hook.js` keeps **one** `heating` / `cooling` pair in module scope. Serving multiple zones requires **separate state per zone** (object per zone or map keyed by zone id). The graph and CDL are per-zone; only the deployment wrapper must multiply memory.

## Next

[Lesson 8 — Functional performance testing: CDL, EnergyPlus actuators & Normal Framework hook](../tutorial08/README.md)