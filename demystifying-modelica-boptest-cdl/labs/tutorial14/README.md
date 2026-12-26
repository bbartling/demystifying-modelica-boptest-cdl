# Lesson 14 · EnergyPlus twin service (course pointer)

[Course home](../../README.md) | [Previous: Lesson 13](../tutorial13/README.md)

## Run the EnergyPlus twin server

See [`energyplus-twin/README.md`](../../../energyplus-twin/README.md) and [`energyplus-twin/AGENTS.md`](../../../energyplus-twin/AGENTS.md).

## Who runs what

EnergyPlus and the HTTP API run in **`energyplus-twin`** (container or host). Edge examples (Normal Framework hook, generic Python client) call `POST /api/runs/{id}/inputs`; the service does not host CDL or FMU control loops.

## One controller shared by every client

The reference thermostat implementation is [`energyplus-twin/controller/thermostat_core.js`](../../../energyplus-twin/controller/thermostat_core.js), bundled by Lesson 10 `deploy_nf.py` into the `eplus-twin` hook.

The **EnergyPlus application** lives at the repository root in [`energyplus-twin/`](../../../energyplus-twin/README.md). This lesson is the course walk-through; do not duplicate the server or viewer here.

| Step | Where |
| --- | --- |
| Lesson 8 blast (`set_actuator` / output variables) | [tutorial08](../tutorial08/README.md) |
| Run the container and viewer | [energyplus-twin/README.md](../../../energyplus-twin/README.md) |
| Agent bootstrap and IDF tuning | [energyplus-twin/AGENTS.md](../../../energyplus-twin/AGENTS.md) |
| Normal Framework edge example | [tutorial10](../tutorial10/README.md) (`energyplus-twin` app) |

~~~bash
docker compose -f energyplus-twin/docker-compose.yml up --build
python energyplus-twin/examples/smoke.py http://127.0.0.1:5010
~~~