# EnergyPlus twin service and Postgres design

**Start with the [calibration guide](CALIBRATION.md).** Open the viewer's **Calibration & VAV lab** for a synthetic 27-case bill fit, an exportable parameter plan, a solver comparison and a [two-zone VAV replay](examples/two_zone/README.md). These static experiments run independently of the active house and edge framework. The [SciPy example](examples/calibration/README.md) runs offline.

[Course home](../demystifying-modelica-boptest-cdl/README.md) | [Lesson 14 walkthrough](../demystifying-modelica-boptest-cdl/labs/tutorial14/README.md) | [Agent guide](AGENTS.md) | [Bindings](bindings/README.md) | [Engineering roadmap](ROADMAP.md) | [Physics](PHYSICS.md) | [Forecasts](FORECAST.md) | [Operations](OPERATIONS.md)

This lesson has two parts:

1. **A small server you can run now.** [`twin_server/`](twin_server) puts the calibrated Lesson 0 house in EnergyPlus behind plain HTTP and JSON. It works with any client and needs no building platform.
2. **The design it grows into.** Postgres, a job queue and workers for many engines. [`schema.sql`](schema.sql) is real Postgres DDL, [`adapter_contract.py`](adapter_contract.py) is the engine contract that the server already uses. The Postgres queue and separate workers are not built.

## Run the EnergyPlus twin server

~~~bash
cd energyplus-twin
docker compose up --build
~~~

Open <http://127.0.0.1:5010/>. You need only Docker. The first build downloads EnergyPlus 26.1 (about 175 MB).

| Address | What it is |
| --- | --- |
| `/` | Service page: engine health, model summary, simulation log |
| `/viewer/` | React twin: digital twin, HVAC schematic, **Models & sources**, Guideline 14 |
| `/docs` | Every endpoint, ready to try |
| `/health` | Engine state and active runs |
| `/api/calibration/guideline14` | The 365-day result of the same model as JSON |
| `/api/model/heat-transfer` | Global heat-transfer settings, their IDF or EnergyPlus 26.1 default source, and the live timestep |

The heat-transfer endpoint reports global settings for the current working IDF. Zone and surface overrides may take precedence. The declared zone timestep can differ from the live worker's one-minute timestep.

To use it from other computers, set `TWIN_BIND=0.0.0.0`, and set tokens first: **without them everybody who reaches the port may change models and runs.** [OPERATIONS.md](OPERATIONS.md) has roles, settings, upgrade steps and the origin rule for viewers on another host.

Bring in your own building under **Models & sources, Import & check**. [PHYSICS.md](PHYSICS.md) explains the way from a proposal to an active model, the physics settings and the experiments.

The service page (`/`), the same React build at [`/viewer/`](viewer/README.md) on this container, and the Normal Framework [`energyplus-twin`](../demystifying-modelica-boptest-cdl/labs/tutorial10/README.md) static app all call this HTTP API. Rebuild the viewer with [`energyplus-twin/viewer`](viewer/README.md) and redeploy Docker or the edge app to refresh the UI. Open [`openapi.yaml`](openapi.yaml) or `/docs` for the full spec.

### Demo HTTP API (agents and scripts)

| Method and path | Purpose |
| --- | --- |
| `GET /api/demo` | One JSON bundle: models, controller choices, Chicago weather, engine health, viewer hints |
| `GET /api/controllers` | Controller catalog and optional compose sidecar probe |
| `GET /health` | Short health plus weather location and which thermostat each viewer uses |
| `GET /api/models` | List models (one built-in house) |
| `POST /api/runs` | Start a run; set `controller_id` and `fan_mode` |
| `GET /api/runs/{run_id}` | Status, progress, and `controller` (id, label, `runs_on`) |
| `POST /api/runs/{run_id}/stop` | Stop one run |
| `POST /api/runs/reset` | Stop every active run |
| `GET /api/runs/{run_id}/values` | Latest or ranged point values |
| `POST /api/runs/{run_id}/inputs` | Setpoints and overrides (`Idempotency-Key` required) |

Writables such as `heating_setpoint_c` and `cooling_setpoint_c` map to EnergyPlus actuators (see [`model/io_map.json`](model/io_map.json)). Refresh them on your step interval; if a client stops posting, overrides go stale and the IDF schedules resume. Optional `control_owner` on create plus header `X-Control-Owner` on `inputs`, `advance`, and `stop` gives one controlling client per run. Remote hosting can set env `TWIN_API_KEY`; mutating routes then need `Authorization: Bearer …`. The service does not run CDL or FMU loops internally — use [`examples/edge_client.py`](examples/edge_client.py), [`examples/cdl_controller.py`](examples/cdl_controller.py), the [Lesson 10 hook](https://github.com/normalframework/nf-hvac-functional-test/blob/main/app/nf_app/hooks/eplus_twin.js), or [`fmu/README.md`](fmu/README.md).

~~~bash
# Agent bootstrap JSON (also GET /api/agent)
curl -s http://127.0.0.1:5010/api/agent | jq .

curl -s http://127.0.0.1:5010/api/demo | jq .

# Near real time: default step 60 s (override TWIN_STEP_SECONDS)
curl -s -X POST http://127.0.0.1:5010/api/runs -H 'Content-Type: application/json' \
  -d '{"clock_mode":"realtime","duration_s":86400,"inputs":{"heating_setpoint_c":21,"cooling_setpoint_c":24}}'

# Fast batch day for checks
curl -s -X POST http://127.0.0.1:5010/api/runs -H 'Content-Type: application/json' \
  -d '{"clock_mode":"batch","duration_s":86400,"config":{"start_at":"01-15","steps_per_second":120},
       "inputs":{"heating_setpoint_c":21,"cooling_setpoint_c":24}}'

curl -s -X POST http://127.0.0.1:5010/api/runs/reset | jq .
~~~

`controller_id` on `POST /api/runs` is legacy metadata for viewers and scripts; physics and control separation are unchanged. See `GET /api/controllers` and [AGENTS.md](AGENTS.md) (`GET /api/agent`).

### Who runs what

The **twin host** is a computer that runs Docker and the `twin` service (EnergyPlus 26.1, port 5010). The **edge device** is where you open the browser twin and, in the bench setup, where Normal Framework runs the CDL hook. EnergyPlus never runs on the edge device; it only talks over HTTP and JSON.

| Piece | Where it runs (implemented today) | Code |
| --- | --- | --- |
| Building physics, heat pump, fans | Twin host: EnergyPlus in the `twin` container | [`twin_server/eplus_worker.py`](twin_server/eplus_worker.py), [`model/house.idf`](model/house.idf) |
| Weather | Twin host: Chicago O'Hare TMY3 EPW bundled with EnergyPlus in the image | [`data/guideline14.json`](data/guideline14.json) (`USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw`), [`Dockerfile`](Dockerfile) |
| Unattended control on the edge device, simulated outputs only | Normal Framework schedule | [`edge/`](edge/README.md) |
| Control logic (CDL, timers, FMU, BACnet) | Edge or any host that can reach the twin API | [`examples/edge_client.py`](examples/edge_client.py), [`controller/thermostat_core.js`](controller/thermostat_core.js) + [`eplus_twin.js`](https://github.com/normalframework/nf-hvac-functional-test/blob/main/app/nf_app/hooks/eplus_twin.js) |
| React 3D house page | Browser on edge or on the twin host (`/viewer/`) | [`viewer/`](viewer/README.md); Normal Framework app via [`deploy_nf.py`](https://github.com/normalframework/nf-hvac-functional-test/blob/main/app/deploy_nf.py) |
| Optional CDL or FMU **HTTP sidecars** | Separate containers (`--profile cdl` / `fmu`) | [`controller/controller_service.py`](controller/controller_service.py), [`docker-compose.yml`](docker-compose.yml), [`fmu/README.md`](fmu/README.md) |
| IDF native thermostat fallback | Twin host when inputs are stale or null | [`model/house.idf`](model/house.idf) |

**Not in Lesson 14:** [Lesson 3](../demystifying-modelica-boptest-cdl/labs/tutorial03/README.md) co-simulation, where Python runs the FMU inside the same process loop as EnergyPlus. Here the FMU profile is a separate HTTP client, like the hook.

| Planned or optional | Status |
| --- | --- |
| Postgres job queue and multiple engine workers | Design only: [`schema.sql`](schema.sql), rest of this README below |
| Live outdoor air from a weather service | Mentioned in [bindings](bindings/README.md); not implemented |
| BACnet bench sensor and relays on the 3D page | Normal Framework only; wiring is [Lesson 10](../demystifying-modelica-boptest-cdl/labs/tutorial10/README.md) + viewer query parameters |

~~~mermaid
flowchart LR
    B[Browser] -->|page and API calls| EDGE
    subgraph EDGE ["Edge device (e.g. Normal Framework)"]
        NF["3D viewer static app"]
        HOOK["eplus-twin hook:<br/>CDL thermostat_core.js"]
        NF --- HOOK
    end
    subgraph HOST ["Twin host (Docker, port 5010)"]
        T["Twin server API"]
        EP["EnergyPlus process<br/>house.idf + Chicago EPW"]
        T --- EP
    end
    HOOK <-->|"HTTP JSON:<br/>zone temp in, setpoints out"| T
    EDGE -.->|optional BACnet| D["Bench sensor / relays"]
    B -->|"service page<br/>/ and /docs"| T
    X["Script, Python controller,<br/>FMU container"] -.->|same HTTP API| T
~~~

Normal Framework is one client of the twin server. The server does not load the hook or BACnet. Without Normal Framework, `docker compose up` and the built-in pages still run the same EnergyPlus model.

### Three clocks

| `clock_mode` | Who moves time | Use |
| --- | --- | --- |
| `realtime` | The server: one simulated minute per real minute (`speed` 1 to 3600) | A live twin beside a real room |
| `batch` | The server, as fast as it can (or `steps_per_second`) | Accelerated daily replay |
| `external` | The client, with `advance` | Your controller, step by step |

The default communication interval is 60 s. A 24-hour run stores 1,440
advances and 1,441 samples including initialization. The Python CDL/FMU
sidecars and NF EnergyPlus hook request and verify 60 s explicitly. Set
`step_seconds` or `TWIN_STEP_SECONDS` for a coarse run. At 600 s, a day
has 144 advances and 145 stored samples, including initialization. EnergyPlus
still advances internally in minute increments.

Here, `step_index` counts completed communication intervals and `sim_time_s` counts simulated seconds. For the house, `heat_call` and `cool_call` adjust the corresponding model setpoint by 2 K when asserted. A zero requests the low heating or high cooling limit (5 or 45 °C). These simulated setpoints do not guarantee physical relay state. A null releases that layer, and omission retains the previous value. An explicit unit enable takes priority over a generated enable. To change modes, clear the old call and assert the new one together.

EnergyPlus runs in its own process, so the server answers while a run is going: poll `GET /api/runs/{run_id}` for the model time, `progress_pct` and `eta_s`.

~~~bash
curl -s -X POST http://127.0.0.1:5010/api/runs -H 'Content-Type: application/json' \
  -d '{"clock_mode": "batch", "config": {"start_at": "01-15"}, "inputs": {"heating_setpoint_c": 21, "cooling_setpoint_c": 23}}'
~~~

Writable points: `heating_setpoint_c`, `cooling_setpoint_c`, `unit_enable` and `fan_override`. A `null` gives a point back to the model.

**Bring your own controller.** [`examples/cdl_controller.py`](examples/cdl_controller.py) is the Lesson 2 thermostat as a client of the server, in standard-library Python. [Lesson 10](../demystifying-modelica-boptest-cdl/labs/tutorial10/README.md) does the same from inside a building platform. The server can not tell the two apart.

### One controller, shared by every client

The CDL thermostat is written once, in [`controller/thermostat_core.js`](controller/thermostat_core.js): the hysteresis, the setpoint margins, the setpoint limits and the check that the unit follows the call. Nothing in it knows about Normal Framework, BACnet or HTTP.

| Client | How it gets the same controller |
| --- | --- |
| Normal Framework hook [`eplus_twin.js`](https://github.com/normalframework/nf-hvac-functional-test/blob/main/app/nf_app/hooks/eplus_twin.js) | The source loads `thermostat_core.js`. [`deploy_nf.py`](https://github.com/normalframework/nf-hvac-functional-test/blob/main/app/deploy_nf.py) bundles that file into the packaged hook, so Normal Framework still gets one self-contained file |
| [`examples/cdl_controller.py`](examples/cdl_controller.py) | Runs [`controller/controller_service.py`](controller/controller_service.py), the same loop in standard-library Python |
| A compiled Modelica/CDL FMU | The same service with `--backend fmu`, in its own small container. The FMU decides the call; the margins and the unit check stay the shared ones |

~~~bash
cd energyplus-twin
docker compose up --build                     # twin server API and service page on port 5010
docker compose --profile cdl up --build       # also controller-cdl: one fast day, then it prints PASS and stops
docker compose --profile fmu up --build       # also controller-fmu: the same, decided by fmu/controller.fmu
~~~

The controller containers are clients of the twin over HTTP, like any other. They are not part of the twin image, which keeps its one IDF and its size. Put a compiled controller FMU in [`fmu/`](fmu/README.md) as `controller.fmu`; FMU files are not kept in the repository. Without Normal Framework, `controller_service.py --serve` offers the same decisions over HTTP (`GET /health`, `POST /step`).

**Drift check.** [`controller/vectors.json`](controller/vectors.json) holds golden steps: heating and cooling calls, holds inside the band, switching off, fan auto and on, and the unit check. From the repository root:

~~~bash
python -m unittest tests.test_controller_parity -v
# In the prepared nf-hvac-functional-test workspace
node --test tests/js/controller_parity.test.js
~~~

They run the vectors through `thermostat_core.js`, the source hook, the hook packaged by `deploy_nf.py --package-only` (and check that it holds the shared file once) and `controller_service.py`, also over `POST /step`. A change in one copy that the others do not follow fails here.

### One IDF, and only one

**The image has a single EnergyPlus model: [`model/house.idf`](model/house.idf).** It is the calibrated [Lesson 0](../demystifying-modelica-boptest-cdl/labs/tutorial00/README.md) little house, solved with **Chicago O'Hare TMY3** weather (`USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw`, see [`data/guideline14.json`](data/guideline14.json)). The container holds no other IDF or EPW. Please do not add a second one for a new controller, setpoint or client.

| You want to change | Change this, not the IDF |
| --- | --- |
| Setpoints, fan, unit on or off | `POST /api/runs/{run_id}/inputs` |
| Control sequence (CDL, PID, FPT) | Your client: [`examples/cdl_controller.py`](examples/cdl_controller.py) or the [Lesson 10 hook](https://github.com/normalframework/nf-hvac-functional-test/blob/main/app/nf_app/hooks/eplus_twin.js) |
| A sensor or actuator the API should offer | The tables in [`eplus_worker.py`](twin_server/eplus_worker.py), which use `get_variable_value`, `get_actuator_handle` and `set_actuator_value` of the EnergyPlus Python API |
| More zones or units, a Modelica FMU, another engine | An adapter behind [`EngineAdapter`](adapter_contract.py). More zones belong in this same IDF, scored again |
| The building itself | This IDF, through Lesson 0; then `python -m twin_server.guideline14` scores it again |

[`data/guideline14.json`](data/guideline14.json) locks the bundled file by SHA-256 and the server never writes it. Edits made through the API are revisions in the model store, see [Model revisions and recovery](#model-revisions-and-recovery). A test fails when a second bundled IDF appears.

The live house and the Guideline 14 result therefore use the same file. Each run gets a temporary copy in which only the time step (60 s in place of 15 min) and the start date change and the report requests are left out; a full year at 60 s still passes the monthly limits.

| Lesson 0 model, 365 days | NMBE | CV(RMSE) | Monthly limit 5 % / 15 % |
| --- | --- | --- | --- |
| Calibrated | 0.07 % | 2.76 % | pass |
| Same, 60 s steps | −0.06 % | 2.83 % | pass |
| Before calibration | −58.0 % | 60.5 % | fail |

What this does not show: the bills are the made-up example bills of Lesson 0, not a real building. There are no hourly bills, so the hourly limits (10 % / 30 %) are not scored. The solved house is a simple box without a window; the 3D drawing is the Lesson 1 house with a gable roof.

### Model revisions and recovery

| Data | Where | Written by |
| --- | --- | --- |
| Scored original | `model/house.idf` in the image or checkout | Only `python -m twin_server.guideline14`; read-only for the container user |
| Published versions, candidates, publication log, active revision | `TWIN_MODEL_DB`: `/data/models.db` in the container, `data/model_workspace/models.db` in a checkout | The server and the CLI |
| Runs, samples, idempotency answers | `TWIN_DB`: `/data/twin.db` in the container, memory when unset | The server |

Both databases sit on the `twin-data` volume, so revisions stay when the container is replaced. `docker compose down -v` deletes them. They are two files on purpose: runs can be dropped without touching a model, with `model-init --discard-runs` while the server is stopped. It moves every part of the run database to a folder `set-aside-<time>`; do not move the files by hand, because the last runs can be in `twin.db-wal`. The volume must belong to the container user `twin`; put it on a local disk, because SQLite locks are unreliable on network shares.

- **Publication is all or nothing.** Text is stored under its SHA-256 and the new active revision is one SQLite transaction. A crash or a full disk leaves the earlier revision active. The log only grows; a revert is a new revision. A stored copy is compared before it is used again, so a damaged one is never published.
- **Stale edits.** `GET /api/model/history` returns `active_token`. Send it as `If-Match-Version` (CLI `--if-version`) on apply, revert or a new candidate, and an edit based on an older model gets `412`. Treat it as opaque: revision numbers can repeat after a restore, tokens do not. Without the header the last writer wins.
- **Candidates.** `POST /api/model/candidates` stores text without using it. `POST /api/model/candidates/{id}/publish` makes it active, or answers `412` when another model was published or a backup was restored since. The checks are still structural; a candidate is not simulated first.
- **Runs keep their model.** A run is tied to the active version when it is created and reports `model_sha256`. An edit stops the runs that were created before it and use another model; it lists them in `stopped_runs`, or in `still_stopping` when one has not confirmed in time. An unchanged model stops nothing; use `POST /api/runs/reset` for that. Weather, point map and engine build are not pinned yet.
- **Nothing is deleted by itself.** `model-prune` lists versions beyond the newest 20 and removes them with `--yes`. The active and scored models, candidates and the models of all stored runs always stay.
- **Damage and mix-ups are errors.** At start the server checks every hash and record, that the store is the one this run database belongs to, and that it has the model of every stored run. Otherwise it stops with a message and changes neither file. It never falls back to the bundled house. While running, `/health` answers `503`.

#### Backup and restore

The two databases belong together, so back them up as a pair. Use one run database with one model store. It serves one server at a time; a second server is refused, because it would mark the running jobs of the first as lost. The commands work from `energyplus-twin/`; a backup is safe while the server runs.

~~~bash
docker compose exec twin python -m twin_server.cli model-status
docker compose exec twin python -m twin_server.cli model-backup /data/backup-1 --with-runs
docker compose exec -T twin tar -cf - -C /data backup-1 | tar -xf -   # copy to this computer

# Restore: stop the server, check, then replace. Present files stay as *.replaced-<time>.
docker compose stop twin
docker compose run --rm twin python -m twin_server.cli model-restore /data/backup-1 --dry-run
docker compose run --rm twin python -m twin_server.cli model-restore /data/backup-1 --replace
docker compose up -d twin
~~~

For a new computer or volume, bring the copy back first, then run the restore commands above:

~~~bash
tar -cf - backup-1 | docker compose run --rm -T twin tar -xf - -C /data
~~~

| Situation | What happens |
| --- | --- |
| Backup of the models only (without `--with-runs`) | Restored when it has the model of every stored run; their pins are rebuilt. Otherwise refused, naming the runs |
| Backup of another store, or stored runs would lose their model | Refused. `--accept-loss` restores anyway and marks those runs with `model_missing` |
| The server or another command still uses the databases | Refused |
| The run database is empty, damaged, another kind of file or belongs to another store | Refused, also with `--accept-loss`. A valid one without any run is fine |
| The restore is interrupted | Before the replacement is decided, nothing has changed. After that the server refuses to start until you choose `--resume` or `--abort`, see below |
| `twin.db` is gone or empty although the store knows runs | The server refuses to start. Restore a pair, or go on without the earlier runs with `model-init --discard-runs`. The same message can appear when you set `TWIN_DB` for the first time after a server without it was killed |
| `models.db` is gone and there is no backup | `model-init --discard-missing` starts again from the scored house and marks the runs whose model is lost |
| A valid store of another twin lies in this place | Refused. To use it on purpose, make a backup of it with `model-backup` and restore that with `--replace --accept-loss` |

##### When a restore was interrupted

Before it replaces anything, a restore writes `models.db.restoring` with the size and SHA-256 of every new and old file. While that record exists, no server and no command opens the databases. Both ways on check every file first, also the safety copies, and change nothing when one is wrong; both can be repeated when they are interrupted themselves.

~~~bash
docker compose stop twin
docker compose run --rm twin python -m twin_server.cli model-restore --resume --dry-run   # what it would do; or --abort --dry-run
docker compose run --rm twin python -m twin_server.cli model-restore --resume             # complete the restore
docker compose run --rm twin python -m twin_server.cli model-restore --abort              # or put back the exact files from before
~~~

If a prepared file is damaged or missing, `--resume` says so. Use `--abort`, then restore again from the backup.

**When a restore can not be completed** either way, because the old copies are damaged too, the record is unreadable, or something changed a file in between, do not delete or move anything by hand. Restore a paired backup with `--set-aside`. It moves every file of both databases to a new folder `set-aside-<time>` beside them, and it blocks every start until the backup is in place:

~~~bash
docker compose stop twin
docker compose run --rm twin python -m twin_server.cli model-restore /data/backup-1 --set-aside
~~~

Restore only with this command. It checks the runs, and it ends old edit tokens and candidates: a candidate from before a restore must be staged again. A backup file copied over `models.db` by hand is refused. To undo a restore, give it the files it kept aside: `model-restore /data/models.db.replaced-<time> --runs /data/twin.db.replaced-<time> --replace`. Leave out `--runs` when only the models were replaced.

#### Upgrade from a version without a model store

Older versions kept edits inside the container. **Copy them out before the old container is removed or recreated, including by `docker compose up --build`. Nothing can recover them afterwards.** A stopped container still has them.

~~~bash
mkdir old-model
docker compose stop twin
docker compose cp twin:/app/energyplus-twin/data/model_workspace - | tar -xf - -C old-model
docker compose cp twin:/app/energyplus-twin/model/house.idf - | tar -xf - -C old-model

docker compose build twin
docker compose run --rm -v "$PWD/old-model:/old:ro" twin python -m twin_server.cli model-import /old/model_workspace /old/house.idf --dry-run
docker compose run --rm -v "$PWD/old-model:/old:ro" twin python -m twin_server.cli model-import /old/model_workspace /old/house.idf
docker compose up -d twin
~~~

The import checks every file against its SHA-256 and changes nothing when one is missing or different, also when it is repeated. Repeating a complete import does nothing, and a store that already has other edits is refused. Skip it when the model was never edited: an existing volume that holds only `twin.db` starts with the scored house and keeps its runs. In a checkout, edits found in the old files are imported on the first start; the old files stay, and `model/house.idf` can then be put back with `git restore`.

**Roll back.** Save the active text first with `curl -s http://127.0.0.1:5010/api/model/idf -o active.idf`. Finish or abort an interrupted restore before you go back; an older image does not know the record. It also ignores `models.db`, so apply that file there again. The store stays on the volume for the next upgrade. Runs made on the older image have no record of their model; `model-status` counts them.

[`examples/persistence_check.py`](examples/persistence_check.py) repeats all of this except the import on containers and volumes of its own. CI runs it.

### This server or BOPTEST?

| | This twin server | [BOPTEST](../demystifying-modelica-boptest-cdl/labs/tutorial09/README.md) |
| --- | --- | --- |
| Model | One readable IDF that you can edit and score again, locked by SHA-256 | Packaged test cases, each a compiled Modelica FMU; changing one means building a new case |
| Match to a building | Guideline 14 score on the same file that runs live | The cases are reference buildings, not fitted to your bills |
| Control access | EnergyPlus actuators that you choose, behind plain point names | The inputs and overwrite blocks each case offers |
| Clock | Live minute, fast day, or step by step | Step by step |
| Set-up | One container; the same HTTP API for any client, also beside Normal Framework | A web service with workers and storage, its own HTTP API |
| Fast dynamics (valves, dampers, pressure, PID tuning) | Weak: one-minute steps, near steady-state equipment | **Better:** Modelica solves them in continuous time |
| Comparing controllers between teams | Not made for it | **Better:** fixed scenarios, forecasts and standard KPIs |

Use this server for a twin of one building that you calibrate. Use BOPTEST to compare controllers fairly, or when seconds matter. A Modelica FMU could sit behind the same `EngineAdapter` later; that adapter is not written.

### From here to the full design

| Now | Full design | What stays the same |
| --- | --- | --- |
| SQLite behind `Repository` in [`store.py`](twin_server/store.py) | Postgres with [`schema.sql`](schema.sql) | The API |
| Model revisions in [`model_store.py`](twin_server/model_store.py) | Shared content store | Version ids and hashes |
| One thread for each run in [`runner.py`](twin_server/runner.py) | Workers that claim jobs with leases | `EngineAdapter` |
| One built-in EnergyPlus model | Any registered model and engine | Runs, points, values, inputs |

A restart of the server ends its runs; they are then marked `lost` and their values stay.

The rest of this page is the long-term Postgres and worker design.

## Files in this folder

| File | What it is | Runnable? |
| --- | --- | --- |
| [`README.md`](README.md) | This design | Reading |
| [`schema.sql`](schema.sql) | Postgres DDL: assets, models, point schemas, runs, job queue, idempotency keys, overrides, time series, events, workers | Yes: `psql -v ON_ERROR_STOP=1 -f schema.sql` (PostgreSQL 13+) |
| [`openapi.yaml`](openapi.yaml) | OpenAPI 3.1 description of the HTTP/JSON API | The server implements all of it except `/api/workers` |
| [`twin_server/`](twin_server), [`docker-compose.yml`](docker-compose.yml) | The lean server | Yes: `docker compose up --build` |
| [`model/house.idf`](model/house.idf) | The only IDF | Written by `python -m twin_server.guideline14` |
| [`data/guideline14.json`](data/guideline14.json) | Stored 365-day result and SHA-256 of the IDF | Rebuild with `python -m twin_server.guideline14` after Lesson 0 |
| [`adapter_contract.py`](adapter_contract.py) | `EngineAdapter` protocol, dataclasses and a tiny example adapter | Yes: `python energyplus-twin/adapter_contract.py` |
| [`controller/`](controller/thermostat_core.js) | The shared CDL thermostat, its Python service and golden vectors | Yes: `python energyplus-twin/controller/controller_service.py --run` |

## Architecture

~~~mermaid
flowchart LR
    C[Clients: dashboards, controllers, scripts, notebooks] -->|HTTP/JSON| API
    subgraph CP [Control and data plane: engine-agnostic]
        API[REST API + OpenAPI]
        API --> PG[(Postgres)]
    end
    subgraph PG2 [Postgres tables]
        M[assets, models, model_points]
        R[runs, run_points]
        J[run_jobs: lease queue]
        I[idempotency_keys]
        O[overrides, override_history]
        V[point_values]
    end
    PG --- PG2
    W1[Worker: adapter A] -->|claim / heartbeat / complete| J
    W2[Worker: adapter B] -->|claim / heartbeat / complete| J
    W3[Worker: adapter C] -->|claim / heartbeat / complete| J
    W1 --> E1[Engine or data source A]
    W2 --> E2[Engine or data source B]
    W3 --> E3[Engine or data source C]
    W1 -->|points, values, events| PG
    W2 -->|points, values, events| PG
    W3 -->|points, values, events| PG
~~~

Three layers, each replaceable:

1. **Control and data plane (API + Postgres).** Accepts requests, stores models, runs, inputs and values, and queues jobs. It never loads an engine. `engine` and `engine_version` are opaque labels used only to route a job to a worker that advertises the same pair.
2. **Workers.** Claim jobs from `run_jobs`, hold a lease, and call an adapter. A worker runs one adapter and one pinned runtime, usually one process per active run.
3. **Engine adapters.** Translate the contract calls into whatever the engine or data source needs.

## HTTP/JSON API

All twin resources are under `/api` (for example `/api/runs`, `/api/demo`). Mutating requests accept an `Idempotency-Key` header; `POST /api/runs/{run_id}/inputs` requires one.

| Method and path | Purpose | Success |
| --- | --- | --- |
| `POST /api/models` | Register a model artifact: name, `engine`, `engine_version`, `sha256`, optional point schema and adapter config | `201` |
| `GET /api/models` | List models, filter by `engine` and `engine_version` | `200` |
| `POST /api/runs` | Create a run for a model and queue its `start` job | `202` |
| `GET /api/runs/{run_id}` | Status, `sim_time_s`, `step_index`, `version`, worker and lease | `200` |
| `POST /api/runs/{run_id}/advance` | Queue one or more steps (external clock), with optional inputs | `202` |
| `POST /api/runs/{run_id}/stop` | Queue a `stop` job | `202` |
| `GET /api/runs/{run_id}/points` | Point schema of the run: direction, type, unit, writable | `200` |
| `GET /api/runs/{run_id}/values` | Latest values, or a time range by `from`, `to`, `point`, `source` | `200` |
| `POST /api/runs/{run_id}/inputs` | Set or release writable inputs (setpoints, overrides); `null` releases | `200` |
| `POST /api/workers/jobs/claim` | Worker claims the next queued job for its adapter | `200`, or `204` if none |
| `POST /api/workers/jobs/{job_id}/heartbeat` | Extend the lease of a claimed job | `200`, or `409` if the lease was lost |
| `POST /api/workers/jobs/{job_id}/complete` | Report a job `done` or `failed` | `200`, or `409` if the lease was lost |

Queued work returns `202` because the engine runs in a worker. Clients poll `GET /api/runs/{run_id}` or read values. A server can add server-sent events later without changing these resources.

Safety rules:

- **Idempotency.** The first request with a key stores its response in `idempotency_keys`. A retry with the same key and the same body returns the stored response. The same key with a different body returns `409`.
- **Optimistic concurrency.** `GET /api/runs/{run_id}` returns `version`. A client may send `If-Match-Version`; if `runs.version` moved on, the write is refused with `412`.
- **Ordering.** A partial unique index allows at most one queued or claimed job of each kind per run, so two advances cannot race.
- **Leases.** A worker result is accepted only with the current `lease_token`, so a worker that lost its lease cannot overwrite newer state.

### Example payloads

Create a run:

~~~json
POST /api/runs
Idempotency-Key: 5f0c-run-001

{"model_id": "7d4c1a52-0d7e-4a53-9a51-2f6f1f0b8e11", "step_seconds": 60, "clock_mode": "external"}
~~~

~~~json
HTTP/1.1 202 Accepted

{
  "run_id": "0b9e6d1c-5f0a-4c57-8f8e-6a1d2c3b4a59",
  "model_id": "7d4c1a52-0d7e-4a53-9a51-2f6f1f0b8e11",
  "status": "created",
  "clock_mode": "external",
  "step_seconds": 60,
  "sim_time_s": 0,
  "step_index": 0,
  "version": 0
}
~~~

Set an input, then release it:

~~~json
POST /api/runs/0b9e6d1c-5f0a-4c57-8f8e-6a1d2c3b4a59/inputs
Idempotency-Key: 5f0c-input-004
If-Match-Version: 4

{"inputs": {"u": 0.5}}
~~~

~~~json
HTTP/1.1 200 OK

{"run_id": "0b9e6d1c-5f0a-4c57-8f8e-6a1d2c3b4a59", "version": 5, "overrides": {"u": 0.5}}
~~~

~~~json
{"inputs": {"u": null}}
~~~

Advance and read values:

~~~json
POST /api/runs/0b9e6d1c-5f0a-4c57-8f8e-6a1d2c3b4a59/advance

{"steps": 1, "inputs": {"u": 1.0}}
~~~

~~~json
GET /api/runs/0b9e6d1c-5f0a-4c57-8f8e-6a1d2c3b4a59/values?point=y&source=engine

[{"point_name": "y", "ts": "2026-01-01T00:03:00Z", "source": "engine", "value": 0.2592}]
~~~

The point names `u` and `y` belong to the example adapter. Real names come from each model's point schema.

## Engine adapter contract

Every adapter implements the same calls, defined as a `typing.Protocol` in [`adapter_contract.py`](adapter_contract.py):

| Call | Meaning |
| --- | --- |
| `start(run_config) -> state` | Load the model and return the initial state |
| `advance(state, dt, inputs) -> StepResult` | Move the run forward by `dt` seconds with `inputs` applied |
| `read_points(state) -> {name: value}` | Current values of all points |
| `write_points(state, overrides)` | Set writable points; `None` releases an override |
| `stop(state)` | Release engine resources; safe to call twice |
| `health() -> Health` | Whether the engine runtime is usable on this worker |
| `points() -> [PointSpec]` | Point schema the adapter exposes after `start` |

The worker maps jobs to calls: `start` to `start()`, `advance` to `write_points()` for stored overrides then `advance()`, `apply_inputs` to `write_points()`, and `stop` to `stop()`. After each step it writes `read_points()` into `point_values`.

### Example pluggable adapters

The core schema and API treat every row below the same way. Only the worker's adapter changes.

| Adapter | Model artifact | `advance` does | `write_points` does | Clock |
| --- | --- | --- | --- | --- |
| EnergyPlus Python API | Input file + weather file | Steps the simulation through callbacks | Sets actuator values | External or batch |
| BOPTEST | Test case in its container | Calls the test case `advance` | Sends `_u` + `_activate` inputs | External |
| Modelica / FMU | FMU | Steps the FMU (for example with FMPy) | Sets FMU inputs | External or batch |
| CDL / pybog | CDL sequence translated to Python | Evaluates one controller step | Sets sequence inputs | External |
| Offline CSV / Parquet replay | Recorded file | Returns the next recorded rows | Usually read-only; records requested inputs | Replay of recorded time |
| Live BAS / Normal Framework connector | Connector configuration and point map | Reads the latest live values at each tick | Writes allowed setpoints through the connector | Real time |

A replay adapter or a live connector is not a simulator, yet both fit: a "run" is any process that produces point values over time and accepts inputs.

## Postgres as the system of record

| Table | Holds |
| --- | --- |
| `assets` | Anything that can have a twin; `kind` is free text |
| `models`, `model_points` | Model artifacts indexed by SHA-256, their adapter labels, and declared points |
| `runs`, `run_points` | One execution of a model, its status, time, `version`, worker lease, and point schema |
| `run_jobs` | Durable job queue with leases |
| `idempotency_keys` | Stored responses for retried requests |
| `overrides`, `override_history` | Current mutable inputs and an audit log of changes |
| `point_values` | Time series by run, point, time and `source` (`engine`, `measured`, `input`, `override`) |
| `run_events`, `workers` | Lifecycle and worker audit trail, registered workers |
| `residuals` (view) | Engine minus measured values at the same run, point and time |

### Claiming a job

~~~sql
UPDATE run_jobs
SET state = 'claimed',
    claimed_by = $1,
    lease_token = gen_random_uuid(),
    lease_expires_at = now() + make_interval(secs => $4),
    attempts = attempts + 1
WHERE job_id = (
    SELECT job_id FROM run_jobs
    WHERE state = 'queued' AND engine = $2 AND engine_version = $3
      AND not_before <= now()
    ORDER BY priority DESC, job_id
    FOR UPDATE SKIP LOCKED
    LIMIT 1
)
RETURNING job_id, run_id, kind, payload, lease_token, lease_expires_at;
~~~

`FOR UPDATE SKIP LOCKED` lets many workers claim at once: each skips rows another worker has locked, so no job is claimed twice. The returned `lease_token` must be sent with every heartbeat and completion.

### Heartbeats, completion and reclaiming

A heartbeat extends the lease only if the worker still holds it:

~~~sql
UPDATE run_jobs
SET lease_expires_at = now() + make_interval(secs => $4)
WHERE job_id = $1 AND claimed_by = $2 AND lease_token = $3
  AND state = 'claimed' AND lease_expires_at >= now()
RETURNING lease_expires_at;
~~~

Completion checks the same three things, so a late result from a worker whose lease expired is rejected. If a worker dies, its lease runs out and a periodic statement requeues the job, or fails it after `max_attempts`:

~~~sql
UPDATE run_jobs
SET state = CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'queued' END,
    claimed_by = NULL,
    lease_token = NULL,
    lease_expires_at = NULL,
    finished_at = CASE WHEN attempts >= max_attempts THEN now() END
WHERE state = 'claimed' AND lease_expires_at < now()
RETURNING job_id, run_id, kind, state;
~~~

A requeued `advance` may already have moved the engine. Before stepping again, the worker compares the engine time with `runs.step_index`; if the step already happened, it records the job as done instead of stepping twice. Runs whose worker lease expired are marked `lost` and can be restarted or replayed from stored inputs.

### Residuals

~~~sql
SELECT point_name,
       count(*)                        AS n,
       avg(residual)                   AS bias,
       sqrt(avg(residual * residual))  AS rmse
FROM residuals
WHERE run_id = $1
GROUP BY point_name
ORDER BY point_name;
~~~

### Operational notes

- **Transactions.** Creating a run inserts the `runs` row, its `start` job, the idempotency record and a `run_events` row in one transaction. Workers write step values, the new `sim_time_s` and `step_index`, and job completion in one transaction.
- **Waking workers.** Workers can poll, or the API can `NOTIFY` a channel per `(engine, engine_version)` after enqueueing; `LISTEN/NOTIFY` is only a wake-up hint, the queue stays in the table.
- **Retention.** Delete expired `idempotency_keys` (`expires_at < now()`), and trim finished `run_jobs` and old `run_events` after a chosen period. Keep `point_values` per project policy.
- **Partitioning.** When `point_values` grows large, declare it `PARTITION BY RANGE (ts)` (for example monthly) and drop old partitions instead of deleting rows. The primary key already starts with `run_id`, so queries for one run stay selective. TimescaleDB hypertables are an optional alternative.
- **Storage of artifacts.** Model bytes live in content-addressed storage named by SHA-256; Postgres stores the hash and URI.
- **Isolation.** One process per active run keeps engine crashes and global state away from the API. Each `(engine, engine_version)` worker pool uses its own pinned runtime.

## Trade-offs

- **Partly built.** The lean server covers models, runs, points, values and inputs for one engine. The Postgres store, the job queue and separate workers are design only.
- **Adapters differ in capability.** A replay file cannot accept every input a simulator can. Adapters report writable points in their point schema, and the API rejects writes to others with `422`.
- **External clocks need clients that tick.** Real-time pacing needs a scheduler that calls `advance` or a `realtime` clock mode in the worker.
- **Replay after loss costs time.** Deterministic adapters can replay from stored inputs; adapters connected to live systems cannot, and report `lost`.

## Roadmap

1. Done in the lean server: runs, points, values, and inputs with idempotency keys and versions, with one adapter.
2. Put a Postgres repository on `schema.sql` behind the same interface.
3. Add `run_jobs`, leases, heartbeats and reclaim, with one worker.
4. Add a second adapter behind the same contract, for example a replay adapter beside a simulator adapter.
5. Add measured values and residual queries, then more workers only if needed.
