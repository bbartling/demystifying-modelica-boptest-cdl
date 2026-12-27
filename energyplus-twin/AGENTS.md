# EnergyPlus twin — agent guide

Before proposing a model fit, read [the calibration guide](CALIBRATION.md) and the `calibration` block of `GET /api/agent`. Keep site data out of source control. Fit-plan exports contain candidate evidence for review, never permission to edit a model or write to devices.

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

Generic I/O names: `GET /api/model/io_map`. Default run: `clock_mode=realtime`, `step_seconds=60` (override with `TWIN_STEP_SECONDS`).

- `POST /api/runs` — start simulation.
- `POST /api/runs/{id}/inputs` — actuator overrides (`Idempotency-Key` required); omit or stale inputs fall back to IDF controls.
- `POST /api/runs/reset` — stop all runs before model edits or a new session.

Full contract: `openapi.yaml`, `/docs`, `GET /api/demo`, and `GET /api/config` (Pydantic `TwinProjectConfig` in `twin_server/project_config.py`, JSON Schema at `/api/config/schema`).

## Models tab (viewer)

The React viewer loads **Models & sources** from:

- `GET /api/config` — simulation mode (`energyplus_only` default), site and EPW derived from the active IDF/EPW on disk, `location` block (name + coordinates from IDF when explicit, else EPW; separate `weather_station` when they differ), calibration vs validation, `model_revision` (IDF SHA) for polling, optional `active_controller` query for algorithm rows
- `GET /api/sources` and `GET /api/sources/{id}` — working IDF, **Lesson 15 LittleHouse** Modelica `.mo` + overview diagram, **CDL thermostat** fixture JSON + signal-flow SVG

Bundled files live under `data/sources/`. Offline diagrams: `twin_server/diagram_svg.py` (shared wires/layout), `cdl_diagram.py` (thermostat), `modelica_diagram.py` (house). Source panes: Prism for JSON; lightweight IDF/Modelica highlighters in `viewer/src/lib/highlight.ts` (theme-aware via `--code-*` CSS variables). Do not ship ModelScript (AGPL).

**Where it runs layout:** the topology row uses a full-width two-column grid (`models-row` in `twin.css`): Simulation mode ~40%, Building & weather ~60%; the algorithms table spans the full width below. Weather file paths scroll horizontally inside the card (no mid-word wrap).

## Normal Framework deploy (Lesson 10)

`demystifying-modelica-boptest-cdl/labs/tutorial10/deploy_nf.py` packages `energyplus-twin/viewer/dist/` into NF static files. It **rebuilds the viewer when `dist/` is missing or older than `viewer/src/`** (see `twin_viewer_dist_stale()`). Stale local `dist/` with unchanged hashes caused zero-file NF uploads after viewer UI changes — do not skip the rebuild step manually.
