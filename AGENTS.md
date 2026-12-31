# AGENTS.md

Guide for AI agents and contributors. Read before changing lessons; add an enhancement-log entry when you do.

For a new building or a UI change, start with the [engineering checklist](energyplus-twin/AGENTS.md). It covers the offline SciPy and service fitting routes, physics experiments, holdout evidence, live tuning and viewer verification. [EnergyPlus-MCP](energyplus-twin/MCP.md) is optional. The [Normal Framework app](https://github.com/normalframework/nf-hvac-functional-test) has its own source, packaging and release checks.

## Purpose

EnergyPlus solves the building physics. Modelica is used only for the ASHRAE Standard 231 CDL thermostat and its test. The shared [house inputs](demystifying-modelica-boptest-cdl/labs/house.json) define a box and a more detailed house. Keep synthetic calibration, setpoint tuning and closed-loop simulation distinct.

| Folder | Lesson | Runner |
| --- | --- | --- |
| 2026-12-31 | this change | Site page: every room shows its temperature, a thermostat on its wall reruns the day with another setpoint, and a link lists sensor, model and difference of all rooms. Office: weather, heat balance settings, the whole IDF with a search, a warning when a model misses its own setpoints, a point list and a link for a real building. With a link, the system drawing shows relays, valves and temperatures as the building reports them. New `GET /api/model/weather` and `GET /api/live/latest`. The site page can be packed into another app (`direct.ts`). |
| 2026-12-31 | this change | Two small apps beside the full viewer, in [viewer/simple](energyplus-twin/viewer/simple/README.md): an office app with four lights (model, calibrate, link, live) and an x-ray of every room, and a site app with the building in 3D and one drawing of air and water. A building package carries a model from one to the other. One drawing for each kind of system with a list of its members, a table of every reading and command beside the value of EnergyPlus, and arrows that turn the live CDL thermostat. |
| [labs/tutorial00](demystifying-modelica-boptest-cdl/labs/tutorial00/README.md) | Synthetic monthly bill fit, then limited setpoint search | `run_all.py` |
| [labs/tutorial01](demystifying-modelica-boptest-cdl/labs/tutorial01/README.md) | OpenStudio box comparison and house | `run_all.py` |
| [labs/tutorial02](demystifying-modelica-boptest-cdl/labs/tutorial02/README.md) | CDL thermostat FMU export and bench test (no EnergyPlus) | `run_all.py` |
| [labs/tutorial03](demystifying-modelica-boptest-cdl/labs/tutorial03/README.md) | CDL FMU co-sim with EnergyPlus heat-pump actuators | `run_all.py` |
| [labs/tutorial04](demystifying-modelica-boptest-cdl/labs/tutorial04/README.md) | Graph JSONL, pybog/Niagara and NF hook (`graph_pipeline/`) | `run_all.py` / `verify_cxf.py` |
| [labs/tutorial05](demystifying-modelica-boptest-cdl/labs/tutorial05/README.md) | Optional Unity viewer and UDP self-test | `run_all.py` |
| [labs/tutorial06](demystifying-modelica-boptest-cdl/labs/tutorial06/README.md) | Walk through generated `.bog` and NF hook | `run_all.py` |
| [labs/tutorial07](demystifying-modelica-boptest-cdl/labs/tutorial07/README.md) | Two-instance FMU memory check and scalability notes | `run_all.py` |
| [labs/tutorial08](demystifying-modelica-boptest-cdl/labs/tutorial08/README.md) | Optional CDL functional performance testing (`blast.py`, EnergyPlus actuators, deployable NF hook `cdl-fpt-demo`) | `run_all.py` |
| [labs/tutorial09](demystifying-modelica-boptest-cdl/labs/tutorial09/README.md) | BOPTEST 0.9 Docker + Flask + Unity digital twin (`simulate.py`, `flask_app.py`, shared overlay `twin_ui.js` also packaged by Lesson 10); SKIP when BOPTEST is unreachable | `run_all.py` |
| [labs/tutorial10](demystifying-modelica-boptest-cdl/labs/tutorial10/README.md) | Normal Framework operator app, hooks and functional tests | External repository |
| [labs/tutorial11](demystifying-modelica-boptest-cdl/labs/tutorial11/README.md) | Standalone EnergyPlus BAS points list (`inventory.py` writes `POINTS_LIST.md`) plus six per-system matrices verified on EnergyPlus 26.1.0 (`vav_box.md`, `ahu.md`, `central_plant.md`, `chiller.md`, `cooling_tower.md`, `heat_pump.md`; 155 readable, 78 writable rows) | run separately |
| [labs/tutorial12](demystifying-modelica-boptest-cdl/labs/tutorial12/README.md) | Offline field-comparison pilot (`replay.py`, synthetic log); `--publish` refreshes `REPORT.md` and the figure | `run_all.py` |
| [labs/tutorial13](demystifying-modelica-boptest-cdl/labs/tutorial13/README.md) | Upstream Alfalfa: strengths and limits (reading) | none |
| [demystifying-modelica-boptest-cdl/labs/tutorial15](demystifying-modelica-boptest-cdl/labs/tutorial15/README.md) | Staged Modelica `LittleHouse` vs EnergyPlus (Lesson 1 house); external CDL; Guideline 14 | `run_all.py` |
| [energyplus-twin](energyplus-twin/README.md) | Lean FastAPI + EnergyPlus twin server (`twin_server/`, Docker, port 5010) that names no building platform and ships exactly one IDF in its image, `model/house.idf` (never add a second to `model/`; `examples/two_zone/two_zone.idf` is a synthetic test building outside the image; users import their own through the API; control and setpoints go through the API), plus the engine-agnostic Postgres design: `schema.sql`, `openapi.yaml`, `adapter_contract.py` | Docker, or EnergyPlus 26.1 |

## Toolchain (Windows)

Python 3.10+ (`.venv`; full `unittest` suite verified on 3.14.11), EnergyPlus 26.1, OpenStudio 3.11 with EnergyPlus 25.2, OpenModelica 1.26.3 + Buildings 13.0.1 (Lesson 2), FMPy, Node.js (Lesson 4), Unity 6 (Lesson 5 optional).

~~~powershell
.\.venv\Scripts\python.exe run_all.py --smoke   # Lessons 0-5
.\.venv\Scripts\python.exe run_all.py --verify  # unittest + twin_viewer + tests/js (+ twin smoke if :5010 is up)
.\.venv\Scripts\python.exe run_all.py --list
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
~~~

## Conventions

- Plain operator language. No Modelica room / tau / ODE lessons.
- CDL: sensor/setpoint in, commands out — never heat-balance inputs.
- Numbers from actual runs. One house file: `demystifying-modelica-boptest-cdl/labs/house.json`.
- Standalone Lesson 2 requires the FMU. Keep any Python shim explicit and separate from CDL evidence.
- Name the evidence: test double, Docker BOPTEST, offline replay or live. Never commit site data. Offline comparisons do not write to a BAS.
- Fail loudly. Generated outputs gitignored. Public repo: no secrets.
- Unity (Lesson 5): do not edit `Viewer.unity` or `Assets/Materials/*.mat` unless required. Folder rename is lesson number only (`tutorial05`); project stays `UnityViewer/`.
- Branches/PRs against `main`; owner merges. Do not merge cloud-agent PRs unless asked.

## Enhancement log

| Date (CT) | Commit | What changed |
| --- | --- | --- |
| 2026-12-31 | this change | The IoT side always brings the outdoor temperature: from a linked sensor, or from a weather service. A link from the office takes one that is up to an hour old, and the table of the site page says *web* beside it. |
| 2026-12-31 | this change | Live predictions have sessions: practice readings are `synthetic` and never mix with a linked building. The small apps drop a reading after five minutes, say *Change not confirmed* when nobody knows, and judge a building by all its rooms. A building package belongs to one model and one weather file, and lists its points. |
| 2026-12-31 | this change | Files and functions that nothing used are gone: four helpers of Lesson 15, a panel of the full viewer and single functions. |
| 2026-12-31 | this change | Lesson 14: one rule for the unit of a temperature (`edge/units.js`) for the page, the decision of the edge service and the readings for the twin server. Device, review and configuration have to agree; a missing or unknown unit is an error and never a guess. |
| 2026-12-31 | this change | The page takes only the plain address of a twin server, and no request follows an answer that leads elsewhere. The scan of the read-only build refuses the address of the commands everywhere but where they are listed. |
| 2026-12-31 | this change | Viewer: `npm run build:read-only` makes a page for a device that only watches. The code that commands an output is left out, the address of the page can name no real point, and the build fails when such code comes back. The status shows whether a comparison is possible. |
| 2026-12-31 | this change | Viewer on phones: the camera steps back in a narrow window and labels of the house stay inside it, the status line, buttons and legend no longer lie on each other, and the schematic scrolls. `check-phone.mjs` measures every element, press and focus at 390, 360 and 320 px. |
| 2026-12-31 | this change | Tests: one EnergyPlus for the guard of a test and for the service that it starts (`tests/energyplus_root.py`). A wrong `ENERGYPLUS_DIR` is an error; only what is not installed is skipped. A CI job with the complete EnergyPlus fails when the conversion of older models is skipped. |
| 2026-12-30 | this change | Move Lesson 10 and platform integration tests to [NF functional testing](https://github.com/normalframework/nf-hvac-functional-test). Score forecasts by setup, point and horizon. |
| 2026-12-30 | this change | Lesson 10: a Commissioning page with modes, evidence, made relay tests and guards; tests of unattended control through lost simulator, network and sensor; device health; a local [demonstration](https://github.com/normalframework/nf-hvac-functional-test/blob/main/app/EDGE_DEMO.md); `edge_release.py` for look, install, check and way back; a test of where platform code may be. |
| 2026-12-30 | this change | Lesson 14: a cleanup looks at the archive and its second copy again right before every deletion (`second_copy.Pair`). A copy on a disk that nobody can tell apart is kept and restorable, and lets nothing be deleted. |
| 2026-12-30 | this change | Lessons 10 and 14: hold and resume never switch a stopped controller on, and `enable` names the stop it ends. Slot 12 must read empty before a release counts. Live predictions check their model and weather file before each segment. A cleanup needs a second copy on another disk that was restored for a test (`second_copy.py`, `TWIN_ARCHIVE_COPY_DIR`), looks at every file once more, and trusts only the disk for free room. The page keeps a started run from the first moment (`runWatch.ts`). Two packagers build the viewer once. |
| 2026-12-30 | this change | Lesson 14: live predictions have a budget, warn, pause and go on by themselves; finished segments go to checked archives, and only a confirmed plan deletes (`live_storage.py`). A calibrated import can be repeated from a preview without changing its stored check (`repeat_year.py`). One run has at most 2,000 surface points. The upgrade rehearsal compares request bodies. |
| 2026-12-30 | this change | Lesson 14: the least flow of a VAV terminal follows its input method and flows add up only at the same time; two time steps are alike only when every fuel, peak and zone was compared. |
| 2026-12-30 | this change | Lessons 10 and 14: turning outputs off counts as released only when the platform cancelled or completed every write, also of another instance. Status needs a fresh, reviewed, separate feedback. Score, trend and zone comparison use one rule, follow withdrawals and keep configurations apart. |
| 2026-12-30 | this change | Lesson 14: **Side by side** draws sensor, simulation, prediction and signed difference with one camera and clock (`comparison.py`), and opens saved comparisons offline. `timesteps.py` compares time steps with sizes held and sized again. `engineering.py` gives every step in one form for people and AI. Reading a model with 1,923 surfaces takes 2 s, not 20 s. `examples/buildings/measure.py` measures, `mock_edge.py` controls any building. |
| 2026-12-29 | this change | Lesson 14: a person chooses which surfaces of a large building have points, with the cost first. Air and water are drawn from the nodes of the model (`flow.py`), and `plausibility.py` asks about the HVAC with evidence, from the text and from a run. The points page no longer fails for a building with pumps. |
| 2026-12-29 | this change | Lesson 14: models of EnergyPlus 9.0 and later are converted with the installed converters after a check of their layout, and stay proposals. Zones are checked for closure by edges, with the faults drawn. `examples/buildings/make.py` makes a workshop, a 64-zone office and a stress case. |
| 2026-12-29 | this change | Lessons 10 and 14: the upgrade rehearsal compares the kept package with the file list of the device and never says ready after an error. The page keeps old checks at their own time, says when an output was not read, reports a measured off behind a command, and keeps Disarm in reach when the twin server is silent. |
| 2026-12-29 | this change | `rehearse_upgrade.py` rehearses server and edge page together from the installed image and package, both ways, and refuses without a proven way back. `deploy_nf.py --memory-command` stops below 120 MB. The Compose image is `energyplus-twin:0.3`, so a build no longer replaces the installed 0.2. The page checks methods as well as paths (`needs.json`). |
| 2026-12-29 | this change | `POST /api/annual` simulates a fresh year with the native controller or the CDL thermostat; the 365-day page keeps stored score, fresh year, fit and holdout apart. JavaScript, Python and an exported FMU are compared over one long made day (`test_fmu_parity.py`; the FMU is skipped by name when it is missing). |
| 2026-12-29 | this change | Viewer: edge and engineering workspaces, status panel, read-only wiring check, simulated calls. Outputs need a reviewed `pin`; the page and the edge service share one command name. Pages an older twin server can not fill are closed with the reason. New `GET /api/whoami`; server version 0.3.0. |
| 2026-12-29 | this change | Live predictions (`live.py`, `/api/live`): readings come in over HTTP, one prediction a minute is stored before its measurement and judged after it. See [LIVE.md](energyplus-twin/LIVE.md). |
| 2026-12-29 | this change | Edge service in `energyplus-twin/edge`: the thermostat runs once a minute as a scheduled hook without a browser. Shadow and simulated-house modes; real outputs are off in the code. |
| 2026-12-29 | this change | Lesson 14: an archive or inbox that has its name is never deleted by a failure; `unlisted_archive_files` names what is left. Lesson 10: a package is built apart and never replaces a folder with files; the one before stays as `nf_app.before-NNN`. |
| 2026-12-29 | this change | Lesson 10: tests, the lesson runner and the BOPTEST teaching package use folders of their own, so `results/nf_app` stays the package that you mean to install (`deploy_nf.py --out`). |
| 2026-12-29 | this change | Lesson 14: an archive is read back in a folder of its own and never over a file that appears meanwhile; a restore locks its inboxes against every writer; a cleanup compares every stored byte with the archive; the benchmark report counts repeated events. |
| 2026-12-29 | this change | Lesson 14: a corrected or withdrawn reading is taken out of the next forecasts, and changes no earlier uncertainty band. |
| 2026-12-29 | this change | Lesson 14: a new file gets its name in one step that never replaces one, or the command refuses (`_place_new`, tested by `test_publication.py` on Windows and Linux). A copy for an older server is changed before it gets its name. |
| 2026-12-29 | this change | Lesson 14: receipts are numbered in the transaction that stores them, so the last check of one second counts; older receipts whose order is not known give `unknown`. |
| 2026-12-30 | this change | Lesson 14: the correction of a prediction learns how much of the simulated change to believe, looks ahead reach 4 hours beside persistence, and a new segment gets a longer lead-in. The rule was fixed with its [protocol](energyplus-twin/examples/forecast/PROTOCOL.md) before the holdout was run. |
| 2026-12-28 | this change | Lesson 14: an operator page from alarm to evidence, building shape from the IDF, routes for diagnosis, storage and calibration with bills, a read-only source with a cursor, measurements of large buildings and long runs, a local rehearsal of the edge package, and fault rules that were tested twice on sealed days. See [FORECAST.md](energyplus-twin/FORECAST.md), [CALIBRATION.md](energyplus-twin/CALIBRATION.md) and [EDGE_RUNBOOK.md](https://github.com/normalframework/nf-hvac-functional-test/blob/main/app/EDGE_RUNBOOK.md). |
| 2026-12-28 | this change | Lesson 14: a forecast, its attempt and its key are reserved together and only the open attempt writes; each command expires by its own reading; a gap ends a deviation; answers about made faults are linked to events, and the numbers were corrected. |
| 2026-12-28 | this change | Lesson 14: forecast of the next minute from recordings, a Forecast tab, balances of coils and terminals, detection of made faults with hidden labels, and a calibration plan for bills of two fuels. All data is made. See [FORECAST.md](energyplus-twin/FORECAST.md). |
| 2026-12-28 | this change | Lesson 14: a verified score belongs to the weather bytes that were simulated, kept in a receipt. Sensor answers name one output, or a rule per time step. The embedded viewer drops the values of a model when it changes, and its bundle loads in a plain page. |
| 2026-12-28 | this change | Lesson 14: one snapshot of text, weather and token for every answer; one score rule for all pages; residuals judged by time; the house drawing only for the house; physics answers per zone, layer and sensor (`advice.py`), and permissions in `/api/agent` read from the routes. |
| 2026-12-28 | this change | Lesson 14: any EnergyPlus 26.1 model can be imported, checked, simulated and published; points come from its text. Runs have manifests and can be repeated exactly. Roles, an origin rule (set `TWIN_CORS` for a viewer on another host), physics settings, experiments, uncertainty and identifiability. See [PHYSICS.md](energyplus-twin/PHYSICS.md) and [OPERATIONS.md](energyplus-twin/OPERATIONS.md). |
| 2026-12-27 | this change | Lesson 14: model edits are stored revisions that outlive the container, with stale-edit checks, candidates, backup, restore and import of older edits. The bundled `house.idf` is never written. |
| 2026-12-27 | this change | Link Lesson 0 to the offline fit and solver experiments. Add a synthetic two-zone VAV replay and calibration lab to the viewer. |
| 2026-12-27 | this change | Lessons 10 and 14 request one-minute control intervals. Twin clocks, call release, model history and calibration labels have regression coverage. See the [building roadmap](energyplus-twin/ROADMAP.md). |
| 2026-12-27 | this change | Lesson 15 README/docs: Python closes both loops, `edge_cdl.js` parity; 60 s wording; Jan backup-heat note; twin Start/Stop light hover. |
| 2026-12-27 | this change | Lesson 15: CDL Hysteresis @ 60 s (`cdl_edge.py`, `edge_cdl.js`); Euler FMU edge + `Stage06_EdgeIdle` native check; strict bool command audit; drop CVODE/modulating PI. |
| 2026-12-27 | this change | Lesson 15: EP-matched free-float via `Data.freefloatInitial_K`; calibrate shadowing fix; reuse CosimStep build dir; README door/ground wording. |
| 2026-12-26 | this change | Lesson 15: opaque north door, ground slab wiring, EP 24:00 CSV parse, `cdl_edge` EP cosim, causal `CosimStep` edge, GL14 grid fix, OMC+EP CI workflow. |
| 2026-12-26 | this change | Lesson 15: MixedAir `datConExtWin` full-wall areas + north door; EP 26 fenestration IDD; causal/convergent CDL; EP self-consistency GL14; viewer sync without `Data.mo`; CI job rename. |
| 2026-12-27 | this change | Lesson 15 edge: modulating `cdl_edge` PI + CVODE FMU (`uHeatFrac`/`uCoolFrac`, 60 s substeps); comfort + 2 °C RMSE gates; extended Windows closed-loop CI smoke. |
| 2026-12-27 | this change | Lesson 15 edge CDL: `Stage06_EdgeFMU` FMI co-simulation (no `-iif`); QHvac fraction audit; December holdout `merge_asof`; fast cal 90 d + 2×2 EP grid; Windows FMU workflow; `fmpy` in requirements. |
| 2026-12-27 | this change | Lesson 15 fast GL14: score Jan–Mar only for 90 d Modelica calibration runs (fixes CI CVRMSE). |
| 2026-12-27 | this change | Lesson 15 true edge CDL: `Stage06_CosimStep` + `cdl_edge` closed loop with `-iif` state carry; EP vs edge RMSE gate; ZOH delivery caps; free-float hour-ending alignment; fast calibration grid; `EdgeScheduleImpl.mo` runtime-only. |
| 2026-12-26 | this change | Models tab location row pairs IDF name/coords; separate weather station when EPW differs; `deploy_nf` stale dist rebuild. |
| 2026-12-26 | this change | EnergyPlus twin Models & sources tab (Pydantic `/api/config`, bundled IDF/Modelica/CDL + offline SVG), Guideline 14 Q4 hold-out, Start/Stop hover in light theme, Prism.js source panes. |
| 2026-12-26 | this change | Twin viewer light theme: thermostat tag and Stop/Start contrast; README diagram drops /v1 API wording. |
| 2026-12-26 | this change | PR #68 fixes: course-split test paths, nf_mock startup errors, OpenAPI model routes, CLI `--url` after subcommand, viewer light theme and 600 s step labels, remove twin-server CDL picker, Lesson 13 pointer, vendor-neutral catalog. |
| 2026-12-26 | this change | Lesson 14 hands-on tutorial; repo-wide Markdown link test; energyplus-twin doc paths; `examples/edge_client.py`; BOPTEST tests skip when nf_mock fails to bind. |
| 2026-12-26 | this change | Docker `Dockerfile.dockerignore` paths for repository-root context after `energyplus-twin/` layout (fixes twin CI image build). |
| 2026-12-26 | this change | Repository split: `energyplus-twin/` generic EP app (agent API/CLI, model workspace, viewer); course in `demystifying-modelica-boptest-cdl/`; paths and CI updated. |
| 2026-12-26 | this change | Twin viewer UI: bundled `/viewer/` on Lesson 14 container, schematic strip layout, idle surface-type colours, light/dark theme, `createHouseViewer` embed library. |
| 2026-12-26 | this change | Twin control: comfort vs CDL actuators (`control_run.py`), optional `control_owner` + `X-Control-Owner`, `TWIN_API_KEY` bearer auth, `heat_call`/`cool_call` inputs; viewer `controlPolicy` and `?control=bacnet`; hook passes owner to twin API. |
| 2026-12-26 | this change | Lesson 15: MixedAir envelope fix (extWin wall areas, north door, ground slab, EP-matched glazing), converged edge CDL, GL14 self-consistency labels + Dec energy hold-out, viewer plant-only sync. |
| 2026-12-26 | this change | Lesson 15: canonical one-zone IDF + MixedAir plant, continuous external CDL, strict GL14/free-float validation, CI job; viewer Stage06 sources synced from `labs/tutorial15`. |
| 2026-12-26 | this change | Models tab fixes: Modelica highlight regression test, Stage06_Plant source + connect-derived diagram, `site_display` / weather path layout, Modelica-only thermostat placement. |
| 2026-12-26 | this change | Models & sources UI follow-ups (PR #70): CDL/house signal-flow SVG, theme-aware code panes, LittleHouse Modelica tab, IDF-derived building/weather, honest mode/controller/calibration labels, config poll on `model_revision`. |
| 2026-12-26 | this change | Digital twin tab: no 3D callouts; clickable wall thermostat; deploy_nf `energyplus-twin` app id fix; twin service page model summary and layout. |
| 2026-12-26 | this change | Weather labels (Chicago O'Hare), honest controller_id for FMU/CDL clients, `run_all.py --verify`, stale demo wording cleanup. |
| 2026-12-26 | this change | EnergyPlus twin UI polish, NF app `energyplus-twin`, unversioned twin HTTP API (`/api/…`), thin twin-host service page, Digital twin tab shows 3D only with thermostat zoom. |
| 2026-12-26 | this change | PR #65 follow-up: keep NF app id `boptest-twin` (URLs + twin_config.json); twin host controller picker; accurate FMU/controller_id docs; Windows Python discovery in JS tests; weather on outdoor callout. |
| 2026-12-26 | this change | Lesson 14 demo API (`/v1/demo`, `/v1/controllers`, `controller_id` on runs, `/v1/runs/reset`); UI shows weather and controller; `eplus-twin` NF app (no BOPTEST/Unity in default deploy); docs and FMU build steps; verified on Python 3.14.11. |
| 2026-12-26 | this change | Lesson 14 docs: generic edge/twin-host topology, table of where CDL, FMU, EnergyPlus and the R3F viewer run; Chicago EPW called out; root README Lesson 14 blurb; bindings/fmu/twin_viewer cross-links; fix Lesson 10 EnergyPlus twin markdown table. |
| 2026-12-23 | this change | Replace the default Lesson 9/10 browser twin with `energyplus-twin/viewer` (React 19 + Vite + R3F): minimal HUD, heat-shaded Lesson 1 geometry, optional EP wall overlay, NF bench chart via `GET /api/v1/point/data`; Unity WebGL kept at `/unity/` (Flask) and `static/unity/` (NF). Attribution in `energyplus-twin/viewer/ATTRIBUTION.md`. |
| 2026-12-23 | this change | Lesson 14 described as a generic engine-agnostic Postgres twin API; Lesson 11 per-system matrices and Lessons 9/10 shared `twin_ui.js` overlay noted; paper rebuilt with these updates. |
| 2026-12-23 | this change | R3F twin (PR #55): camera animation only on focus transition; overview vs thermostat focus; honest Floor/outside-wall labels; NF `STAT ZN-T` on `default` layer with `DEG_F`→°C; distinct headless screenshots + orbit drag check. |
| 2026-12-23 | this change | Critique fixes: Lesson 10 answers travel as run-log events because NF drops return values; viewer loads from the Pi over plain HTTP; honest stopped, paused and stale states; first `live_nf` test, 10/10; Lesson 0 rerun; Lesson 9 live start no longer restarts a session; docs and paper updated. |
| 2026-12-22 | PRs #45-#49 | Paper reframed around digital twins with a BOPTEST catalog and VAV bench; Lessons 13 and 14; Lesson 10 bridge moved into the page, plain framework file, split-host docs. |
| 2026-12-22 | PRs #41-#44 | Lesson 10 session integrity and three-state FPT results; versioned case profile and thermostat parity with a recorded FMU trace; staged EnergyPlus probes and separate heat, electricity and compressor runtime; Lesson 12 offline replay; paper and READMEs updated. |
| 2026-12-22 | PR #40 | Real Lesson 9 (BOPTEST Docker + Flask + Unity) and Lesson 10 (NF-served Unity, NF hook to BOPTEST, `boptest-sdk` audit, FPT, split-host bench diagram); EnergyPlus BAS points list moved to Lesson 11; Typst course paper in `paper/`. |
| 2026-12-20 | PR #39 | Add standalone Lesson 10 EnergyPlus BAS points list and separate Lesson 8 requests from delivery. |
| 2026-12-08 … 2026-12-12 | (see git) | Earlier course history: EP calibration, OpenStudio, 1R1C/Modelica physics, CDL, Unity viewer. |
| 2026-12-13 | a9ae095 (#25) | Drone audio (now Lesson 5 / `tutorial05`): runtime AudioListener, VCA21 waveforms, WebGL unlock. |
| 2026-12-13 | d2ff52e (#26) | Radical simplify: drop Modelica physics; outline 0 EP+SciPy, 1 OpenStudio, 2 CDL, 3 deploy, 4 viewer, 5 BOPTEST, 6 Alfalfa. |
| 2026-12-13 | this change | Second pass (PR #27): insert Lesson 3 CDL→JSON (graph JSONL); Lesson 4 deploy from that JSONL; renumber viewer/BOPTEST/Alfalfa to 5/6/7; L1 heat-balance blurb; L2 co-sim wording; Alfalfa comparison + digital-twin note; `--smoke` = 0–5. |
| 2026-12-13 | follow-up | Lesson 4: repo-relative paths in `normal_hook.js` / `.bog` (byte-stable); Lesson 0 G36 control step after G14. |
| 2026-12-13 | this change | Lesson 2 external thermostat: CDL heat+cool Booleans drive IdealLoads availability (not DualSetpoint decisions); winter+summer windows; UDP `cdlCooling`; Lesson 0 G36 comfort hard-ish constraint. |
| 2026-12-13 | follow-up | Fix IdealLoads IDF patcher (do not rewrite EquipmentList); E+ Severe/Fatal before FMU close; tests ignore G36 JSON; tracked `normal_hook.js` stays on house.json defaults; require heat/cool actuation; Lesson 3 .mo/fixture check; Lessons 6/7 SKIP-only + heat/cool overrides. |
| 2026-12-13 | follow-up | Lesson 2: CDL stages IdealLoads via supply-air actuators (Air Mass Flow Rate + Air Temperature); DualSetpoint stays valid house setpoints. |
| 2026-12-13 | audit | Lesson 0: missing comfort temperature data now fails; G36 records optimizer stop status and docs avoid promising savings. Lesson 1: reject failed G14 handoffs and require complete monthly meters. |
| 2026-12-13 | follow-up | Cosim plots → gitignored `results/` ( `--update-images` for tracked); `run_all` requires `--controller fmu`; honest 20–26 C comfort print; cool supply ~12 C + humidity ratio actuator. |
| 2026-12-13 | engineering review | Check meters, solver status, actual supply node and interval energy. Validate fixture parameters, distinguish deployment examples and report stub status separately. |
| 2026-12-13 | FMU lab | Lesson 2A–2D covers FMU export, scripted inputs, house feedback and separate controller memory. Lesson 4 can compare the generated JS with the real FMU in Node. |
| 2026-12-13 | CXF lab | Lesson 4 optional CXF lab runs modelica-json and pybog separately from the default fixture. Check unit metadata, graph agreement and offline archive diagnostics. |
| 2026-12-13 | Telemetry | Lesson 5 traces an FMU heating call through EnergyPlus into UDP and CSV. Distinguish control wiring, live samples and interval means. |
| 2026-12-14 | PR #30 follow-up | CDL-centric READMEs; pybog-primary Lesson 4; Lessons 8–9 placeholders; link checker test. |
| 2026-12-14 | PR #30 round 4 | `export_sequence` self-check from `.mo` uLow/uHigh; FMU plateau tests read band from `.mo`; L2 exercise README + re-export note. |
| 2026-12-14 | Controls review | Keep supply settings fixed when setpoints change. Test both CDL bands and the FMU interface, document measured switching and temperature excursions, stop on configured CXF export errors and exercise two independent FMU instances in Lesson 7. |
| 2026-12-14 | Windows logging | Exercise the configured CXF path with redirected Windows output so status messages cannot hide a translator error. |
| 2026-12-19 | this change | Track verified Lesson 0/1/9 PNG charts under `labs/tutorial*/images/`; polish READMEs for GitHub walkthrough (Lesson 9 blast, CDL/NF anchor links). |
| 2026-12-19 | this change | All-electric little-house PTHP across Lessons 0–9 (`labs/heat_pump_idf.py`); electric-only GL14; Lesson 3 modules `cosim_engine.py`, `cosim_lib.py` (+ `cosim_*` helpers); `calibrate_scipy_*` split; deadband bench naming; CDL→NF mapping in Lesson 2/4 READMEs; Lesson 9 digital-twin cadence note. |
| 2026-12-19 | follow-up | Smoke fixes: `Fan:OnOff` IDD field order; patch heat pump after OpenStudio translate (Lessons 1/3/9); Lesson 1 runs EnergyPlus on patched IDF; `cosim_config` adds `tutorial02` to `sys.path`; Lesson 2 `find_omc()` Windows discovery. |
| 2026-12-19 | follow-up | PTHP zone wiring: inlet/exhaust NodeLists + blank return on `ZoneHVAC:EquipmentConnections`; OpenStudio replace strips IdealLoads NodeLists; wiring regression tests (`assert_zone_hvac_wiring`). |
| 2026-12-19 | follow-up | EP 26.1 setpoint actuators use `Zone Temperature Control`; PTHP rated flow 0.28 m³/s; Lesson 5 refreshes Lesson 01 `house.idf` when `heat_pump_idf.py` is newer. |
| 2026-12-19 | follow-up | Strip IdealLoads HVAC by semicolon-delimited IDF object header (not regex on field lines) so OpenStudio multi-line `EquipmentList` keeps `Output:Meter:MeterFileOnly` rows. |
| 2026-12-19 | this change | All-electric PTHP little house: Lesson 3 co-sim drives thermostat setpoints + CDLHeatPumpAvail; Lesson 0 GL14 on electricity only; blast and viewer outputs updated. |
| 2026-12-24 | twin viewer controls | Named session states with elapsed time and plain errors, run length and step size, simulation clock and progress, one zone setpoint with ±1 degree, fan override (`oveFan_u`), heating-unit drawing adapted from kelva-bms (MIT), fail after 30 s when the BOPTEST worker is busy. |
| 2026-12-24 | EnergyPlus twin server | Lesson 14 ships a server for the calibrated Lesson 0 house (live minute clock, fast day, Guideline 14 JSON, SQLite behind a repository interface). Lesson 10 adds the `eplus-twin` hook with the CDL thermostat and the unit check from Lesson 8. The viewer opens this twin on Normal Framework and on the server itself: callouts orbit with the house, real and simulated values have their own font and colour, relays show their read-back, Guideline 14 has a tab. The house is no longer drawn mirrored. |
| 2026-12-24 | HVAC schematic and bindings | New tab that draws `schematic.json` (typed nodes, ducts and pipes) from the shared run. Vendor-neutral `energyplus-twin/bindings` with schemas and `check.py`; `deploy_nf.py` keeps device points in one `bindings` list. Outdoor and Real zone callouts moved clear of the side panels. |

## Planned

- Rebuild the Lesson 5 Unity viewer with HTTP allowed and source-neutral panel labels, then drop the https-name step in `deploy_nf.py`.
- Fuller Guideline 36 CDL slices beyond the zone thermostat.
