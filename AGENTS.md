# AGENTS.md

Guide for AI agents and contributors working on this repository, plus a running log of what has been improved. Read it before changing lessons, and add an entry to the enhancement log when you do.

## Purpose and layout

Hands-on building physics and HVAC controls course using open-source tools: EnergyPlus, OpenStudio, Modelica (OpenModelica), SciPy and ASHRAE CDL. One building runs through the whole course: a 10 m x 8 m x 3 m box that gains a gable roof over an attic, a south window and a north door, in Chicago O'Hare TMY3 weather. Its dimensions, constructions, loads and setpoints live in one file, [labs/house.json](labs/house.json).

| Folder | Lesson | Runner |
| --- | --- | --- |
| [labs/tutorial00](labs/tutorial00/README.md) | One-zone EnergyPlus box, synthetic monthly bills, ASHRAE Guideline 14 NMBE and CV(RMSE), grid search vs SciPy Nelder-Mead, winner saved to `results/best_model.json` | `run_all.py` |
| [labs/tutorial01](labs/tutorial01/README.md) | The box rebuilt with the OpenStudio SDK, then the roof, window and door | `run_all.py` |
| [labs/tutorial02](labs/tutorial02/README.md) | The house as one UA and one C (`house_rc.py`), heater sizing, analytical check, comparison with free-floating EnergyPlus | `run_all.py` |
| [labs/tutorial03](labs/tutorial03/README.md) | SciPy calibration of the house time constant, hold-out week, Python/OpenModelica parity; optional `scripts/free_fit.py` | `run_all.py` |
| [labs/tutorial04](labs/tutorial04/README.md) | CDL heating thermostat from Buildings Library blocks, nine checkpoints, closed loop with the house | `run_all.py` |
| [labs/tutorial05](labs/tutorial05/README.md) | Optional concept lesson: the house in a Unity viewer (EnergyPlus physics, OpenStudio SDK in the middle, Unity front end), geometry and hourly results export, live pyenergyplus stream over UDP, OpenStudio C# probe | `run_all.py`, optional `build_viewer.py` |

The course [README](README.md) has the lesson table, prerequisites and expected results. Each lesson README explains the engineering, the files and the checks.

## Toolchain and how to run

Reference Windows machine: PowerShell, Python 3.14 (`.venv`, from `requirements.txt`: NumPy, pandas 3, SciPy, Matplotlib), OpenModelica 1.26.3 (`omc` on PATH or `OMC_EXE`), EnergyPlus 26.1.0 (`ENERGYPLUS_DIR`, e.g. `C:\EnergyPlusV26-1-0`), OpenStudio SDK 3.11.0 (`OPENSTUDIO_DIR`; bundles EnergyPlus 25.2), Modelica Buildings Library 13.0.1 (`omc labs\tutorial04\install.mos`, once).

~~~powershell
.\.venv\Scripts\python.exe run_all.py                        # lessons 00-05, in order
.\.venv\Scripts\python.exe run_all.py --skip 2 3
.\.venv\Scripts\python.exe labs\tutorial00\run_all.py
.\.venv\Scripts\python.exe labs\tutorial01\run_all.py
.\.venv\Scripts\python.exe labs\tutorial02\run_all.py
.\.venv\Scripts\python.exe labs\tutorial03\run_all.py
.\.venv\Scripts\python.exe labs\tutorial03\scripts\free_fit.py   # optional, after Lesson 03 run_all
.\.venv\Scripts\python.exe labs\tutorial04\run_all.py
.\.venv\Scripts\python.exe labs\tutorial05\run_all.py
.\.venv\Scripts\python.exe labs\tutorial05\build_viewer.py      # optional, needs Unity 6
git status --short                                               # should print nothing
~~~

What passing looks like (reference values from the 2026-12-10 run; exit code 0 for every runner):

| Lesson | Checks | Reference numbers |
| --- | --- | --- |
| 00 | `PASS: baseline fails Guideline 14 monthly limits; calibrated case passes.`, `PASS: SciPy Nelder-Mead meets Guideline 14 monthly limits ...`, `PASS: best_model.json written with the winning model (Grid Search).`, then `PASS: Lesson 0 complete` (about 2 minutes) | Baseline electricity NMBE -43.27%, CV(RMSE) 44.84%; grid best (6 runs, 0.40 ACH, 8 W/m2) electricity 0.04% / 2.55%, gas 1.56% / 4.11%, score 6.66; SciPy Nelder-Mead best (30 runs, first GL14 pass on run 20) 0.397 ACH, 7.76 W/m2, electricity 1.93% / 3.34%, gas 0.21% / 3.48%, score 6.82; winner Grid Search |
| 01 | `Loaded winning Tutorial 0 model (Grid Search, 6 runs): 0.400 ACH, 8.00 W/m2, GL14 pass=True`, `PASS: the OpenStudio rebuild reproduces the Lesson 00 box`, `PASS: Lesson 1 complete` | Matched-input box 14,406.6 kWh and 124.7 therms (Lesson 00 and the OpenStudio rebuild); house 14,858.1 kWh, 128.8 therms |
| 02 | Two analytical `PASS` lines (max error about 0.0004 F), EnergyPlus environment `PASS` lines, `PASS: Lesson 2 complete` | UA 116.03 W/K, C 15,288,480 J/K, tau 36.60 h, heater 5,000 W; weather-week RMSE 1.470 C, bias -0.236 C |
| 03 | `PASS` for baseline and calibrated Modelica runs, `PASS: Python and Modelica numerical parity`, `PASS: Lesson 3 complete` | Calibrated tau 32.91 h; week 1 RMSE 1.470 -> 1.437 C; week 2 RMSE 2.816 -> 2.787 C |
| 03 optional free fit | All three starts `converged` True; exits non-zero if any start or profile point fails to converge | tau 16.67 h, C 3.51 MJ/K, UA 58.5 W/K, calibration RMSE 0.897 C, held-out RMSE 1.378 C; writes `results/capacity_profile.png` |
| 04 | Nine checkpoint `PASS` lines, `PASS: transitions at 60, 180, 360, 480 s`, mild and cold closed-loop `PASS` lines, `PASS: Lesson 4 complete` | Mild: recovery 3.85 h, 11 cycles of 3.40 h, duty 0.487; cold sizing case (-20.0 C): recovery 24.73 h |
| 05 | `PASS: 2 zones and 13 surfaces each have 8760 hourly values`, `PASS: live stream self-test`, `PASS: Lesson 5 complete`; optional `build_viewer.py`: `PASS: Unity scene built with 0 compile errors and 5 screenshots` | House run with OpenStudio's bundled EnergyPlus 25.2 (5 warnings, 0 severe); coldest January hour Jan 07 06:00-07:00 at -22.6 C outdoors: attic -23.4 C, room 21.0 C, window inside face 4.6 C; attic peaks 59.56 C (Aug 21); live stream 672 of 672 messages for Jan 1-7; C# probe lists 2 thermal zones and translates to 77 IDF objects |

Known harmless noise: OpenStudio's default meters, monthly reports and life-cycle cost objects give 9 to 13 EnergyPlus warnings per run, with 0 severe. Lesson 04 logs an OpenModelica warning "overriding TOutC with a small value or zero" on the 0 C mild day. When PowerShell captures output with `*>`, EnergyPlus's stderr line "EnergyPlus Completed Successfully." shows up as a `NativeCommandError`; that is not a failure. The root `run_all.py` checks live in `tests/` and run with `python -m unittest discover -s tests -v`. GitHub Actions runs those checks plus `--list` and `--dry-run`. There is no pytest suite or linter config, and CI does not install EnergyPlus, OpenStudio, or OpenModelica.

## Conventions

- **Plain, honest wording.** Say where a number comes from. The heater sizing temperature is the Chicago weather file's cold 0.4th percentile (-20.0 C), not a published 99.6% ASHRAE design value. Call the Lesson 04 -20 C run a "constant cold sizing case", not a "design day".
- **Numbers come from actual runs.** Never invent a README number; rerun the lesson and quote its output.
- **One source for the house.** Read `labs/house.json` (directly or through Lesson 02's `house_rc.py`); do not copy house values into other files.
- **Pass parameters explicitly.** Do not change module-level globals to pass a value (e.g. use the `capacitance=` argument of `calibrate.rc_solution`).
- **Fail loudly.** Check optimizer `success` flags and exit non-zero on non-convergence; runners use `check=True` and stop at the first failing step.
- **Generated outputs stay out of Git.** OpenModelica C/exe files, EnergyPlus output, results CSVs and plots are gitignored. Run `git status --short` after a run; it should print nothing. Write generated text files with LF line endings.
- **Public repository.** No site names, addresses, hostnames, client names or secrets.
- **Unity project (Lesson 05).** Commit only `Assets` (with `.meta` files), `Packages` and `ProjectSettings`; `Library`, `Temp`, `Logs`, `obj`, `UserSettings` and the exported `StreamingAssets` data are gitignored. The root `*.mat` rule (OpenModelica results) also matches Unity materials, so `Assets/Materials/*.mat` is re-included.
- **Branches and PRs.** Work on a branch and open a PR against `main`; the owner merges.

## Watch for

Patterns recent commits fixed. Check for each before opening a PR.

- **Design-temperature provenance (53035bd).** Calling the tutorial's weather-file percentile a "99.6% design temperature" or "design day" overclaims. Name the source: this Chicago TMY3 file's cold 0.4th percentile.
- **Leftover wording after a rename.** After fixing a term, `git grep` the old term across READMEs, scripts and Modelica comments. 53035bd left a few "design temperature" / "design-day" mentions in the Lesson 02 and 04 READMEs; PR #14 cleaned them up.
- **Mutating module globals (7c56992, fixed in 53035bd).** `free_fit.py` first set `calibrate.CAPACITANCE = c`. Pass the value as an argument instead, so later calls cannot pick up a stale value.
- **Multi-start agreement is not identifiability (53035bd).** Three starts landing on the same answer shows optimizer repeatability only. Use a profile plot (e.g. `capacity_profile.png`) to show how flat the minimum is.
- **Missing convergence checks (53035bd).** Report and enforce `fit.success` for every optimizer run, including inner profile fits.
- **Calibration sign and wording (d0ba228).** NMBE is bills minus model; say which is subtracted. Passing Guideline 14 does not prove the inputs are right.
- **Exercises that cite a scratch check (d0ba228, then 7c56992).** If a README cites a result, give readers a committed script that reproduces it.

## Build on this

- Extend the profile idea to the calibrated-tau case in Lesson 03 section 6, and to a profile over a solar-gain scale, to show what the free fit absorbs.
- Add a small check that greps tracked files for retired phrases ("99.6% design", "design day") so wording does not regress.
- Build the planned PyBog lesson (below) on the Lesson 04 reference trace.

## Enhancement log

Dates are commit dates in America/Chicago (CT).

| Date (CT) | Commit | What changed |
| --- | --- | --- |
| 2026-12-08 | b92ffad | Initial commit: 1R1C Modelica room models (cooling, heating, weather-driven), exact-solution check, EnergyPlus comparison. |
| 2026-12-08 | 02c4ace (#1) | SciPy 1R1C calibration lab with isolated OpenModelica builds and generated-output ignores. |
| 2026-12-08 | aa0389e (#2) | Windows fixes: pandas 3 read-only array in calibration (copy the mask first), LF line endings for generated files. |
| 2026-12-08 | 4a2428f (#4) | Expanded the Modelica and calibration lessons into standalone engineering tutorials. |
| 2026-12-08 | a99e93d (#5) | CDL heating thermostat, synthetic functional tests and README. |
| 2026-12-08 | 57ed3c8 (#6) | `run_all.py` for each lesson, Windows verification, README polish. |
| 2026-12-09 | 7cd474b (#7) | Deeper engineering derivations and directory checklists. |
| 2026-12-09 | 81db0a0 (#8) | Lesson 00: EnergyPlus box, synthetic bills, Guideline 14 calibration. |
| 2026-12-09 | 5524a13 (#9) | Lesson 01 (OpenStudio SDK); old Lessons 1-3 renumbered to 2-4. |
| 2026-12-09 | 14cc3c4 (#10) | OpenStudio Application screenshot of the house model. |
| 2026-12-09 | 16f9abe (#11) | `labs/house.json` as the single house definition; Lessons 02-04 use the Lesson 01 house; Lesson 04 closed-loop thermostat + house demo; generated `HouseData.mo`/`WeatherData.mo` gitignored. |
| 2026-12-09 | d0ba228 (#12) | Review of engineering explanations: NMBE sign wording, solar gain and separate identifiability of C and UA, ESCO context, scratch-copy advice for isolating features. |
| 2026-12-09 | 7c56992 (#13) | Optional `free_fit.py`: fits tau and C together from three starts (tau 16.66 h, C 3.51 MJ/K, UA 58.5 W/K, held-out RMSE 1.367 C) so the README's free-fit check can be reproduced. |
| 2026-12-10 | 53035bd | Heater sizing wording: the Chicago weather file's cold 0.4th percentile, not a published 99.6% design value; Lesson 04 "design day" renamed to a constant -20 C cold sizing case. `free_fit.py`: capacitance passed as an argument instead of mutating a global, convergence check added, `capacity_profile.png` profile plot added; "identifiable here" changed to optimizer repeatability. Planned PyBog lesson added to the course README. |
| 2026-12-10 | PR #14 | Added this AGENTS.md. Full run of all five lessons and the optional scripts: all exit 0, all checks pass, `git status` clean. |
| 2026-12-10 | PR #14 | Wording sweep (done): Lesson 02 README "design temperature" changed to "weather-file sizing temperature" (directory checklist, file table, exercise); Lesson 04 README exercise "design-day run" changed to "cold sizing case (constant -20.0 C outdoors)"; `capacity_profile.png` added to both Lesson 03 directory checklists. Docs only; no code or numbers changed. |
| 2026-12-10 | PR #15 | Optional Lesson 05 concept lesson: Lesson 01 house exported from IDF and SQL to a Unity 6 URP viewer (zone air and inside surface colouring over 8,760 hours, walk mode), live EnergyPlus Python API stream over UDP with a self-test, OpenStudio SDK C# probe via the NuGet package, README on why OpenStudio stays the middle layer. |
| 2026-12-11 | PR #16 | Lesson 00: SciPy `minimize` (Nelder-Mead, 30 runs) compared with the 6-run grid search; Powell dropped (stalled on the diagonal ACH/lighting valley). Winner picked in code (GL14 monthly pass, then lowest combined CV(RMSE)) and written to `results/best_model.json` with run counts, runtimes and the GL14 monthly (5% / 15%) and hourly (10% / 30%) limits. Lesson 01 `build_model.py` reads it (Lessons 02 and 03 inherit it through `freefloat`). Plots, legends and CSVs show run counts, the winner and the GL14 monthly limits; READMEs add the GL14 monthly vs hourly table and a SciPy solver guide for EnergyPlus.
| 2026-12-12 | b74f88f | Root `run_all.py` runs Lessons 00-05 in order with the current Python and each lesson directory as the working directory. `--skip`, `--only`, `--list`, `--dry-run`, and `--continue-on-error` select lessons and print a pass/skip/fail summary. Lesson 05's CLI runner is included; `free_fit.py`, the Unity/WebGL scripts, and the C# probe are listed and not started. `tests/test_run_all.py` and `.github/workflows/tests.yml` cover parsing, listing, dry-run, and invalid names. Lesson simulations stay on a machine with EnergyPlus, OpenStudio, and OpenModelica. |
| 2026-12-12 | this change | Published comparison figures in `labs/tutorial02/images` and `labs/tutorial03/images` (RMSE matches the lesson tables: Lesson 02 1.470 °C, Lesson 03 week 1 1.470 → 1.437 °C and week 2 2.816 → 2.787 °C). Lesson 04 main path is the CDL thermostat, an FMI 2.0 co-simulation FMU, and EnergyPlus + FMPy on the Lesson 01 house, with optional UDP in the Lesson 05 datagram shape. The 1R1C closed loop is `run_rc_check.py` / `plot_figures.py`. Lesson 05 HUD scales with the window, and the drone has on-screen crash/recover buttons, procedural audio, and K/R (Space still plays the year). |
| 2026-12-12 | 1c194a6 | Lesson 04 `export_fmu.py` calls `getVersion(Buildings)` after `loadModel`, matching Step 1. A clean FMU build no longer exits 1 when omc's log would otherwise omit `"13.0.1"`. `tests/test_tutorial04_cosim.py` requires that call in `mos_script()`. |
| 2026-12-12 | this change | Lesson 04 co-simulation: one `doStep(t_k, dt)` per zone timestep (no 0-to-1200 jump), SQL interval-mean heating reconciled with reported joules, PASS checks for the grid, finite outputs, command mapping, OFF tolerance and an ignored actuator. READMEs teach the zone-air plant before the FMU. Lesson 05 HUD separates saved annual replay from a live CDL co-sim, and delivered watts from the Boolean command. The procedural drone keeps the hum, crash and bonk and gains a fuller quadcopter mesh. `cosim_*.png` stay the previous export until a Windows re-run. |
| 2026-12-13 | this change | Lesson 05 drone audio was silent because `Viewer.unity`'s Main Camera has no AudioListener (the G chase is that same camera). Play mode adds one. Hum, dying crash and bonk use the vibe code app 21 `DroneController` waveforms and pitch rule, with `MachineAudioHub` PlayVol. WebGL uses prefilled `SetData` clips and resumes after the first click or key. Screenshot mute stays on `-epShots` and is restored afterwards. |

## Planned / open items

- **Lesson 05 follow-ups.** Exercise the Unity LiveClient in Play mode (only the Python side is tested); load the OpenStudio C# SDK inside Unity as a plugin and edit the model from the viewer; overlay fault detection results on zones.

- **Planned PyBog lesson.** Export the Lesson 04 thermostat as a CXF JSON-LD graph, generate a Niagara wire sheet with PyBog, replay the nine room-temperature inputs on a test station, and compare the initial heating call, the two exact deadband boundaries and the four transitions with the OpenModelica reference. Record the station scan interval so readers can interpret timing differences.
- **BOPTEST** is planned for a later lesson.
- **Lint notes (not bugs):** `ruff` default rules flag import order, unused `# noqa: E402` comments, an unused `Path` import in `labs/tutorial02/validate_energyplus.py`, `subprocess.run` without an explicit `check` in three places (those inspect the log and fail loudly), and a B023 loop-variable warning in `free_fit.py`, where the lambda is evaluated inside the same iteration.
