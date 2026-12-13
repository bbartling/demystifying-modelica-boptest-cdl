# AGENTS.md

Guide for AI agents and contributors. Read before changing lessons; add an enhancement-log entry when you do.

## Purpose

HVAC controls course: EnergyPlus does all heat balance; CDL (ASHRAE 231P) for control sequences (no heat-balance inputs); CDL→JSON→graph JSONL; deploy to Niagara / Normal Framework; Unity viewer; optional BOPTEST and Alfalfa REST black boxes. One house in [labs/house.json](labs/house.json).

| Folder | Lesson | Runner |
| --- | --- | --- |
| [labs/tutorial00](labs/tutorial00/README.md) | EnergyPlus: G14 ACH/lights, then G36-style setpoint tuning | `run_all.py` |
| [labs/tutorial01](labs/tutorial01/README.md) | OpenStudio house; high-level heat balance | `run_all.py` |
| [labs/tutorial02](labs/tutorial02/README.md) | External CDL heat+cool thermostat; E+ plant via IdealLoads supply-air actuators | `run_all.py` |
| [labs/tutorial03](labs/tutorial03/README.md) | CDL → JSON → graph JSONL (fixture if modelica-json missing) | `run_all.py` |
| [labs/tutorial04](labs/tutorial04/README.md) | Niagara `.bog` + NF hook from graph JSONL | `run_all.py` |
| [labs/tutorial05](labs/tutorial05/README.md) | Unity / WebGL viewer (`UnityViewer/` name kept) | `run_all.py` |
| [labs/tutorial06](labs/tutorial06/README.md) | BOPTEST REST stub (skip without `BOPTEST_URL`) | `run_all.py` |
| [labs/tutorial07](labs/tutorial07/README.md) | Alfalfa REST stub (skip without `ALFALFA_URL`) | `run_all.py` |

## Toolchain (Windows)

Python 3.10+ (`.venv`), EnergyPlus 26.1, OpenStudio 3.11, OpenModelica 1.26.3 + Buildings 13.0.1 (Lesson 2), FMPy, Node.js (Lesson 4), Unity 6 (Lesson 5 optional).

~~~powershell
.\.venv\Scripts\python.exe run_all.py --smoke   # Lessons 0-5
.\.venv\Scripts\python.exe run_all.py --list
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
~~~

## Conventions

- Plain operator language. No Modelica room / tau / ODE lessons.
- CDL: sensor/setpoint in, commands out — never heat-balance inputs.
- Numbers from actual runs. One house file: `labs/house.json`.
- Fail loudly. Generated outputs gitignored. Public repo: no secrets.
- Unity (Lesson 5): do not edit `Viewer.unity` or `Assets/Materials/*.mat` unless required. Folder rename is lesson number only (`tutorial05`); project stays `UnityViewer/`.
- Branches/PRs against `main`; owner merges. Do not merge cloud-agent PRs unless asked.

## Enhancement log

| Date (CT) | Commit | What changed |
| --- | --- | --- |
| 2026-12-08 … 2026-12-12 | (see git) | Earlier course history: EP calibration, OpenStudio, 1R1C/Modelica physics, CDL, Unity viewer. |
| 2026-12-13 | a9ae095 (#25) | Drone audio (now Lesson 5 / `tutorial05`): runtime AudioListener, VCA21 waveforms, WebGL unlock. |
| 2026-12-13 | d2ff52e (#26) | Radical simplify: drop Modelica physics; outline 0 EP+SciPy, 1 OpenStudio, 2 CDL, 3 deploy, 4 viewer, 5 BOPTEST, 6 Alfalfa. |
| 2026-12-13 | this change | Second pass (PR #27): insert Lesson 3 CDL→JSON (graph JSONL); Lesson 4 deploy from that JSONL; renumber viewer/BOPTEST/Alfalfa to 5/6/7; L1 heat-balance blurb; L2 co-sim wording; Alfalfa comparison + digital-twin note; `--smoke` = 0–5. |
| 2026-12-13 | follow-up | Lesson 4: repo-relative paths in `normal_hook.js` / `.bog` (byte-stable); Lesson 0 G36 control step after G14. |
| 2026-12-13 | this change | Lesson 2 external thermostat: CDL heat+cool Booleans drive IdealLoads availability (not DualSetpoint decisions); winter+summer windows; UDP `cdlCooling`; Lesson 0 G36 comfort hard-ish constraint. |
| 2026-12-13 | follow-up | Fix IdealLoads IDF patcher (do not rewrite EquipmentList); E+ Severe/Fatal before FMU close; tests ignore G36 JSON; tracked `normal_hook.js` stays on house.json defaults; require heat/cool actuation; Lesson 3 .mo/fixture check; Lessons 6/7 SKIP-only + heat/cool overrides. |
| 2026-12-13 | follow-up | Lesson 2: CDL stages IdealLoads via supply-air actuators (Air Mass Flow Rate + Air Temperature); DualSetpoint stays valid house setpoints. |
| 2026-12-13 | follow-up | Cosim plots → gitignored `results/` ( `--update-images` for tracked); `run_all` requires `--controller fmu`; honest 20–26 C comfort print; cool supply ~12 C + humidity ratio actuator. |

## Planned

- Flesh out BOPTEST/Alfalfa clients against real local servers on BensDesktop.
- Expand CDL toward fuller Guideline 36 sequences.
- Optional live modelica-json / CXF JSON-LD path when `MODELICA_JSON_CMD` is set.
