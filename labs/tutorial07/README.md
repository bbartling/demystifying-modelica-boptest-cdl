# Lesson 7 — Scale the same CDL to larger buildings

[Course home](../../README.md) | [Previous: Lesson 6](../tutorial06/README.md) | [Next: Lesson 8](../tutorial08/README.md)

**Purpose.** The house in `labs/house.json` is one zone. Real offices and schools use one controller instance per zone, VAV box, or air handler. This lesson states the data model and operational pattern without standing up a full multizone model in the repo.

**Prerequisites.** Lessons 2–4 (you understand FMU co-simulation and deployment graphs).

**Run.**

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial07\run_all.py
~~~

~~~bash
python labs/tutorial07/run_all.py
~~~

**Expected output.** A short checklist printed from `house.json`, then `PASS: Lesson 7 complete`.

**What to look at.** README sections below; later you can duplicate the Lesson 3 co-simulation pattern per zone with distinct point mappings.

## One controller per zone

Copy the CDL thermostat block once per controlled zone. Feed each instance its own room temperature and setpoints. Commands stay Booleans (heat on/off, cool on/off) or whatever your CDL sequence exposes — never wire heat-balance inputs into CDL.

## Point mapping and semantics

Map each CDL port to a site tag (BACnet object, MQTT topic, or Niagara point). [Brick](https://brickschema.org/) and ASHRAE 223P names help keep AHU, VAV, and zone roles consistent across Niagara, other BAS stacks, and IoT gateways. Document units (°C vs °F) on every boundary.

## Runtime expectations

Co-simulation cost scales roughly with zones × timesteps per hour. Profile before you put the same loop on an edge device. Batch regression tests (graph parity, FMU replay, Workbench screenshots) before enabling writes on a live plant.

**Next.** [Lesson 8 — BOPTEST placeholder](../tutorial08/README.md).