-- Lesson 14: generic digital-twin schema for Postgres (blueprint DDL).
--
-- Engine-agnostic: no table, column or CHECK constraint names a simulator.
-- "engine" and "engine_version" are opaque labels that workers advertise and
-- that route jobs to a worker pool running a matching adapter.
--
-- Needs PostgreSQL 13 or newer (built-in gen_random_uuid()).
-- Apply with:  psql -v ON_ERROR_STOP=1 -f schema.sql

BEGIN;

-- An asset is anything that can have a twin: a building, a plant, a process,
-- a device fleet, a dataset. kind is free text.
CREATE TABLE assets (
    asset_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL,
    kind        text NOT NULL DEFAULT 'generic',
    metadata    jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- A model is an artifact an engine adapter can load: a simulator input file,
-- an FMU, a control-sequence export, a replay file, or a connector config.
-- The bytes live in content-addressed storage; Postgres keeps the index.
CREATE TABLE models (
    model_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    asset_id        uuid REFERENCES assets (asset_id) ON DELETE SET NULL,
    name            text NOT NULL,
    engine          text NOT NULL,
    engine_version  text NOT NULL,
    sha256          text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    artifact_uri    text,
    config          jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (engine, engine_version, sha256, name)
);

-- Point schema declared by a model (or discovered by its adapter at start).
CREATE TABLE model_points (
    model_id    uuid NOT NULL REFERENCES models (model_id) ON DELETE CASCADE,
    point_name  text NOT NULL,
    direction   text NOT NULL CHECK (direction IN ('input', 'output', 'parameter')),
    value_type  text NOT NULL DEFAULT 'number'
                CHECK (value_type IN ('number', 'integer', 'boolean', 'string')),
    unit        text,
    writable    boolean NOT NULL DEFAULT false,
    description text,
    PRIMARY KEY (model_id, point_name),
    CHECK (NOT writable OR direction <> 'output')
);

-- One execution of one model. version supports optimistic concurrency:
-- a client may send the version it last saw and be refused if it is stale.
CREATE TABLE runs (
    run_id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    asset_id         uuid REFERENCES assets (asset_id) ON DELETE SET NULL,
    model_id         uuid NOT NULL REFERENCES models (model_id),
    status           text NOT NULL DEFAULT 'created'
                     CHECK (status IN ('created', 'starting', 'ready', 'running',
                                       'stopping', 'stopped', 'failed', 'lost')),
    clock_mode       text NOT NULL DEFAULT 'external'
                     CHECK (clock_mode IN ('external', 'realtime', 'batch')),
    step_seconds     integer NOT NULL CHECK (step_seconds > 0),
    sim_time_s       double precision NOT NULL DEFAULT 0,
    step_index       bigint NOT NULL DEFAULT 0,
    version          bigint NOT NULL DEFAULT 0,
    worker_id        text,
    lease_expires_at timestamptz,
    config           jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_text       text,
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX runs_model_idx ON runs (model_id);
CREATE INDEX runs_lease_idx ON runs (lease_expires_at)
    WHERE status IN ('starting', 'ready', 'running', 'stopping');

-- Point schema of a run: copied from model_points at start, or reported by
-- the adapter. Values and overrides reference this table.
CREATE TABLE run_points (
    run_id      uuid NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    point_name  text NOT NULL,
    direction   text NOT NULL CHECK (direction IN ('input', 'output', 'parameter')),
    value_type  text NOT NULL DEFAULT 'number'
                CHECK (value_type IN ('number', 'integer', 'boolean', 'string')),
    unit        text,
    writable    boolean NOT NULL DEFAULT false,
    external_ref text,
    PRIMARY KEY (run_id, point_name)
);

-- Durable job queue. Workers claim with FOR UPDATE SKIP LOCKED and hold a
-- lease (lease_token + lease_expires_at) that they extend by heartbeat.
CREATE TABLE run_jobs (
    job_id           bigserial PRIMARY KEY,
    run_id           uuid NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    engine           text NOT NULL,
    engine_version   text NOT NULL,
    kind             text NOT NULL CHECK (kind IN ('start', 'advance', 'apply_inputs', 'stop')),
    payload          jsonb NOT NULL DEFAULT '{}'::jsonb,
    state            text NOT NULL DEFAULT 'queued'
                     CHECK (state IN ('queued', 'claimed', 'done', 'failed')),
    priority         smallint NOT NULL DEFAULT 0,
    attempts         integer NOT NULL DEFAULT 0,
    max_attempts     integer NOT NULL DEFAULT 3 CHECK (max_attempts > 0),
    not_before       timestamptz NOT NULL DEFAULT now(),
    claimed_by       text,
    lease_token      uuid,
    lease_expires_at timestamptz,
    result           jsonb,
    error_text       text,
    created_at       timestamptz NOT NULL DEFAULT now(),
    finished_at      timestamptz
);

CREATE INDEX run_jobs_claim_idx ON run_jobs (engine, engine_version, priority DESC, job_id)
    WHERE state = 'queued';
CREATE INDEX run_jobs_lease_idx ON run_jobs (lease_expires_at) WHERE state = 'claimed';
-- At most one unfinished job of a kind per run keeps advance requests ordered.
CREATE UNIQUE INDEX run_jobs_one_open_idx ON run_jobs (run_id, kind)
    WHERE state IN ('queued', 'claimed');

-- Idempotency keys for mutating requests. The first request stores its
-- response; a retry with the same key and same body replays it.
CREATE TABLE idempotency_keys (
    scope            text NOT NULL,
    idempotency_key  text NOT NULL,
    request_sha256   text NOT NULL CHECK (request_sha256 ~ '^[0-9a-f]{64}$'),
    response_status  integer,
    response_body    jsonb,
    created_at       timestamptz NOT NULL DEFAULT now(),
    expires_at       timestamptz NOT NULL DEFAULT now() + interval '24 hours',
    PRIMARY KEY (scope, idempotency_key)
);

-- Current mutable inputs (setpoints, overrides) per run and point.
-- value NULL with active = false means "released": the engine's own value applies.
CREATE TABLE overrides (
    run_id      uuid NOT NULL,
    point_name  text NOT NULL,
    value       jsonb,
    active      boolean NOT NULL DEFAULT true,
    version     bigint NOT NULL DEFAULT 1,
    updated_by  text,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, point_name),
    FOREIGN KEY (run_id, point_name) REFERENCES run_points (run_id, point_name) ON DELETE CASCADE,
    CHECK (active OR value IS NULL)
);

-- Append-only history of override changes (audit).
CREATE TABLE override_history (
    history_id  bigserial PRIMARY KEY,
    run_id      uuid NOT NULL,
    point_name  text NOT NULL,
    value       jsonb,
    active      boolean NOT NULL,
    changed_by  text,
    changed_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX override_history_run_idx ON override_history (run_id, changed_at);

-- Time series. source separates engine output, external measurements,
-- replayed inputs and applied overrides for the same point and time.
CREATE TABLE point_values (
    run_id      uuid NOT NULL,
    point_name  text NOT NULL,
    ts          timestamptz NOT NULL,
    step_index  bigint,
    source      text NOT NULL CHECK (source IN ('engine', 'measured', 'input', 'override')),
    value_num   double precision,
    value_json  jsonb,
    quality     text,
    PRIMARY KEY (run_id, point_name, ts, source),
    FOREIGN KEY (run_id, point_name) REFERENCES run_points (run_id, point_name) ON DELETE CASCADE
);

CREATE INDEX point_values_ts_idx ON point_values (ts);

-- Minimal audit trail of lifecycle and worker events.
CREATE TABLE run_events (
    event_id    bigserial PRIMARY KEY,
    run_id      uuid REFERENCES runs (run_id) ON DELETE CASCADE,
    job_id      bigint REFERENCES run_jobs (job_id) ON DELETE SET NULL,
    actor       text,
    kind        text NOT NULL,
    detail      jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX run_events_run_idx ON run_events (run_id, created_at);

-- Workers that registered and their advertised adapter.
CREATE TABLE workers (
    worker_id       text PRIMARY KEY,
    engine          text NOT NULL,
    engine_version  text NOT NULL,
    capacity        integer NOT NULL DEFAULT 1 CHECK (capacity > 0),
    last_seen_at    timestamptz NOT NULL DEFAULT now(),
    metadata        jsonb NOT NULL DEFAULT '{}'::jsonb
);

-- Residuals (engine minus measured) are derived, not stored twice.
CREATE VIEW residuals AS
SELECT e.run_id,
       e.point_name,
       e.ts,
       e.value_num AS engine_value,
       m.value_num AS measured_value,
       e.value_num - m.value_num AS residual
FROM point_values e
JOIN point_values m
  ON m.run_id = e.run_id AND m.point_name = e.point_name AND m.ts = e.ts
WHERE e.source = 'engine' AND m.source = 'measured';

COMMIT;
