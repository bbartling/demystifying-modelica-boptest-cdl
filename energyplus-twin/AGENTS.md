# EnergyPlus twin — agent guide

Before proposing a model fit, read [the calibration guide](CALIBRATION.md) and the `calibration` block of `GET /api/agent`. Keep site data out of source control. Fit-plan exports contain candidate evidence for review, never permission to edit a model or write to devices.

Read **`GET /api/agent`** (or `agent.json` at the service root) first. It lists bootstrap commands, API paths, defaults, and error shape.

## Bootstrap (Docker + UI)

From the repository root:

```bash
docker compose -f energyplus-twin/docker-compose.yml up --build
```

Wait for `GET http://127.0.0.1:5010/health` with `"ok": true`, then open `http://127.0.0.1:5010/viewer/`. Interactive API docs: `/docs`.

Send `Authorization: Bearer <token>` when the server has tokens. Ask for the `engineer` role: it can check, import, stage and simulate, and it can not publish. See [OPERATIONS.md](OPERATIONS.md).

## Workflow

Inspect → propose → validate → simulate → preview → compare → publish → revert. The calls are under `workflow` in `GET /api/agent` and in [PHYSICS.md](PHYSICS.md). Read `facts` and `findings` of `GET /api/model/physics` before you propose anything. Rules:

- Work on a candidate. Leave publishing to a person unless they gave you that task.
- An experiment compares simulations. Do not call a result accurate because two solvers agree.
- Ask `POST /api/calibration/identifiability` before fitting. Do not fit what it keeps fixed.
- Do not name a fault from a residual. Name the test that would decide.
- Use point names from `GET /api/model/graph`. They follow the model, so do not assume the names of the house.

## CLI (same host or container)

Working directory `energyplus-twin/`, or `PYTHONPATH=energyplus-twin`:

```bash
python -m twin_server.cli bootstrap --url http://127.0.0.1:5010
python -m twin_server.cli validate-idf model/house.idf
python -m twin_server.cli apply-idf my_edit.idf --url http://127.0.0.1:5010 --if-version <active_token>
python -m twin_server.cli history --url http://127.0.0.1:5010
python -m twin_server.cli compare active baseline --url http://127.0.0.1:5010
python -m twin_server.cli revert <version_id> --url http://127.0.0.1:5010
python -m twin_server.cli reset-model --url http://127.0.0.1:5010
python -m twin_server.cli model-status
python -m twin_server.cli model-backup backup-1 --with-runs
python -m twin_server.cli model-restore backup-1 --dry-run
```

## Tune the IDF safely

Never edit `model/house.idf`: it is the scored original. Edits are revisions in the model store; see [Model revisions and recovery](README.md#model-revisions-and-recovery).

1. `GET /api/model/history` for `active_token`, then `GET /api/model/idf` for the active text.
2. `POST /api/model/validate` — `{"idf": "..."}` before applying.
3. `POST /api/model/apply` with `If-Match-Version: <active_token>` — publishes one new revision, or answers `412` when the model changed. Runs on another model stop only after the edit is stored (`reset_runs=true` by default); check `still_stopping` before you rely on it. To prepare an edit for review, use `POST /api/model/candidates` and publish it later.
4. `GET /api/model/compare?a=active&b=baseline` — SHA and line diff counts.
5. `POST /api/model/revert` — `{"version_id": "baseline"}` or a history id.

`503` with `"error": "model store"` means the stored revisions are damaged, missing, exchanged or the disk is full. Do not delete or copy database files, and do not use `--accept-loss` or `--discard-missing` without the owner; report it with the output of `model-status`. Look at an interrupted restore with `model-restore --resume --dry-run` and let the owner choose `--resume` or `--abort`. See [Backup and restore](README.md#backup-and-restore). Tests that import `twin_server` must import `tests/isolated_twin.py` first.

`GET /api/calibration/guideline14` stays valid only while the active IDF still matches the scored SHA (`active_idf_sha256` field reports drift).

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

[The NF packager](https://github.com/normalframework/nf-hvac-functional-test) packages `energyplus-twin/viewer/dist/` into NF static files. It **rebuilds the viewer when `dist/` is missing or older than `viewer/src/`** (see `twin_viewer_dist_stale()`). Stale local `dist/` with unchanged hashes caused zero-file NF uploads after viewer UI changes — do not skip the rebuild step manually.
