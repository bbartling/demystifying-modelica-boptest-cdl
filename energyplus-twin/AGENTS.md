# EnergyPlus twin — agent guide

Before proposing a model fit, read [the calibration guide](CALIBRATION.md) and the `calibration` block of `GET /api/agent`. Keep site data out of source control. Fit-plan exports contain candidate evidence for review, never permission to edit a model or write to devices.

Read **`GET /api/agent`** (or `agent.json` at the service root) first. It lists bootstrap commands, API paths, defaults, and error shape.

## You do the work

A person looks at the pages and says what they want. You change the code, the model and the devices, and you prove it. Nobody needs a menu for what you can do over the API or in a file. ![The four steps](images/steps.svg)

| They ask for | Change | Prove it with |
| --- | --- | --- |
| Another control sequence | the `.mo` file, then both translations: [controller/CDL.md](controller/CDL.md) | `test_cdl_translation`, `test_fmu_parity`, `tests/js`, a year with `cdl_thermostat` |
| Another building | the API: `/api/model/check`, candidates, publish. No code | `/api/pages/building`, a year, the score |
| Another look, page or chart | `viewer/src`: [which file does what](viewer/README.md) | `npm test`, both builds, and your own eyes at desk and phone width |
| Equipment that is drawn as a plain box | `kindOf` in `viewer/src/layout.ts` and a symbol | `layout.test.ts` |
| A value that is not shown | `twin_server/graph.py`: points follow from the IDF objects | `test_flow`, `test_pages` |
| Another edge platform | files like `nf_*.js` of the Normal Framework app, for the same ports of `edge/service.js` | the tests of that service on a double |
| The Normal Framework device | [its repository](https://github.com/normalframework/nf-hvac-functional-test): build, install, way back | its `workspace.py --check` |

**Ask a person first** before you install on a device, switch on an output, publish a model that others use, or send data away.

### Keep it fit for large systems

- Never ask for one thing at a time: read and send points in batches, and ask EnergyPlus once in a step.
- Never draw what nobody can read. A drawing shows up to 120 rooms by name and above that a grid; 300 are tested.
- A page gets a file for each building and a value for each name. Do not put a list of rooms or systems into code.
- Work that takes longer than a few seconds is a job with progress and a stop, as the year is. It may run for 12 hours.
- **If the simulation is too slow**, change the time step before anything else: hourly for a first year, 15 minutes for a fit, 10 to 30 minutes beside a building. Then run experiments side by side (`TWIN_STUDY_WORKERS`), then leave out output that nobody reads. Measure before and after, and write both numbers down.
- The control does not get slower with the building: it runs on the edge without EnergyPlus.

## Agent checklist for a new building

For advanced IDF inspection beyond the service's supported settings, follow [the optional EnergyPlus-MCP procedure](MCP.md). Keep edits in a scratch copy and validate imports with the target engine.

1. **Establish the baseline.** Confirm the intended server, model revision, EnergyPlus build, geometry, HVAC graph, weather and billing boundary. Keep the original IDF and evidence private. For a calibrated import, reproduce the prior fit before proposing changes. For a fresh model, validate a short run and a baseline year. A single modeled floor needs its own metering boundary or a defensible allocation. Whole-building bills alone cannot validate that floor.
2. **Build the evidence table.** Align bill start and end dates, time zone, fuels, energy units, missing intervals and actual weather. Reserve later periods before fitting. Document estimates and exclusions. Keep design weather and illustrative temperatures out of measured evidence. A fresh annual run or a stored score from the example house cannot qualify an import.
3. **Choose what can move.** Read [the parameter policy](data/calibration_policy.json) and [calibration guide](CALIBRATION.md). Lock known operating hours, setpoints and equipment sequences. With monthly data start with one baseload and one weather-sensitive parameter, subject to the sensitivity check. Separate lights from plugs only with independent evidence. Require schedules or counts for people, and measured airflow or operating evidence before trading ventilation against infiltration. Record units, initial value, defensible bounds, source, sensitivity and reason for every free or fixed parameter.
4. **Choose a fitting route.** [Offline SciPy](examples/calibration/README.md) uses `scipy.optimize.minimize` with bounded, scaled Nelder–Mead in [calibration_fit.fit](examples/calibration/calibration_fit.py). Supply a simulator returning interval kWh keyed by start, end and fuel. Adapt the house example's object bindings before using a different IDF. Cap evaluations and compare starts. The [service fit](twin_server/calibration_plan.py) uses bounded damped Gauss–Newton from three starts. Record which route ran.
5. **Review the physics.** Use [PHYSICS.md](PHYSICS.md) and the model-specific report. Compare conduction, convection, zone air solver and timestep choices as separate experiments with identical weather and controls. Check material data and affected surfaces before choosing CondFD, EMPD or HAMT. Record requested and effective timesteps, warnings, comfort, capacity and runtime. Never optimize solver names to lower bill error.
6. **Deliver a decision.** Report per-fuel baseline and candidate NMBE and CVRMSE, sign convention, sample counts, degrees of freedom, applicable acceptance criteria, holdout dates and bound hits. Include the revision diff, reproducible run IDs, limitations and rollback target. With no independent data, mark validation outstanding. Stage the candidate for review.
7. **Tune in shadow mode.** Follow [LIVE.md](LIVE.md). Use only readings available at issue time. Trend raw and corrected residuals beside persistence by zone, horizon and operating state. Preserve missing and withheld minutes. Freeze learning during suspected faults, stale telemetry or overrides. Test proposed physical changes on a separate revision and replay healthy and fault periods before promotion. A residual alone cannot distinguish a sensor issue from a sequence, airflow or envelope error.

## Carry the building to the edge

When the bills fit, `GET /api/pages/building-file` gives the building file: rooms, surfaces, systems, points, the link to this model and the result of the bills. Write the bindings of the site beside it (simulator point to device point, with a reviewed `pin` for every output, and `"devices"` for the names in the menu), check them with [`bindings/check.py`](bindings/README.md), and pack both with `deploy_nf.py` of [NF functional testing](https://github.com/normalframework/nf-hvac-functional-test). Installing, and above all switching on a real output, needs the yes of the owner each time. After a new revision of the model make the file and the package again: predictions are refused when the two do not belong together.

## Time steps, from the year to the edge

- **Year**: `POST /api/annual` with `{"steps_per_hour": 1}`, the same as the button *Simulate* in the Guideline 14 tab. Read `done` of `total` days at `GET /api/experiments/{id}`, and stop it with `DELETE`. The newest five years are kept over a restart. Hourly is for a quick look: in a made-up office it was 2.5 times as fast as 15 minutes and 4 to 5 % lower in yearly electricity. Calibrate and score with the steps of the model, 4 an hour or more.
- **Edge**: EnergyPlus follows a building in steps of 10 minutes, and only the last two days are simulated to warm it up, never a year. Change it with `step_minutes` of the building file or of `POST /api/live/start`. Measure a large model first: one step has to be ready long before it is over. See [LIVE.md](LIVE.md#how-the-model-warms-up-and-its-time-step).
- **Relays** follow the thermostat at once, whatever EnergyPlus does.

## Control logic comes from CDL

`HeatingThermostat.mo` is the source. The FMU for the simulated year and the JavaScript for the edge are made from it, and nobody edits either. Steps, limits and tests: [controller/CDL.md](controller/CDL.md).

## A building that has to stay private

Give it a server and a data volume of its own, open to this computer only, and import it there. Nothing of it may reach a repository, a test, a log or a screenshot: fix the app with a made-up building (`examples/buildings/make.py`) that has the same problem.

```bash
docker run -d --name private-building --restart unless-stopped --init -p 127.0.0.1:5011:5010 -v private-building:/data energyplus-twin:0.4
```

## The pages

The person looks, you change. The four tabs read `GET /api/pages/building`, `/inputs`, `/guideline14`, `/day/{winter|summer}` and, for the window of one room, `/zone/{id}`; they have no button that edits the model. The HVAC tab keeps electricity, fuel and delivered heat apart. EnergyPlus has no valve: *Valve 43%* is the water flow of a coil in percent of its largest flow. The title of a browser tab names the app first and then the building: `EnergyPlus · <building>` and `IoT Edge · <building>`, each with its own icon. Keep that when you change a page. Keep it so, and add a control to the API instead. The drawing follows from the IDF, so a new system needs no page code ([viewer](viewer/README.md)). The two days are in January and July; a model whose `RunPeriod` covers only a part of the year gets the nearest working days of that part, because its schedules and control may mean nothing outside of it.

## Bootstrap (Docker + UI)

From the repository root:

```bash
docker compose -f energyplus-twin/docker-compose.yml up --build
```

Wait for `GET http://127.0.0.1:5010/health` with `"ok": true`, then open `http://127.0.0.1:5010/`. Interactive API docs: `/docs`.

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

Full contract: `openapi.yaml` and `/docs`.
