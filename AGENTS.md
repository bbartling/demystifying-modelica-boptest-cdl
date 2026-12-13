# AGENTS.md

Guide for AI agents and contributors. Read before changing lessons; add an enhancement-log entry when you do.

## Purpose

HVAC controls course: EnergyPlus does all heat balance; CDL (ASHRAE 231P) for control sequences; deploy to Niagara / Normal Framework; optional BOPTEST and Alfalfa REST black boxes. One house in [labs/house.json](labs/house.json).

| Folder | Lesson | Runner |
| --- | --- | --- |
| [labs/tutorial00](labs/tutorial00/README.md) | EnergyPlus heat balance; grid + SciPy Nelder-Mead on ACH/lights | `run_all.py` |
| [labs/tutorial01](labs/tutorial01/README.md) | OpenStudio house | `run_all.py` |
| [labs/tutorial02](labs/tutorial02/README.md) | CDL heating sequence; JSON/Python export; FMU + EnergyPlus | `run_all.py` |
| [labs/tutorial03](labs/tutorial03/README.md) | Niagara starter `.bog` + Normal Framework JS hook | `run_all.py` |
| [labs/tutorial04](labs/tutorial04/README.md) | Unity / WebGL viewer (drone audio: runtime AudioListener, VCA21 waveforms) | `run_all.py` |
| [labs/tutorial05](labs/tutorial05/README.md) | BOPTEST REST stub (skip without `BOPTEST_URL`) | `run_all.py` |
| [labs/tutorial06](labs/tutorial06/README.md) | Alfalfa REST stub (skip without `ALFALFA_URL`) | `run_all.py` |

## Toolchain (Windows)

Python 3.10+ (`.venv`), EnergyPlus 26.1, OpenStudio 3.11, OpenModelica 1.26.3 + Buildings 13.0.1 (Lesson 2), FMPy, Node.js (Lesson 3), Unity 6 (Lesson 4 optional).

~~~powershell
.\.venv\Scripts\python.exe run_all.py --smoke   # Lessons 0-3
.\.venv\Scripts\python.exe run_all.py --list
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
~~~

## Conventions

- Plain operator language. No Modelica room / tau / ODE lessons.
- Numbers from actual runs. One house file: `labs/house.json`.
- Fail loudly. Generated outputs gitignored. Public repo: no secrets.
- Unity (Lesson 4): do not edit `Viewer.unity` or `Assets/Materials/*.mat` unless required. Drone audio uses a runtime AudioListener; do not bake one into the scene.
- Branches/PRs against `main`; owner merges.

## Enhancement log

| Date (CT) | Commit | What changed |
| --- | --- | --- |
| 2026-12-08 … 2026-12-12 | (see git) | Earlier course history: EP calibration, OpenStudio, 1R1C/Modelica physics, CDL, Unity viewer. |
| 2026-12-13 | a9ae095 (#25) | Lesson 05 (now Lesson 4 / `tutorial04`) drone audio: runtime AudioListener, VCA21 DroneHumLoud/Bonk/CrashSilly, WebGL unlock, `tests/test_tutorial04_drone_audio.py`. |
| 2026-12-13 | this change | Radical simplify: remove Modelica heat-balance lessons. Outline 0 EP+SciPy, 1 OpenStudio, 2 CDL+G36-style+JSON/Python, 3 Niagara/NF deploy, 4 viewer, 5 BOPTEST stub, 6 Alfalfa stub. `run_all.py --smoke` for 0–3. |

## Planned

- Flesh out BOPTEST/Alfalfa clients against real local servers on BensDesktop.
- Expand CDL toward fuller Guideline 36 sequences.
- PyBog / richer Niagara export beyond the starter `.bog`.
