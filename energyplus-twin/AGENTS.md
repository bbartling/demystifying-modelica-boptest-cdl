# EnergyPlus twin — agent guide

Read **`GET /api/agent`** (or `agent.json` at the service root) first. It lists bootstrap commands, API paths, defaults, and error shape.

## Bootstrap (Docker + UI)

From the repository root:

```bash
docker compose -f energyplus-twin/docker-compose.yml up --build
```

Wait for `GET http://127.0.0.1:5010/health` with `"ok": true`, then open `http://127.0.0.1:5010/viewer/`. Interactive API docs: `/docs`.

Optional auth for mutating routes: set `TWIN_API_KEY` on the container and send `Authorization: Bearer <key>`.

## CLI (same host or container)

Working directory `energyplus-twin/`, or `PYTHONPATH=energyplus-twin`:

```bash
python -m twin_server.cli bootstrap --url http://127.0.0.1:5010
python -m twin_server.cli validate-idf model/house.idf
python -m twin_server.cli apply-idf model/house.idf --url http://127.0.0.1:5010 --reset-runs
python -m twin_server.cli history --url http://127.0.0.1:5010
python -m twin_server.cli compare active baseline --url http://127.0.0.1:5010
python -m twin_server.cli revert <version_id> --url http://127.0.0.1:5010 --reset-runs
python -m twin_server.cli reset-model --url http://127.0.0.1:5010 --reset-runs
```

## Tune the IDF safely

1. `GET /api/model/idf` — working copy.
2. `POST /api/model/validate` — `{"idf": "..."}` before applying.
3. `POST /api/model/apply` — writes `model/house.idf`, appends history under `data/model_workspace/`. Stops active runs by default (`reset_runs=true`).
4. `GET /api/model/compare?a=active&b=baseline` — SHA and line diff counts.
5. `POST /api/model/revert` — `{"version_id": "baseline"}` or a history id.

`GET /api/calibration/guideline14` stays valid only while the on-disk IDF still matches the scored SHA (`active_idf_sha256` field reports drift).

## Control and simulation

Generic I/O names: `GET /api/model/io_map`. Default run: `clock_mode=realtime`, `step_seconds=600` (override with `TWIN_STEP_SECONDS`).

- `POST /api/runs` — start simulation.
- `POST /api/runs/{id}/inputs` — actuator overrides (`Idempotency-Key` required); omit or stale inputs fall back to IDF controls.
- `POST /api/runs/reset` — stop all runs before model edits or a new session.

Full contract: `openapi.yaml`, `/docs`, `GET /api/demo`, and `GET /api/config` (Pydantic `TwinProjectConfig` in `twin_server/project_config.py`, JSON Schema at `/api/config/schema`).

## Models tab (viewer)

The React viewer loads **Models & sources** from:

- `GET /api/config` — simulation mode (`energyplus_only` default), site vs EPW mismatch, algorithm placement, read-only handoff policy
- `GET /api/sources` and `GET /api/sources/{id}` — IDF, Modelica `.mo`, CDL fixture JSON, offline CDL SVG diagram

Bundled files live under `data/sources/`. CDL diagram uses the course fixture (not CXF export at runtime). Prism.js highlights source panes offline (MIT).