# Lesson 14 · Architecting a Postgres-native digital twin (design)

[Course home](../../README.md) | [Previous: Lesson 13](../tutorial13/README.md)

> **This lesson is a design, not an implementation.** Nothing in this folder runs yet. It describes the service we would build next: a thin FastAPI control plane, worker processes that claim jobs from Postgres, and Postgres as the only data store.

The goal is the course goal: twins of **any building type**, driven by **our own** control logic, including Modelica and CDL, with measured data and residuals kept in Postgres. The design allows **many buildings at once** and **several simulator versions side by side**, but the MVP starts with **one server and a small number of buildings**. [Lesson 13](../tutorial13/README.md) explains why we take ideas from Alfalfa instead of building on it.

## Architecture

~~~mermaid
flowchart LR
    PG_IN[(Postgres telemetry per building_id)] -->|measured rows| API
    subgraph CP [Control plane, engine-agnostic]
        API[FastAPI REST and OpenAPI]
        JOBS[(run_jobs in Postgres)]
        API -->|enqueue step or start| JOBS
    end
    subgraph PA [Worker pool: runtime pinned to energyplus 26.1.0]
        A1[Run subprocess: building A]
        A2[Run subprocess: building B]
    end
    subgraph PB [Worker pool: runtime pinned to energyplus 24.2.0]
        B1[Run subprocess: building C]
    end
    subgraph PF [Worker pool: runtime pinned to fmpy fmi2]
        F1[Run subprocess: Modelica or CDL FMU]
    end
    JOBS -->|claim FOR UPDATE SKIP LOCKED by engine, engine_version| PA
    JOBS -->|claim| PB
    JOBS -->|claim| PF
    STORE[(Content-addressed model files on disk, SHA-256)] --> PA
    STORE --> PB
    STORE --> PF
    SEM[ASHRAE 223P / Brick Turtle + SHACL] -->|point bindings| API
    PA -->|outputs, lease heartbeat| PG[(Postgres + optional TimescaleDB)]
    PB -->|outputs| PG
    PF -->|outputs| PG
    PG_IN --> RES[Residual SQL: sim - measured]
    PG --> RES
    API -->|SSE or WebSocket| UI[Viewer or dashboard]
~~~

## Control plane: FastAPI

FastAPI is a thin Python REST service with OpenAPI docs. It accepts requests, records them in Postgres and enqueues jobs. It never runs a simulator itself and does not know which engine a run uses.

| Method and path | Purpose |
| --- | --- |
| `POST /buildings`, `GET /buildings` | Register or list buildings of any type |
| `POST /models` | Upload an `.idf` + `.epw`, an `.fmu`, or a `.ttl` binding file for a building. Store by SHA-256 and record `engine` and `engine_version` |
| `GET /models` | List stored models |
| `POST /runs` | Create a run from a model, with a start time, step size and clock mode |
| `GET /runs/{id}` | Run status, simulation time, assigned worker and error text |
| `POST /runs/{id}/advance` | Queue one step (external clock) |
| `GET /runs/{id}/points` | List points with type (input, output) and units |
| `GET /runs/{id}/points/values` | Read current values |
| `PUT /runs/{id}/points/values` | Set overrides. `null` releases an override |
| `GET /runs/{id}/residuals` | Residuals (simulated minus measured) for mapped points |
| `POST /runs/{id}/stop`, `DELETE /runs/{id}` | Stop and remove a run |
| `GET /runs/{id}/stream` | Optional SSE or WebSocket stream of step results |

## Buildings, models and runs

Every row is keyed, and nothing is global to one building:

- `building_id` identifies a building of any type: a house, an office, a school.
- `model_id` identifies a model file and carries `engine`, `engine_version` and `sha256`. One building can have several models, for example an EnergyPlus model and an FMU.
- `run_id` identifies one simulation of one model. A building can have several runs at once, for example a live twin and a calibration run.

## Execution isolation and worker pools

- **One subprocess per active run.** EnergyPlus keeps process-global state, so `EnergyPlusAPI` must not run inside the FastAPI event loop. A separate process also isolates crashes, memory growth and each run's simulation clock.
- **Pinned runtime per `(engine, engine_version)`.** Each worker pool runs in its own pinned image or environment, for example `energyplus:26.1.0`, `energyplus:24.2.0` or `fmpy:fmi2`. Versions then coexist without Python environment conflicts, and a model always runs on the version it was prepared for.
- **Stateless workers claim jobs from Postgres.** A worker claims the next queued job for its own `(engine, engine_version)` with `FOR UPDATE SKIP LOCKED`, so two workers never take the same job. `MAX_CONCURRENT_RUNS` caps how many runs one worker host keeps alive.
- **Leases.** A worker that holds a run updates `lease_expires_at` as a heartbeat. If the lease expires, the run is marked lost and can be restarted or replayed by another worker. `LISTEN/NOTIFY` can wake idle workers instead of polling.
- **Scale path.** One worker today, then about 10 concurrent runs on one server, then more worker nodes for 100+ buildings. Workers are stateless apart from the live simulation in memory, so adding nodes means starting more workers that claim from the same table. No Redis, MongoDB or MinIO is needed at any step.

## Why about 10 live-paced twins fit on one server

A live twin paced by an external clock steps only when a tick arrives, for example every 1, 5 or 15 minutes. Between ticks the run waits, so it is mostly idle. The limit on one server is therefore mainly **memory**, because each live run keeps its simulator in memory, rather than CPU. CPU rises in bursts during batch work such as calibration or catching a run up over a long period. Size the server by measuring memory per run for your own models; this lesson does not claim benchmark numbers.

For buildings that tick rarely, a run can be **hibernated**: stopped, with its state saved, and replayed from the last saved point when the next tick arrives. Replaying costs CPU time but frees memory between ticks.

## Two simulator adapters, one interface

Every adapter implements the same six calls: `init`, `advance`, `get_points`, `set_override`, `release_override`, `stop`.

| Adapter | For | Notes |
| --- | --- | --- |
| Direct EnergyPlus Python API (`pyenergyplus`) | Existing `.idf` + `.epw` buildings | Uses `get_actuator_handle` / `set_actuator_value` and variable handles, as in [Lesson 8](../tutorial08/README.md). Takes bare IDF files, which Alfalfa does not |
| Modelica / CDL FMUs through FMPy | Custom control loops and plant models | FMPy is open source, so there is no JModelica or commercial tool lock-in. FMUs exported from OpenModelica can carry runtime-library dependencies; check each FMU on the target platform. [Lesson 2](../tutorial02/README.md) and [Lesson 3](../tutorial03/README.md) already run CDL FMUs with FMPy |

## Single data store: Postgres

Postgres holds buildings, models, runs, jobs, points, values, overrides and residuals. TimescaleDB is an optional extension for time-series tables. There is no MongoDB, Redis, MinIO or InfluxDB.

**Model storage.** Uploaded `.idf`, `.epw`, `.fmu` and `.ttl` files go into a content-addressed directory on disk, named by their SHA-256 hash. The Postgres `models` table indexes them. The same file uploaded twice is stored once.

## Semantics and commissioning layer

ASHRAE 223P / Brick Turtle files, checked with SHACL, bind physical BAS point names to simulation actuator and sensor handles. With that binding, commissioning checks become SQL:

- **Calibration ladder.** Level 1 fuel use, level 2 meters, level 3 BAS sensors, level 4 dynamic response.
- **Residuals.** Simulated minus measured for each bound point, stored per step.
- **Functional performance tests.** Pass or fail queries over overrides, responses and residuals, like the checks in [Lesson 8](../tutorial08/README.md) and [Lesson 12](../tutorial12/README.md).

## Minimal Postgres schema

~~~sql
CREATE TABLE buildings (
    building_id    uuid PRIMARY KEY,
    name           text NOT NULL,
    building_type  text,
    metadata       jsonb NOT NULL DEFAULT '{}',
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE models (
    model_id        uuid PRIMARY KEY,
    building_id     uuid NOT NULL REFERENCES buildings (building_id),
    name            text NOT NULL,
    engine          text NOT NULL CHECK (engine IN ('energyplus', 'fmpy')),
    engine_version  text NOT NULL,
    sha256          char(64) NOT NULL,
    weather_sha256  char(64),
    metadata        jsonb NOT NULL DEFAULT '{}',
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (building_id, sha256, engine, engine_version)
);

CREATE TABLE runs (
    run_id           uuid PRIMARY KEY,
    building_id      uuid NOT NULL REFERENCES buildings (building_id),
    model_id         uuid NOT NULL REFERENCES models (model_id),
    status           text NOT NULL CHECK (status IN ('created', 'ready', 'running', 'hibernated', 'complete', 'error')),
    clock_mode       text NOT NULL CHECK (clock_mode IN ('external', 'timescale', 'realtime')),
    step_seconds     integer NOT NULL CHECK (step_seconds > 0),
    sim_time         timestamp,
    worker_id        text,
    lease_expires_at timestamptz,
    error_log        text,
    created_at       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE run_jobs (
    job_id          bigserial PRIMARY KEY,
    run_id          uuid NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    engine          text NOT NULL,
    engine_version  text NOT NULL,
    kind            text NOT NULL CHECK (kind IN ('start', 'advance', 'stop')),
    state           text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'claimed', 'done', 'failed')),
    claimed_by      text,
    lease_expires_at timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX run_jobs_claim_idx ON run_jobs (engine, engine_version, state, created_at);

CREATE TABLE run_points (
    run_id      uuid NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    point_name  text NOT NULL,
    point_type  text NOT NULL CHECK (point_type IN ('input', 'output')),
    unit        text,
    bas_point   text,
    PRIMARY KEY (run_id, point_name)
);

CREATE TABLE point_values (
    run_id      uuid NOT NULL,
    point_name  text NOT NULL,
    sim_time    timestamp NOT NULL,
    source      text NOT NULL CHECK (source IN ('sim', 'measured')),
    value       double precision,
    PRIMARY KEY (run_id, point_name, sim_time, source),
    FOREIGN KEY (run_id, point_name) REFERENCES run_points (run_id, point_name) ON DELETE CASCADE
);

CREATE TABLE overrides (
    override_id  bigserial PRIMARY KEY,
    run_id       uuid NOT NULL,
    point_name   text NOT NULL,
    value        double precision,
    set_at       timestamptz NOT NULL DEFAULT now(),
    released_at  timestamptz,
    FOREIGN KEY (run_id, point_name) REFERENCES run_points (run_id, point_name) ON DELETE CASCADE
);

CREATE TABLE residuals (
    run_id      uuid NOT NULL,
    point_name  text NOT NULL,
    sim_time    timestamp NOT NULL,
    sim_value   double precision,
    meas_value  double precision,
    residual    double precision GENERATED ALWAYS AS (sim_value - meas_value) STORED,
    PRIMARY KEY (run_id, point_name, sim_time),
    FOREIGN KEY (run_id, point_name) REFERENCES run_points (run_id, point_name) ON DELETE CASCADE
);
~~~

A worker claims its next job like this:

~~~sql
UPDATE run_jobs
SET state = 'claimed', claimed_by = $1, lease_expires_at = now() + interval '60 seconds'
WHERE job_id = (
    SELECT job_id FROM run_jobs
    WHERE state = 'queued' AND engine = $2 AND engine_version = $3
    ORDER BY created_at
    FOR UPDATE SKIP LOCKED
    LIMIT 1
)
RETURNING job_id, run_id, kind;
~~~

If a worker dies, its lease runs out. A periodic query puts the job back in the queue:

~~~sql
UPDATE run_jobs
SET state = 'queued', claimed_by = NULL, lease_expires_at = NULL
WHERE state = 'claimed' AND lease_expires_at < now();
~~~

Requeue only `start` and `stop` this way. A lost `advance` may already have moved the model, so the worker must compare the model time with `runs.sim_time` before it steps again.

Points, values and jobs are keyed by `run_id`. The building and the model come from the `runs` row, so two buildings with the same point names stay separate.

Residuals per point are plain SQL:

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

## What we borrowed

| Source | Kept |
| --- | --- |
| BOPTEST | Deterministic scenarios, the `_u` + `_activate` override pattern, and `advance` as the step primitive |
| Alfalfa | `externalClock`, uploading a custom model instead of picking from a catalog, and the idea of more than one simulation engine behind one API |
| Open standards | ASHRAE 223P / Brick semantics and SHACL validation for binding BAS points to simulation handles |

## Trade-offs and when not to use this

- **Not a benchmark.** Comparing control algorithms fairly needs fixed buildings and scenarios. That is what BOPTEST is for.
- **Memory grows with live runs.** One process per run is simple and safe, but each live run keeps its simulator in memory. Hibernate and replay trades that memory for CPU time.
- **Several pinned runtimes cost disk.** Each `(engine, engine_version)` pool needs its own image.
- **Real-time hardware-in-the-loop** needs a real-time clock and field protocols. This design steps on request.
- **Bindings are manual work.** Someone has to map BAS points to model handles and check the Turtle with SHACL.
- **Weather and inputs** come from the model's weather file unless the model exposes weather actuators. Feeding measured weather into EnergyPlus needs model changes.

## Phased MVP roadmap

1. **One server, one building, one EnergyPlus version.** `pyenergyplus` worker, external clock, `buildings`, `models`, `runs`, `run_points` and `point_values` in Postgres, and the FastAPI endpoints for runs and points.
2. **Overrides.** `set_override` and `release_override` with `null` release, logged in `overrides`.
3. **Measured data and residuals.** Load synthetic telemetry into Postgres, map points, and fill `residuals`.
4. **Small N on one server.** `run_jobs` with `FOR UPDATE SKIP LOCKED`, leases, and `MAX_CONCURRENT_RUNS`.
5. **FMU adapter and a second engine version.** FMPy behind the same interface, and a second pinned runtime beside the first.
6. **Semantics.** 223P / Brick bindings checked with SHACL, and calibration-ladder and functional-test queries in SQL.
7. **More nodes, only if needed.** Extra worker nodes, and hibernate and replay for sparse-tick buildings.

Each phase is small and tested on synthetic data before the next one starts.
