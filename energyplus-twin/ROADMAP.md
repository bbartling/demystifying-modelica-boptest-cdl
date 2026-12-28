# From the test house to a multi-zone building

Review baseline `d6b148b`. This is a working checklist for one increasingly complex building. The goal is to predict zone and leaving-air temperatures every minute, compare with time-aligned measurements and explain discrepancies. The house and BACnet bench are synthetic. Passing their tests establishes software behavior only.

Start with A, then run the two-zone experiment in B before investing in a full building. Keep the edge and cloud runtime independent of Normal Framework (NF). Use NF as one data source and controller host. Open a GitHub issue for a checkbox when implementation starts, link the PR and record evidence before checking it off.

## Deployment choices

| Placement | Edge responsibility | Simulation responsibility |
| --- | --- | --- |
| Small bench | NF serves the viewer and hook on a small Pi. Keep builds off the device. | Run EnergyPlus on a separate workstation. |
| Larger edge host | Run the selected integration adapter alongside the twin. Keep local control available during network loss. | Size the host from the large-model benchmark and verify engine CPU architecture support. |
| Hosted service | Buffer field data locally and initiate authenticated outbound connections. Retain local safety logic. | Isolate sites, authorize access, meter resource use and enforce quotas before offering a paid service. |

- [ ] Replay one timestamped fixture through NF and a standalone adapter with no NF installation. Compare normalized points, actuator inputs and predictions within documented tolerances. Keep framework IDs, authentication and point discovery out of the physics model. Change only adapter settings and service URLs when moving the same model between hosts.

## A. Make a single simulated day trustworthy

The following observations came from local EnergyPlus 26.1 probes and code review. The baseline passed 40 targeted Python tests and 53 viewer tests despite these gaps.

- [x] **A1. Fix scheduling.** At 600× speed, two 600-second updates arrived at 1 and 11 seconds. Expect 1 and 2. Test elapsed model time independently of internal minute count, including paced batch, cancellation and a slow step. See `twin_server/runner.py` and `eplus_adapter.py`.
- [x] **A2. Synchronize controls.** Default to 60 seconds and explicitly request it for minute-based CDL, FMU and NF loops. Verify the accepted interval. A day should have 1,440 controller advances. Preserve explicit coarse runs and label their sample resolution. The baseline stored 145 samples at 600 s and 1,441 at 60 s including initialization.
- [x] **A3. Release equipment calls.** In January, heat 1 then 0 retained 23 °C and 3,500 W. Define off, omitted, relinquished and simultaneous requests. Test both command paths, cooling transitions, stale inputs and precedence. Keep simulated control separate from field writes.
- [x] **A4. Protect model edits.** A comment-only edit succeeded but the calibrated artifact returned HTTP 500. Preserve the scored original. Reject invalid edits and unknown reverts before stopping active runs. Test apply, download, comparison and revert.
- [x] **A5. Validate candidate models.** Parse IDF or epJSON, check references, run an isolated smoke simulation and resolve required handles before publication. Test legal IDF whitespace and alternate timesteps. Store diagnostics on failure.
  - Evidence: `tests/test_model_checks.py`, `tests/test_energyplus_service.py` (PublicationTests).
- [x] **A6. Make runs reproducible.** Pin each run to immutable model, bindings, geometry, weather, controller and engine versions. Persist revisions alongside the database across container replacement. Replay an older run after an edit.
  - Evidence: `tests/test_energyplus_service.py` (ReproductionTests): an old run is repeated with difference 0.0 after the model changed. Geometry of the 3D view is not part of a manifest.
  - Done: model revisions persist on the data volume, and each run is tied to its model text ([evidence](#deployment-verification-and-persistence)).
- [x] **A7. Check time boundaries.** A midnight start currently yields its first end-of-minute sample at 00:01. Specify initialization, interval start/end, spin-up, leap days, local standard time, DST, restarts and gaps. Verify a day against a timestamped input fixture.
  - Evidence: [Time](OPERATIONS.md#time) and `tests/test_minute_clock.py`. Gaps of field data are handled by `clock.align`; no field source uses it yet.

### Verification after the first fixes

Local EnergyPlus 26.1 returned the two coarse updates at 1.02 and 2.00 seconds. The default daily run stored 1,441 samples. The January heating test dropped from 3,500 W to zero on the next sample. The scored download returned HTTP 200 after a comment edit. The controller loop test uses a simulated HTTP peer. Live FMU and NF commissioning remain separate checks.

## B. Prove the design on one larger air system

- [x] Generate and [replay one day](examples/two_zone/README.md) of minute samples for two unequal zones with a shared DX VAV air handler. The static viewer uses a simplified isometric diagram. Live bindings and plant extensions remain open.

Build a fixture with one AHU, outdoor and return air, a cooling coil, supply fan and two VAV boxes with reheat serving zones with different loads. Then replicate terminals and add a second AHU sharing a chilled-water loop. Reuse the [equipment inventories](../demystifying-modelica-boptest-cdl/labs/tutorial11/README.md), [bindings](bindings/README.md) and [replay pilot](../demystifying-modelica-boptest-cdl/labs/tutorial12/README.md).

- [x] **B1. Define the equipment graph.** Stable IDs connect zones, air and water ports, equipment, points and control sequences. Preserve flow direction, units, location relative to fan/coil, quality, source and writable capability. Check missing, duplicate, ambiguous and incompatible bindings.
  - Evidence: `GET /api/model/graph`, GraphTests. Control sequences and sensor quality are not in the graph.
- [x] **B2. Generate the worker map.** Replace `ZONE ONE`, PTHP, supply-node and wall constants in `twin_server/eplus_worker.py` with per-model specs. Discover actual handles. Fail clearly on missing required points and mark optional ones unavailable. Add a zone without editing Python or React.
  - Evidence: a zone added to the text appears with its points, with no Python or React change (GraphTests).
- [ ] **B3. Test controls.** Log requested command, effective actuator value and sensed feedback separately. Verify supported actuators for each equipment type. Compare native EnergyPlus, replayed BAS commands and external CDL/FMUs under identical weather. Check timers, saturation and simultaneous demands.
  - Done: requested, applied and sensed values with their owner at `GET /api/runs/{id}/control`, and both zones driven one actuator at a time (TwoZoneTests). Open: comparison with BAS replay and CDL/FMU on this model.
- [ ] **B4. Validate coil physics.** Separate electrical input from delivered thermal rate. Compare entering/leaving temperature, humidity, dry-air mass flow, water flow and valve feedback. Check sensible and total heat balance, fan heat and zero-flow masking. Identify unavailable observations explicitly.
  - Done for simulated runs: `GET /api/runs/{id}/airside`, `tests/test_airside.py`. Open: water coils and measured data.
- [ ] **B5. Benchmark building size.** Run the house, two-zone fixture and a representative large model on the target edge device. Record warm-up, peak memory, step p50/p95/max, missed 60-second deadlines, storage/day and rendering latency. Include simultaneous plant and terminal demand. Decide capacity from these measurements.
  - Done: engine time and memory of the house and the two-zone model ([results](examples/sensitivity_results.md)). Open: a large model and the target edge device.

## C. Compare field observations without leaking future data

- [ ] Ingest NF, replay files and eventually direct BACnet through a common backend interface. Save source time, arrival time, units and quality. Exercise offline buffering, duplicates, out-of-order data and independent sensor failures with the browser closed.
  - Done: one format for recordings with source time, arrival time, unit and quality, from a file or from memory ([FORECAST.md](FORECAST.md), `tests/test_telemetry.py`). Open: a live source.
- [ ] Separate TMY demonstration, historical weather, measured live weather and forecast runs. Include humidity, solar and wind where available. Flag substitutions and missing inputs. Preserve the weather actually available at prediction time.
  - Done for recordings: four kinds of weather with their own names, and the weather known at each decision is stored with the step.
- [ ] At minute t, freeze available inputs and record the prediction for t+1 before reading the target. Distinguish retrospective command replay from a forecast. Compare against persistence and report coverage, bias, MAE and drift by zone, mode and horizon. Check longer horizons as well.
  - Done for one minute on made data, against two simple rivals ([results](examples/forecast/RESULTS.md)). Open: longer horizons, real data, weeks without interruption.
- [ ] Fit electricity and gas on actual billing intervals with matching weather. Keep parameter bounds and uncertainty. Label the current Q4 subset as retrospective until excluded from fitting. Evaluate unseen periods separately. Monthly energy agreement alone cannot validate minute-level temperature or coil response.
  - Done with made bills of both fuels, and a second year that was not used ([results](examples/calibration/RESULTS.md)). Open: real bills and weather.
- [ ] Run blinded synthetic cases with sensor bias, low airflow, fouled coil, stuck damper, clock skew, missing data and no fault. Score false alarms, detection delay and diagnosis ranking. A residual warrants investigation. Require independent evidence before attributing a sensor or balancing fault.
  - Done on made days with hidden labels ([results](examples/diagnosis/RESULTS.md)). Open: smaller faults, two faults at once, a stuck damper, real data, and a place in the service.

## D. Make the UI and agent workflow scale with the model

- [ ] Generate geometry and schematics from the same revision. Triangulate concave polygons and openings. Test five-sided surfaces, shared walls, multiple floors and selection by stable ID.
- [ ] Link a zone in 3D to its upstream equipment, schematic, commands and trends. Display actual, predicted, signed difference, timestamp and quality. Mark gaps, stale readings and accelerated runs. Include units and an accessible table.
  - Done for the schematic in the Forecast tab. Open: the 3D view.
- [ ] Replace serial browser point reads and discarded trace requests with batched or incremental updates. Test partial failures and large point counts. Add screenshot tests for dense schematics, overlapping labels, missing data and tablet layouts.
- [x] Give agents a schema-driven inspect → propose → validate → preview → compare → publish workflow. Preserve diffs and rollback. Prove an agent can add a zone, bind points and render both views without changing shared components.
  - Evidence: `workflow` in `GET /api/agent`, [PHYSICS.md](PHYSICS.md), `tests/test_physics.py`. The 3D view still draws the house only.

## E. Before a field pilot

- [ ] Start read-only. Keep simulated commands out of the physical write path. Any future writes need independent local interlocks, limits, leases, watchdogs, feedback and audited authorization. Test loss of network, browser and controller on the bench.
- [ ] Wire authentication through deployment and clients, restrict allowed origins, scope model edits and run resets, isolate simulation workers, bound resources and lock dependencies. Verify denied requests leave existing runs intact.
  - Done: roles, origins, limits on requests, runs and experiments (`tests/test_security.py`). Open: locked dependencies, a token in the Lesson 10 hook, a limit on stored imports, and isolation of simulation workers beyond a process.
- [ ] Verify retry safety and atomic run updates, especially for duplicate advances, concurrent edits, stale versions and interrupted restarts. Document recovery and storage retention on the edge.
  - Done for model edits: concurrent, stale and interrupted publications, paired backup, restore and import. Open for storage limits on the edge, and for runs:
  - [x] **High.** Two requests at the same time with one `Idempotency-Key` create two runs. Reserve the key before anything happens. See `create_run` in `twin_server/api.py`.
  - Evidence: `tests/test_run_concurrency.py`.
  - [x] **High.** A second `advance` is accepted while the first is still being solved. Reserve the run until the job is done, cancelled or failed. See `Runner.advance`.
  - Evidence: `tests/test_run_concurrency.py`.
  - [x] **High.** Two input writes at the same time with one `If-Match-Version` are both accepted. Check the version and apply the write in one step per run. See `write_inputs` in `twin_server/api.py` and `Runner.write`.
  - Evidence: `tests/test_run_concurrency.py`.
  - [x] **Medium.** `duration_s` is not aligned with `step_seconds`: 61 s at 600 s steps runs 600 s. Refuse it, or round and report the effective length before the start.
  - Evidence: `tests/test_run_concurrency.py`.
  - [ ] **Medium.** One server owns a run database, now enforced with a file lock on one computer. Define ownership and leases before runs move to several processes or hosts.
  - [x] **Medium.** An input is still accepted between the stop of the engine and the end of the run. Refuse writes once stopping begins.
  - Evidence: `tests/test_run_concurrency.py`.

The original review did not verify the live NF hook, physical BACnet, compiled FMU, container replacement or browser rendering. Keep those as integration gates.

### Deployment verification and persistence

The first Windows verification passed 353 Python tests with four skips and 55 viewer tests, and the viewer production build completed. The Python run emitted SQLite unclosed-connection resource warnings. The run database was never closed; the server now closes it on shutdown.

On that version, a model edit was lost when its container was replaced on the same volume. Model revisions are now in `/data/models.db`. Evidence, all with the synthetic house:

| Check | Test |
| --- | --- |
| Two edits, a short run, a killed and replaced container, exact history and text, revert, second run, second volume, lost store, refused, interrupted, aborted and paired restore, restore as root, full disk | [`examples/persistence_check.py`](examples/persistence_check.py) on real containers, in CI |
| Writer killed after pages reached the disk, a restore, `--resume` and `--abort` killed at each file operation, prepared files missing, damaged or exchanged, wrong and empty run databases, exchanged stores, runs without their model, tokens across a restore, edits against runs being created, damaged, truncated and newer files, database-only volume, import of older files, pruning, closed connections | [`tests/test_model_store.py`](../tests/test_model_store.py) |

Not shown: power loss on real edge storage, network file systems, and the Windows variant of the recovery lock.
