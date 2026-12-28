# Lesson 14 — EnergyPlus twin: from actuators to the container service

[Course home](../../README.md) | [Previous: Lesson 13](../tutorial13/README.md) | [Next: Lesson 15](../tutorial15/README.md) | [Root twin app](../../../energyplus-twin/README.md)

**Goal:** Run the generic EnergyPlus twin in Docker, watch the 3D UI in near real time, send setpoints from a small external client, and tune the IDF the way an automation agent would — without putting control logic inside the container.

## Before you start

| You should have | Where |
| --- | --- |
| Lesson 8 blast: `set_actuator` / `get_actuator` on the little house | [tutorial08](../tutorial08/README.md) |
| Lesson 0 calibrated `house.idf` (SHA locked in the twin image) | [tutorial00](../tutorial00/README.md) |
| Docker on the twin host | [energyplus-twin README](../../../energyplus-twin/README.md) |
| Optional: Normal Framework edge app (Lesson 10) | [tutorial10](../tutorial10/README.md) |

Lesson 8 proved you can **override zone setpoints and availability** inside one EnergyPlus process. Lesson 14 runs the same physics on a **twin host** behind HTTP: your script, hook, or agent posts generic point names; EnergyPlus stays in its container.

## 1. Start the service and open the UI

From the **repository root** (not this folder):

~~~bash
docker compose -f energyplus-twin/docker-compose.yml up --build
~~~

Wait until `curl -s http://127.0.0.1:5010/health` returns `"ok": true`. Then open:

- Service page: <http://127.0.0.1:5010/>
- API docs: <http://127.0.0.1:5010/docs>
- 3D viewer: <http://127.0.0.1:5010/viewer/> (tabs: digital twin, HVAC schematic, **Models & sources**, Guideline 14)

Smoke test (one fast batch day at 60 s steps):

~~~bash
python energyplus-twin/examples/smoke.py http://127.0.0.1:5010
~~~

Full runbook, OpenAPI, and Postgres design notes live in [`energyplus-twin/README.md`](../../../energyplus-twin/README.md). Agents should read [`energyplus-twin/AGENTS.md`](../../../energyplus-twin/AGENTS.md) and `GET /api/agent` on a running server.

## 2. Near real time with 10-minute steps

The container defaults to **`clock_mode=realtime`** and **`step_seconds=60`** (one simulated minute per wall-clock minute). Override with env `TWIN_STEP_SECONDS` (must be a multiple of 60).

~~~bash
# Start a realtime run (comfort setpoints held until refreshed)
curl -s -X POST http://127.0.0.1:5010/api/runs -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: lesson14-realtime-1' \
  -d '{"clock_mode":"realtime","duration_s":7200,
       "inputs":{"heating_setpoint_c":21,"cooling_setpoint_c":24}}' | jq .

# Poll progress (replace RUN_ID)
curl -s http://127.0.0.1:5010/api/runs/RUN_ID | jq '{status,sim_time_s,progress_pct,step_index}'

# Stop all runs before a new exercise
curl -s -X POST http://127.0.0.1:5010/api/runs/reset | jq .
~~~

In the viewer, the house should advance on the same cadence as the server step. Writable names match [`model/io_map.json`](../../../energyplus-twin/model/io_map.json) (the same actuators you drove manually in Lesson 8, exposed as JSON).

## 3. External control (simple client)

The service **does not** run CDL or FMU inside the API process. Control runs on any machine that can POST to the twin.

| Example | What it demonstrates |
| --- | --- |
| [`examples/edge_client.py`](../../../energyplus-twin/examples/edge_client.py) | Realtime run; refresh `heating_setpoint_c` / `cooling_setpoint_c` before inputs go stale |
| [`examples/cdl_controller.py`](../../../energyplus-twin/examples/cdl_controller.py) | Lesson 2 hysteresis thermostat as an HTTP client (`external` clock) |
| Lesson 10 `eplus-twin` hook | Same [`thermostat_core.js`](../../../energyplus-twin/controller/thermostat_core.js) on Normal Framework |

~~~bash
# Terminal 1: twin already up from step 1
# Terminal 2: hold setpoints for ~20 simulated minutes at default step size
python energyplus-twin/examples/edge_client.py --url http://127.0.0.1:5010 --minutes 20 --heat 21 --cool 24
~~~

Compare with Lesson 8: there you called `set_actuator_value` in the EnergyPlus callback; here you call `POST /api/runs/{id}/inputs` with an **Idempotency-Key** on each write. Stopping the client without releasing inputs eventually lets the IDF native thermostat resume (stale input handling).

## 4. Tune the IDF like an agent

Use the model workspace API or CLI. Never add a second IDF to the image and never edit `model/house.idf`, the scored original. Each edit becomes a [stored revision](../../../energyplus-twin/README.md#model-revisions-and-recovery) that outlives the container.

~~~bash
cd energyplus-twin

# Bootstrap document (paths, verbs, defaults)
python -m twin_server.cli bootstrap --url http://127.0.0.1:5010

# Fetch working copy, edit locally, validate before apply
curl -s http://127.0.0.1:5010/api/model/idf -o /tmp/house.idf
python -m twin_server.cli validate-idf /tmp/house.idf

# Apply a change (stops active runs once the edit is accepted)
python -m twin_server.cli apply-idf /tmp/house.idf --url http://127.0.0.1:5010

# Compare active file to baseline; revert if needed
python -m twin_server.cli compare active baseline --url http://127.0.0.1:5010
python -m twin_server.cli history --url http://127.0.0.1:5010
~~~

After edits, check `GET /api/calibration/guideline14` and `active_idf_sha256` in `/health`. Guideline 14 JSON only applies while the active IDF still matches the scored hash ([`data/guideline14.json`](../../../energyplus-twin/data/guideline14.json)).

## 5. How this fits the course path

| Step | Lesson | Skill |
| --- | --- | --- |
| Calibrate the house | 0 | Bills and `house.idf` |
| Inspect geometry | 1 | OpenStudio |
| CDL + FMU | 2–4 | Thermostat algorithm and deploy |
| Co-sim in one process | 3 | FMU + EnergyPlus (not this server) |
| Prove actuators | **8** | `set_actuator` / sensors |
| BOPTEST bench twins | 9–10 | Different API, same viewer build |
| **Production-shaped twin** | **14** | Docker + HTTP + external control |

BOPTEST ([Lesson 9](../tutorial09/README.md)) is for fair controller comparison on reference cases. This twin is for **one building you calibrate**, with a readable IDF and Chicago weather in the container.

## 6. `run_all.py` in this folder

~~~bash
python run_all.py
~~~

If Docker is not running, the lesson **SKIP**s with a short message. With the twin up on port 5010, it runs the smoke script and reports PASS.

## Where code lives

| Piece | Path |
| --- | --- |
| Twin application (server, viewer, Docker) | [`energyplus-twin/`](../../../energyplus-twin/README.md) at repository root |
| This walkthrough | `demystifying-modelica-boptest-cdl/labs/tutorial14/` |
| BACnet / bench overlay | [Lesson 10](../tutorial10/README.md) + viewer query parameters |

Do not copy the server or viewer into `labs/`; import or link to the root app as the course runner already does.