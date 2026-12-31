# Calibrating a building before and after connecting the BAS

Use this guide with [Tutorial 0](../demystifying-modelica-boptest-cdl/labs/tutorial00/README.md), the [offline SciPy example](examples/calibration/README.md) and the [machine-readable parameter catalog](data/calibration_policy.json). The catalog is also returned under `calibration` by `GET /api/agent`. The viewer's **Calibration & VAV lab** opens at `/viewer/?lab=calibration`. Fit plan exports a proposal for human and agent review. It never runs or edits a field model.


## Five things that are easily mixed up

| Name on the page | What happens | Changes the model? | Where |
| --- | --- | --- | --- |
| Stored score | A file is read. Nothing is simulated. | no | `GET /api/calibration/guideline14` |
| A fresh year | EnergyPlus simulates 365 days now. | no | `POST /api/annual`, then `GET /api/experiments/{id}` |
| A repeated calibration | The year of a calibrated import is simulated again, with the text, weather and bills of its stored check. | no | `GET` and `POST /api/calibration/imports/{import_id}/repeat` |
| Fit | Parameters are changed until the energy meets the bills used for it. | makes a candidate, on request | `POST /api/calibration/plans/{plan_id}/fit` |
| Holdout | The fitted model is compared with bills that the fit did not see. | no | part of the answer of the fit |

A fresh year names its controller, time step, weather file, setpoint schedules, model revision, physics settings and EnergyPlus build. With the model's own controller the bundled house repeats the stored months to 0.01 kWh.

**Repeat a calibrated import.** The preview names the text, engine, weather bytes, calendar, schedules, time step, the bills with the request they came from, and the time that earlier repeats took. Nothing runs yet. Its `preview_sha256` starts one simulation, once: a second click gives the same one, and when an input changed the start is refused. The days are counted while it runs, and `DELETE /api/calibration/repeats/{repeat_id}` stops it without a result. The answer is kept for good beside the import. It never changes the stored check, the score or the model. A repetition shows that the result can be had again. It says nothing about bills that a fit did not see, and nobody told the server whether the model was fitted to those of the check. If it differs, look at the engine first. In the viewer: **Guideline 14**, part 2.

EnergyPlus runs a year with the schedules and thermostats of the model file. No FMU is needed. `"controllers": ["native", "cdl_thermostat"]` adds a second year in which the shared CDL thermostat decides once a minute from the same setpoint schedules. It needs a plain dual setpoint in every controlled zone, and refuses other models by name. In the bundled house the two differ by 0.7 % in electricity and 0.2 K RMS in zone temperature. The CDL year uses less for the fan and for cooling, and more for heating. It has no minimum on and off times, which the edge service adds, so its number of starts is not that of a real unit.

## Start with a question the meter can answer

For a first office with only monthly utility data, start with one effective internal electrical load and one weather-sensitive parameter such as a leakage multiplier. Only use that pair if the sensitivities are distinguishable. If you have an audited lighting inventory, lock it and use plug loads. With measured leakage, fix leakage too. An optimizer cannot create evidence for a missing schedule.

The lesson's [bounded, scaled Nelder–Mead search](../demystifying-modelica-boptest-cdl/labs/tutorial00/calibrate_scipy.py) fits infiltration and lighting to synthetic electricity bills. Lighting and equipment in the [house](model/house.idf) are both always on. The demonstration has no occupancy object. Adding a people slider would first require adding a physical load and a schedule. The old Q4 slice uses months already seen during calibration.

### What the house experiment found

The viewer contains 27 actual annual simulations at 15-minute zone steps. These are discrete model runs. The browser selects among them without interpolation or a running solver. At 0.39 ACH the following alternatives have identical combined design watts per square metre.

| Lighting W/m² | Plug W/m² | Annual electricity kWh |
| ---: | ---: | ---: |
| 4 | 10 | 15,198.78 |
| 8 | 6 | 15,215.10 |
| 12 | 2 | 15,232.77 |

Only 34 kWh separates the extremes, about 0.22% of annual consumption. Different radiant and convective fractions still affect the zone. The result supports locking one density until separate evidence arrives. The small spread is specific to these schedules, constructions and weather.

## Step 0 · Prepare the evidence

1. Define the meter boundary. Identify shared central plants, tenant loads, PV, exports, process loads, domestic hot water and excluded buildings. Save meter multipliers and read dates. Account for estimated bills, replacements, missing reads, leap days and clock changes. Convert fuel quantities using the supplier's heating-value basis. Keep delivered thermal energy separate from purchased fuel. See [ASHRAE Handbook, energy management](https://handbook.ashrae.org/Handbooks/A23/IP/A23_Ch37/a23_ch37_ip.aspx).
2. Match historical weather, site time and the actual operating calendar. Sum energy over each meter's own half-open read interval. Integrate power with actual elapsed time. Never compare a typical-year July with a specific July and call the difference a fault. Keep historical replay and forecasts separate.
3. Verify zones, areas, interzone surfaces, envelope assemblies, glazing and shading, installed equipment, capacities, fuel types and control topology. Freeze documented values. Repeated autosizing during calibration can change installed capacity. Prefer measured equipment sizes and record sizing assumptions.
4. Separate training, model selection and untouched evaluation dates chronologically. Include heating and cooling conditions where possible. For a single year, use blocked seasonal sensitivity checks and flag untested seasons. Reusing the same holdout for many decisions consumes its independence. The example implements two splits. Reserve a third period externally when selecting between models.
5. Establish a baseline. Plot each fuel against outside temperature and billing days. With intervals, plot weekday/weekend profiles and overnight baseload. A large constant offset, a weekend mismatch and a cold-weather slope suggest different experiments. First correct obvious calendar and meter errors.

## Which controls to expose

These are candidate investigations. For each change specify the model object and field, physical units, evidence source, plausible range, initial value, spatial scope, time validity and rollback revision. Bounds come from site evidence. The example's numeric bounds are for its synthetic house only.

| Candidate | Widget and time to unlock | Test before accepting |
| --- | --- | --- |
| Infiltration | One bounded leakage multiplier per exposure class or operating ACH for a simple zone. Use envelope test data or unoccupied decay. | Separate intentional outdoor air and pressurization. ACH50 is a test-pressure result. Avoid adding design infiltration twice with AirflowNetwork. Inspect wind and temperature dependence. |
| Lighting and equipment | W/m² plus a separate fractional schedule. Lock one factor of each density × schedule product. | Compare circuit inventory and nighttime/occupied power. Separate constant server loads. Check sensible, latent, radiant and return-air fractions. |
| Occupancy | Peak people per floor area or headcount, weekday/weekend fractions, lunch and special-day exceptions. | Use counts or independent proxies. CO₂ depends on ventilation and generation. Do not infer both occupancy and ventilation from a single CO₂ trace. |
| HVAC hours | Day-type calendar with fan, plant, warm-up and setback events. Start from the actual schedule. If uncertain compare a small list of credible shifts. | Check fan proof, power edges, optimum start, holidays and overrides. Availability, compressor operation and cooling demand are distinct. |
| Cooling enable | Discrete season, outdoor lockout, economizer logic, occupied and unoccupied modes. | Replay actual enable and stage commands. Compare with compressor status, valve response, mixed air and fan operation. Avoid fitting a free switch every minute. |
| Heating and gas | Separate non-heating baseload, system efficiency or distribution losses only with corroborating data. | Check summer gas, simultaneous reheat, boiler part load and return water. A cold-weather slope alone cannot separate leakage and efficiency. |
| Envelope and solar | Group uncertain U-values, effective exposed mass, SHGC or shade schedules by assembly and orientation. | Compare free-floating drift and sunny vs cloudy perimeter response. Check sensor placement and solar data first. |
| Fans, air and VAV | Minimum terminal flow, fan power curve and static reset, outdoor air fraction and damper behavior. | Use stable measured flow, fan kW, pressure and TAB evidence. Preserve ventilation, freeze protection and interlocks. Equipment settings here are simulation inputs. |
| Coils | Capacity or UA multiplier where the coil model supports it. Fix design curves when unsupported by field data. | At nonzero flow compare matched sensor locations, entering/leaving moist-air enthalpy, fan heat and water conditions. A valve command alone is not a flow measurement. |

EnergyPlus documents [internal gains and schedules](https://bigladdersoftware.com/epx/docs/25-1/input-output-reference/group-internal-gains-people-lights-other.html) and [infiltration models](https://bigladdersoftware.com/epx/docs/25-2/engineering-reference/infiltration-ventilation.html). In a multizone building, start with shared parameters for comparable spaces. Split a zone out only when independent observations show a persistent difference.

## How the agent should search

- Keep schedule alternatives and solver families outside the continuous optimizer. Compare a small documented set on common periods. For continuous inputs, perturb each by a meaningful amount inside its bounds and record per-fuel, per-period response vectors. Discard effects smaller than data uncertainty. If two scaled vectors are nearly parallel or opposite, lock one input or seek another measurement.
- Normalize inputs to [0,1]. Try bounded Nelder–Mead for a small nonsmooth problem. [SciPy clips simplex vertices at bounds](https://docs.scipy.org/doc/scipy/reference/optimize.minimize-neldermead.html). Inspect boundary hits, repeat from several starts and budget evaluations before scaling up. A flat optimum or repeated distinct solutions is uncertainty, not evidence that any one is true.
- The starter minimizes the mean across fuels of each fuel's mean squared interval residual divided by its squared training mean. An optional penalty discourages departures from the prior relative to the range. Document other weights. For uneven read lengths, examine daily residuals too. Preserve a separate per-fuel energy report even if optimizing a composite loss.
- Save source hashes, date partitions, evaluated settings, engine diagnostics, termination reason and predictions. Reject failed runs and investigate warnings. Compare held-out improvement against a simpler baseline. Do not publish a candidate solely because an optimizer returned success.
- Use a stated error convention. Here positive bias means billed minus modeled. Tutorial 0 uses p = 1 and the historical monthly screening limits of absolute NMBE ≤ 5% and CV(RMSE) ≤ 15%. The offline diagnostic reports training p equal to fitted parameter count, and p = 0 for predictions on unseen data. Recompute with the project's required convention before comparing scores. Small samples are flagged. These examples do not certify compliance. Specify the edition and applicable addenda in the M&V plan, including whether [Guideline 14-2023 and its addendum](https://www.ashrae.org/file%20library/technical%20resources/standards%20and%20guidelines/standards%20addenda/g14_2023_a_20251029.pdf) apply.

## Heat balance decisions before fitting

Choose the model form from physical evidence, then hold it fixed for a fit. These settings address different equations. The names and defaults below were checked against the installed EnergyPlus 26.1 IDD. The linked [simulation parameter reference](https://bigladdersoftware.com/epx/docs/25-1/input-output-reference/group-simulation-parameters.html) explains the algorithms.

| Layer | Starting point for a conventional mixed-air office | When to test an alternative |
| --- | --- | --- |
| Surface conduction | `HeatBalanceAlgorithm = ConductionTransferFunction` | Use CondFD for phase-change materials or temperature-dependent properties with appropriate material data. Compare at a common supported timestep. See [conduction finite difference](https://bigladdersoftware.com/epx/docs/25-2/engineering-reference/conduction-finite-difference-solution.html). |
| Moisture | Model zone humidity, ventilation and latent loads independently of wall storage. | Consider EMPD for surface moisture buffering or HAMT for coupled material heat and moisture transport only when material properties and humidity evidence justify it. |
| Zone air integration | `ThirdOrderBackwardDifference` | Cross-check `AnalyticalSolution` and, as a numerical comparison, `EulerMethod`. They change air integration. They cannot repair a wrong load schedule. |
| Surface convection | `TARP` inside and `DOE-2` outside | Test ceiling-diffuser correlations for compatible mixing systems, or adaptive correlations where flow regimes vary. Check exposure and terrain. Use room-air models or more zones if stratification invalidates a single mixed air node. |
| Solar and shading | Verify north axis, openings, obstructions and actual shade operation. | Check transmitted solar distribution assumptions for atria, complex interiors and significant interzone glazing. Check geometry constraints before changing distribution algorithms. |
| Time integration | Screen at a tested coarser step, then rerun shortlisted cases and controls at the target step. | Compare peaks, cycling, warm-up, convergence, hourly temperatures and annual fuel. A one-minute zone step does not guarantee minute-resolution input data or correct internal actuator timing. |

### Reproducible sensitivity experiment

Run `python energyplus-twin/examples/house_sweep.py /path/to/energyplus` from a clean calibrated checkout. The [generated data](viewer/src/lab/house.json) includes model and weather hashes. The operating model uses the same physics assumptions as the tutorial but changes the timestep. The following results are from the annual test with original parameters, independent of the rounded slider grid.

| Change at 3-minute steps unless stated | Annual electricity (kWh) | Largest absolute difference in hourly mean zone air (°C) |
| --- | ---: | ---: |
| Default reference | 15,255.01 | 0 |
| Analytical zone air | 15,255.51 | 0.077 |
| Euler zone air | 15,254.95 | 0.013 |
| Adaptive inside | 15,056.32 | 0.434 |
| Adaptive outside | 15,203.16 | 0.556 |
| CondFD | 15,258.17 | 0.074 |
| Default, 15 min | 15,239.67 | 0.321 |
| Default, 1 min | 15,257.72 | 0.057 |

In this fixture, convection choices moved hourly temperatures more than the zone air integration scheme. A five-minute CondFD request was automatically changed by EnergyPlus to 20 steps/hour, so the comparison above uses 20 throughout. The one-minute annual run completed with an out-of-range psychrometric input on March 21 at 10:27–10:28 and a wet-bulb convergence warning on November 24 at 15:15–15:16, model time. Inspect the surrounding coil, node flow, temperature and humidity traces before accepting residuals there. These are internal calculations, not measurements of a room. No root cause has been established.

## A worked plan before any point data

[The plan for bills of two fuels](examples/calibration/RESULTS.md) follows this guide for a made building: source, range and reason for every open number, slopes, similarity, a fit from three starts, a year that was not used, and two numbers that look alike in a bill. [FORECAST.md](FORECAST.md) covers what comes with point data.

## After connecting an IoT adapter

1. Preserve the commissioned revision. Store source timestamp, arrival timestamp, quality, unit, asset ID, command, effective actuator and measured feedback separately. Match simulation and sensor locations. A thermostat reading can differ from a zone mean, and supply fan outlet temperature differs from air after reheat.
2. Run read-only. At time t, freeze only information available then. Save predictions for t+1, t+15 and t+60 minutes before ingesting their targets. Evaluate thermal drift against persistence, grouped by occupancy, HVAC mode and horizon. Report coverage, MAE, bias, peak error and timing. Score replay with realized commands separately from genuine forecasts.
3. Estimate short-lived state corrections separately from slow physical parameters. Do not overwrite a prediction with the target and then score it. Retain a frozen comparison model. Suppress tuning on poor data, overrides, zero-flow coil conditions or suspected faults. A recurring residual triggers an investigation before a parameter update.
4. Periodically fit a small, bounded candidate using historical windows. Replay on untouched days across modes and verify that other zones and fuel balances do not regress. Keep the old revision available. Promotion and physical write permissions are separate engineering decisions. See [time-series subcalibration research](https://docs.nlr.gov/docs/fy19osti/70865.pdf).
5. For the [two-zone fixture](examples/two_zone/README.md), compare each terminal's mass flow and its zone response while sharing the same upstream SAT. The viewer is a static one-day simulation replay. Live weather ingestion, full VAV actuation and automatic online adaptation remain future work.

## The workbench: real bills on the server

The same rules as a service. `GET /api/calibration/start?version=` says from stored facts which of two paths applies and gives the next call.

- **An imported model that is said to be calibrated.** First repeat the claim with `POST /api/model/imports/{import_id}/verify-calibration`.
- **A fresh model.** Begin with the bills.

| Call | What it does |
| --- | --- |
| `POST /api/calibration/bills` | Keeps the bills for good, with a content hash. Units: kWh, MWh, GJ, MMBtu, therm (U.S.). ccf and m³ need the heating value of the supplier; none is assumed. |
| `POST /api/calibration/plans` | Names the holdout first. Then it moves each parameter up and down and says which ones the other bills determine. It simulates only the years of the fit bills. |
| `POST /api/calibration/plans/{plan_id}/fit` | Bounded, damped Gauss-Newton from three starts, on the fit bills only. The holdout is scored once, after the values are final. |
| `POST /api/calibration/fits/{fit_id}/candidate` | Makes a candidate with the plan, the hash of the bills and the scores in its note. Check and publish it as usual. |

A plan and a fit are background jobs. `DELETE` stops one and `/resume` goes on; finished simulations are read from the store.

### What happens to odd bills

A record is never repaired. One that can not be used stays in the store with its reason and is left out of the fit and of the score.

| In the bills | What happens |
| --- | --- |
| Estimated reading | Left out, and the next bill too, because it takes the error back. With `join_estimated` both count as one longer bill. |
| Overlap, or two values for the same days | All of them are left out. |
| The same bill twice, or the same meter under two names | Counted once. |
| Gap | Reported. The days are not filled. |
| Below zero; zero electricity | Left out. Zero gas is used. |
| Several meters of one fuel | Refused, unless `add_meters` says that they add up to the building. Then only periods that every meter has are used. |
| Change of the clock, 29 February | The simulated hours follow the clock of the building. A bill with 29 February is left out when the weather file has no such day. |
| A known fault | Give the interval and the reason under `exclude`. The model stays a model of the healthy building. |

The simulated energy is the sum of the hours between two readings, in the calendar year of the bill with its own weekdays. A weather file that joins several years can not be declared as actual. With measured bills and typical weather, infiltration stays locked.

### What may be fitted

Bills are tier 0: at most two numbers, and five usable bills for each. One is a constant electric load, the other infiltration. Occupancy, operating hours and the efficiency of the heating are listed with a reason why they stay locked. The timestep, the solver and other physics settings are not in the list. `steps_per_hour` only saves time: every case of the plan uses it alike, and `timestep_check` says what it changes. The page offers the step of the model or 15 minutes.

### How to read the result

- `scores` has NMBE and CV(RMSE) before and after, for fit and holdout and for each fuel, with n and p. `improves_holdout` compares CV(RMSE) on the holdout. This is no statement of compliance.
- `interval_95` holds only the scatter of the bills. `interval_95_with_locked` adds the doubt about the values that stayed locked, and it is often much wider.
- `expectation` shows what the answer would be if your expectation counted as a measurement. It does not count in the fit.
- `holdout_seen_before` names earlier plans that already scored or used bills of the same fuel and days, also in another unit or split. `same_values` is false when the numbers differ. Such a holdout is no longer an independent test.

Bills, plans and fits are in the database of the runs. Without `TWIN_DB` they end with the server.

### Tried on made bills

The two-zone model with gas heating, 12 + 12 fit bills of 2025 and 12 + 12 holdout bills of 2026, read on odd days, with 1 % scatter. The true values are 0.44 air changes per hour and 28 W/m² of plug load. The model begins at 0.3 and 25.

| Case | Infiltration found | Load found | Holdout CV(RMSE), electricity / gas | What the answer says |
| --- | ---: | ---: | ---: | --- |
| Only these two are wrong | 0.439 | 28.1 | 1.5 % / 1.3 % | |
| The burner has 0.72 and the model 0.80 | **0.498** | 28.2 | 1.6 % / 1.9 % | Scores are good and the leakage is wrong. Only `interval_95_with_locked`, 0.41 to 0.59, holds the truth. |
| Lighting, burner and cooling a little wrong too | 0.437 | **28.7** | 1.5 % / 1.5 % | The plug load carries the missing lighting. |
| Upper bound of infiltration 0.36, below the truth | **0.36** | **24.7** | 9.6 % / 10.8 % | The bound is named, and electricity is not better on the holdout. |
| Plug load given a small spread, so lighting is fitted | **0.470** | lighting **10.7** instead of 8 | 1.8 % / 4.0 % | The bills see one sum of both loads. The spreads that you give decide which one takes it. |
| An estimated bill that is marked | 0.439 | 28.1 | 1.4 % / 1.3 % | It and the next bill are left out. |
| The same estimate, not marked | 0.437 | 28.0 | 1.2 % / 1.3 % | The two errors cancel here. The misfit is 4.4 times what was assumed, and a warning says so. |

A good score on the holdout shows that the energy is right. It does not show that a value is the true one.

## What a verified score is tied to

`POST /api/model/imports/{id}/verify-calibration` simulates one year and compares it with 12 monthly values. The server then stores a receipt. It names the model text, the EnergyPlus build, the bills and the weather by the bytes that were simulated. A receipt is never changed. A second check adds another one.

- The score counts only for the inputs of a receipt. After a change of the installed weather file it no longer applies.
- For each fuel the newest check with the same inputs counts. One fuel outside the limits is enough for `not_reproduced`. Checks of every import with the same text count together. A damaged receipt makes a good answer `unknown`. For a run, the EnergyPlus of its manifest counts and not the one installed now.
- The store numbers its receipts, so the last of several checks in one second is known, also after a backup or a restart. Receipts of older versions have only a time in whole seconds. If such checks of different imports disagree in the same second, the score is `unknown` until somebody verifies again.
- A check from before receipts existed is `unknown`, unless its stored digest proves which weather it used.
- The fitted parameters may still be useful with other weather. The score does not say how good they are there.
