# Large buildings through the service

Measured with an earlier version. The routes for equipment, events and diagnosis in the tables were removed on 2027-01-01.

Written by `large_models.py`. **The recordings are synthetic**: each is one day of the model itself with small noise, so the forecast errors are not shown here and would say nothing.

Machine: Windows 11, 8 logical processors, Python 3.14.11. Other work ran on it; the CPU share of the whole computer during each building is given.

## What stands out

| Subject | What was measured |
| --- | --- |
| A minute's work | One replay step took at most 48 ms (office) and 32 ms (hospital). A step of a live run, from the request to the stored result, took at most 44 ms. The step fits in a minute with a wide margin |
| Engine start | A live run was ready after 28 s (office) and 54 s (hospital); the check of the hospital took up to 96 s, and making the recording began with 91 s of engine start. The adapter gives up at 120 s. A hospital engine that has to start again can take longer than one minute |
| Slowest route | `GET /api/model/physics`: p50 6.6 s and largest 10.7 s (office), 9.7 s and 15.1 s (hospital), also when asked again: it is not kept |
| First read after a restart | Series and equipment of a forecast 1.0 to 2.3 s, afterwards 0.01 to 0.3 s |
| Recording size | One day of the hospital at one minute is 11.4 MB. Two days are over the 16 MB body limit (`TWIN_MAX_BODY_MB`) |
| Refusal that a client does not see | The server answers 413 from the headers, but a client that is still sending (Python urllib on Windows) gets `WinError 10053`, not the message |
| Cancel during engine start | After 30 forecasts that were started and cancelled at once, an engine process was still there and the tree used 596 MB (office) and 990 MB (hospital). `Forecaster.run` looks at the stop signal only between steps, so this is read as an engine still starting. Changed since: a cancel now ends an engine that is still starting. This row was not measured again |
| Schematic | There is no schematic route for a model. `GET /api/model/identity` says no drawing fits these buildings; the graph is what exists |
| Forecast errors, events | Not judged: the recording is the model itself. The two made reference periods gave no event |

Routes of the live run (`/api/runs...`) were measured in a second pass, on a server started for it, after the tool had been corrected.
The branch took a merge at 16:48 local time, while the hospital was being measured: its cold reads after restarts and both live runs
ran on the merged code, everything else on the code before it. Routes that write once (publish, the first import) have few samples;
simulated checks have 3 because each takes 30 to 100 s. With 30 samples p99 is the largest.

## Looks 4 hours ahead for the hospital

`hospital_ahead.py`, six looks from one made day in July, three at a time while a soak ran beside them. The measured building is the same hospital whose rooms hold 4 times the heat, with noise on 55 zone sensors. It is one made building in one season, so this shows that it works at this size and is no evidence of accuracy.

| Quantity | Result |
| --- | --- |
| One look, from the request to the answer | 63 to 74 s |
| of it start of the engine | 51 to 60 s |
| One simulated minute with the correction of 55 sensors | p50 9 ms, p95 11 ms, largest 317 ms |
| The correction alone, 100 sensors | 3 ms a minute, largest 11 ms |

| rmse, K | 1 min | 5 min | 15 min | 30 min | 1 h | 2 h | 4 h |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| twin | 0.07 | 0.10 | 0.08 | 0.07 | 0.15 | 0.21 | 0.48 |
| EnergyPlus alone | 0.15 | 0.11 | 0.11 | 0.11 | 0.16 | 0.18 | 0.44 |
| last reading | 0.09 | 0.17 | 0.18 | 0.20 | 0.28 | 0.40 | 0.60 |

At 2 and 4 hours EnergyPlus alone was a little better than the corrected value. A longer lead-in than the 12 hours used here adds about 0.6 s an hour. To make looks faster, start the engine faster: the steps are already a small part.

## Soak of the live loop

Made two-zone building, 24 points a minute, `soak.py`. Both ran on the computer above while other work ran on it (CPU of the whole
computer 73 % and 65 %). The paced run was made before the merge.

| | Paced | Accelerated |
| --- | --- | --- |
| Elapsed time of the computer | 576 s | 110 s |
| Simulated building time | 600 s (10 decisions) | 259 200 s (3 days, 4320 decisions) |
| Missed minutes | 1, after the restart | 1, after the simulated restart |
| Minutes never stored | 0 | 0 |
| Decision made after its minute | p50 2.0 s, p95 34.6 s, largest 94.6 s (the missed one) | not measurable with an injected clock |
| While the source was down | decisions about 2 s late: each refused connection takes that long on Windows | reported as a problem, decisions made |
| Inbox and forecast hash chains | verify | verify |
| Memory | 285 MB, 3 processes; 9 minutes are too short for a slope | 351 to 423 MB in one process, 1.2 MB per simulated hour |
| Files at the end | inbox 7.3 MB, runs 1.4 MB | inbox 50.8 MB, runs 9.6 MB |

**Limits of a long live run, from the code and these sizes.**

- A forecast has at most 2880 predicted minutes. A live loop has to start a new one at least every two days, each with a lead-in.
- An inbox takes 500 000 readings and 500 MB. At 24 points a minute that is about 14 days; at the 29 points of the office recording
  about 12, at the 61 of the hospital about 6 (computed, not run). Then a new inbox is needed.
- The inbox grew about 17 MB a simulated day with the two-zone building.
- The accelerated days took 29, 36 and 38 s: each new forecast reads the whole inbox again.

### Two hours at real speed

A later paced run with the merged code (revision 919d224) and the same source: 120 minutes of building time in 7,140 s of the clock, CPU of the whole computer 18 % on average. The source refused connections for 5 minutes, the deciding process was killed and started again 150 s later, and for 2 minutes the clock of the source was 90 s ahead.

| Quantity | Result |
| --- | --- |
| Minutes stored | 120 of 120 |
| Minutes decided too late, marked as missed | 1, after the restart |
| Forecasts withheld | 1 |
| Delay of a decision: median, 95 %, longest | 0.02 s, 0.56 s, 94 s (the missed one) |
| Memory of the deciding process | 287 to 289 MB in the first 68 minutes, 303 MB flat in the 50 after the restart |
| Open handles | 384 at the start and 382 at the end, in both lives |
| Hash chains of readings and forecast | complete, 14,330 readings |

Two hours can not show a leak that takes days.

## office: ASHRAE901_OfficeLarge_STD2019_Denver.idf

- idf_bytes: 892792
- weather: "USA_CO_Golden-NREL.724666_TMY3.epw"
- import: {"readiness": "static_ok", "errors": 0, "warnings": 4, "format": "IDF", "changes": ["line ends changed to \\n"], "findings": ["warning: 'Core_top_ZN_5_Wall_South' faces 'Core_bot_ZN_5_Wall_South-PPAutoCreateOther', which does not face it back", "warning: 'Core_top_ZN_5_Wall_West' faces 'DataCenter_top_ZN_6_Wall_West-PPAutoCreateOther', which does not face it back", "warning: 'Core_top_ZN_5_Wall_South-PPAutoCreateOther' faces 'Core_top_ZN_5_Wall_South', which does not face it back", "warning: 'DataCenter_top_ZN_6_Wall_East' faces 'Core_top_ZN_5_Wall_West', which does not face it back", "info: the model uses 4 timesteps per hour and live runs use 60", "info: 3 RunPeriod objects; a run uses one period of its own"]}
- check: {"readiness": "simulated", "errors": 0, "warnings": 5, "first_errors": [], "cases": [{"name": "winter", "ok": true, "minutes": 60, "error": null, "missing_points": 4}, {"name": "summer", "ok": true, "minutes": 60, "error": null, "missing_points": 4}]}
- published: true
- building: {"zones": 23, "equipment": 143, "points": 454, "connections": 96, "geometry_keys": {"other_weather": 0, "zones": 23, "surfaces": 151, "fenestration": 36, "shading": 0, "unsupported": 16, "notes": 0}, "drawing": {"kind": null, "zones": ["Basement", "Core_bottom", "Core_mid", "Core_top", "Perimeter_bot_ZN_3", "Perimeter_bot_ZN_2", "Perimeter_bot_ZN_1", "Perimeter_bot_ZN_4", "Perimeter_mid_ZN_3", "Perimeter_mid_ZN_2", "Perimeter_mid_ZN_1", "Perimeter_mid_ZN_4", "Perimeter_top_ZN_3", "Perimeter_top_ZN_2", "Perimeter_top_ZN_1", "Perimeter_top_ZN_4", "GroundFloor_Plenum", "MidFloor_Plenum", "TopFloor_Plenum", "DataCenter_bot_ZN_6", "DataCenter_mid_ZN_6", "DataCenter_top_ZN_6", "DataCenter_basement_ZN_6"], "reason": "zones or surfaces differ from the bundled house, and this server makes no drawing of another building"}}
- recording: {"engine_start_s": 20.9, "made_s": 25.2, "engine_missing": ["cav_bas_coolc.latent_cooling_w", "vav_bot_with_reheat_coolc.latent_cooling_w", "vav_mid_with_reheat_coolc.latent_cooling_w", "vav_top_with_reheat_coolc.latent_cooling_w"], "zones_recorded": 23, "readings": 41791, "bytes": 5386484, "bound": {"ok": 29}}
- two_day_trace: {"status": 201, "answer": "{\"trace_id\": \"6e41732a-73ac-4ca2-838d-33727b5c5f4d\", \"created_at\": \"2026-12-28T22:25:09.023187+00:00\", \"file_sha256\": \"1a288cd46c1fdecf9c3ba136074e9d3cc7091cc3037cebb4f04fe7006b61ce68\", \"name\": \"two days\", \"origin\": \"synthetic\", \"tz\": \"America/Denver\", \"readings\": 83582, \"refused\": 0, \"refused_first"}
- forecast: {"state": "done", "error": null, "end_to_end_s": [27.8, 30.4, 26.5], "targets": 23, "intervals": 120, "lead_in": 720, "steps": 839, "issued": 120, "withheld": 0, "wall_s": 4.02, "step_ms": {"p50": 3.1, "p95": 5.18, "p99": 14.58, "max": 48.48}, "engine_missing": 4}
- events: {"count": 0, "more": false}
- run: {"status": "ready", "error": null, "start_s": 27.7}
- storage: {"steps": 839, "bytes_per_step": 953, "stored_trace_bytes": 336304}
- forecast_doc_bytes: 271857
- server_start_s: 2.8
- restart_s: [2.1, 2.1, 2.2, 2.7, 2.1]
- cpu_percent_whole_computer: 77.9
- notes: []

Times in ms. Cold is the first request after a server start (or the very first write); warm is every later one.

| Route | warm n | p50 | p95 | p99 | largest | cold n | cold p50 | cold largest | answer bytes | status |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| POST /api/model/imports | 29 | 534.0 | 632.6 | 693.5 | 693.5 | 1 | 720.7 | 720.7 | 3216 | 201 x30 |
| GET /api/model/imports | 30 | 29.3 | 30.8 | 32.3 | 32.3 | 0 | - | - | 44793 | 200 x30 |
| GET /api/model/imports/{id} | 30 | 14.9 | 27.6 | 28.3 | 28.3 | 0 | - | - | 3215 | 200 x30 |
| GET /api/model/imports/{id}/files/{name} | 30 | 24.0 | 31.3 | 31.4 | 31.4 | 0 | - | - | 892792 | 200 x30 |
| POST /api/model/imports/{id}/candidate | 29 | 128.6 | 145.7 | 166.6 | 166.6 | 1 | 113.4 | 113.4 | 339 | 201 x30 |
| GET /api/model/candidates | 30 | 5.2 | 23.4 | 26.0 | 26.0 | 0 | - | - | 10216 | 200 x30 |
| GET /api/model/candidates/{id}/idf | 30 | 8.3 | 31.9 | 32.2 | 32.2 | 0 | - | - | 875523 | 200 x30 |
| DELETE /api/model/candidates/{id} | 29 | 12.5 | 31.5 | 31.9 | 31.9 | 0 | - | - | 52 | 200 x29 |
| DELETE /api/model/imports/{id} | 29 | 13.1 | 33.5 | 34.7 | 34.7 | 0 | - | - | 50 | 200 x29 |
| POST /api/model/check (simulate false) | 30 | 388.4 | 539.3 | 553.1 | 553.1 | 0 | - | - | 3107 | 200 x30 |
| POST /api/model/candidates/{id}/check | 2 | 40682.1 | 46310.1 | 46310.1 | 46310.1 | 1 | 32165.1 | 32165.1 | 120968 | 200 x3 |
| POST /api/model/candidates/{id}/publish | 0 | - | - | - | - | 1 | 226.3 | 226.3 | 453 | 200 x1 |
| GET /api/model/history | 31 | 15.3 | 29.5 | 30.5 | 30.5 | 5 | 5.3 | 27.9 | 13706 | 200 x36 |
| POST /api/model/revert (to the house) | 30 | 38.4 | 74.2 | 84.0 | 84.0 | 0 | - | - | 365 | 200 x30 |
| POST /api/model/revert (to this building, stored check) | 30 | 227.6 | 315.1 | 344.6 | 344.6 | 0 | - | - | 432 | 200 x30 |
| GET /api/model/geometry | 30 | 16.4 | 38.8 | 149.1 | 149.1 | 5 | 215.8 | 240.0 | 78648 | 200 x35 |
| GET /api/model/graph | 30 | 134.8 | 230.5 | 230.8 | 230.8 | 5 | 214.2 | 314.4 | 235139 | 200 x35 |
| GET /api/model/identity | 30 | 35.1 | 54.4 | 58.4 | 58.4 | 5 | 146.6 | 318.0 | 1613 | 200 x35 |
| GET /api/model/score | 30 | 23.7 | 51.5 | 56.9 | 56.9 | 5 | 33.0 | 48.4 | 991 | 200 x35 |
| GET /api/model/report | 30 | 33.2 | 46.1 | 46.4 | 46.4 | 5 | 22.1 | 52.8 | 120968 | 200 x35 |
| GET /api/model/export | 30 | 56.6 | 78.0 | 78.1 | 78.1 | 5 | 71.7 | 145.3 | 3179778 | 200 x35 |
| GET /api/model/idf | 30 | 29.2 | 32.5 | 32.7 | 32.7 | 5 | 13.4 | 31.8 | 875523 | 200 x35 |
| GET /api/model/compare | 30 | 279.1 | 338.1 | 341.6 | 341.6 | 5 | 248.9 | 515.5 | 85671 | 200 x35 |
| GET /api/model/physics | 30 | 6580.0 | 9534.4 | 10674.3 | 10674.3 | 5 | 5310.1 | 7894.3 | 107585 | 200 x35 |
| POST /api/traces | 29 | 802.7 | 1083.8 | 1149.2 | 1149.2 | 1 | 839.6 | 839.6 | 4284 | 201 x30 |
| POST /api/traces (two days in one recording) | 0 | - | - | - | - | 1 | 1632.8 | 1632.8 | 4272 | 201 x1 |
| GET /api/traces | 30 | 5.4 | 14.4 | 28.4 | 28.4 | 0 | - | - | 14633 | 200 x30 |
| GET /api/traces/{id} | 30 | 124.3 | 171.3 | 173.2 | 173.2 | 5 | 141.1 | 382.3 | 19036 | 200 x35 |
| POST /api/forecasts | 2 | 883.9 | 1124.7 | 1124.7 | 1124.7 | 1 | 911.6 | 911.6 | 17681 | 202 x3 |
| GET /api/forecasts/{id} (while it runs) | 80 | 6.8 | 74.3 | 466.7 | 466.7 | 0 | - | - | 70014 | 200 x80 |
| GET /api/forecasts | 30 | 14.8 | 34.6 | 78.9 | 78.9 | 5 | 132.0 | 301.3 | 68349 | 200 x35 |
| GET /api/forecasts/{id} | 30 | 12.9 | 33.0 | 35.3 | 35.3 | 5 | 12.2 | 27.8 | 70014 | 200 x35 |
| GET /api/forecasts/{id}/graph | 30 | 22.5 | 44.4 | 47.0 | 47.0 | 5 | 31.3 | 37.2 | 249780 | 200 x35 |
| GET /api/forecasts/{id}/commands | 30 | 101.3 | 174.3 | 204.9 | 204.9 | 5 | 84.9 | 98.4 | 90 | 200 x35 |
| GET /api/forecasts/{id}/series | 30 | 197.9 | 258.7 | 296.7 | 296.7 | 5 | 1018.5 | 1264.9 | 22996 | 200 x35 |
| GET /api/forecasts/{id}/steps/{k} | 30 | 8.8 | 29.3 | 29.3 | 29.3 | 0 | - | - | 5282 | 200 x30 |
| GET /api/forecasts/{id}/equipment/{equipment_id} | 30 | 11.3 | 32.8 | 1074.8 | 1074.8 | 5 | 1014.2 | 1391.9 | 21431 | 200 x35 |
| POST /api/diagnosis/references | 29 | 383.7 | 520.8 | 545.7 | 545.7 | 1 | 352.1 | 352.1 | 2864 | 201 x30 |
| GET /api/diagnosis/references | 30 | 2.5 | 22.7 | 22.9 | 22.9 | 0 | - | - | 2881 | 200 x30 |
| GET /api/diagnosis/references/{id} | 30 | 3.4 | 24.6 | 27.7 | 27.7 | 0 | - | - | 6466 | 200 x30 |
| GET /api/forecasts/{id}/events | 30 | 6.3 | 29.6 | 31.4 | 31.4 | 6 | 265.0 | 523.8 | 1184 | 200 x36 |
| GET /api/forecasts/{id}/diagnosis | 30 | 6.7 | 25.5 | 31.1 | 31.1 | 6 | 15.0 | 29.8 | 1236 | 200 x36 |
| POST /api/forecasts (then cancelled) | 30 | 1051.4 | 2141.3 | 2620.5 | 2620.5 | 0 | - | - | 17681 | 202 x30 |
| DELETE /api/forecasts/{id} | 30 | 24.0 | 46.9 | 52.3 | 52.3 | 0 | - | - | 17684 | 200 x30 |
| POST /api/runs | 0 | - | - | - | - | 1 | 507.4 | 507.4 | 1163 | 202 x1 |
| POST /api/runs/{id}/advance | 30 | 2.8 | 26.3 | 27.7 | 27.7 | 0 | - | - | 95 | 202 x30 |
| one run step, request to stored | 30 | 18.5 | 41.9 | 42.9 | 42.9 | 0 | - | - | 0 |  |
| GET /api/runs/{id} | 30 | 2.3 | 14.6 | 24.9 | 24.9 | 0 | - | - | 1235 | 200 x30 |
| GET /api/runs/{id}/points | 30 | 10.1 | 11.3 | 25.7 | 25.7 | 0 | - | - | 107281 | 200 x30 |
| GET /api/runs/{id}/values | 30 | 17.7 | 36.1 | 36.8 | 36.8 | 0 | - | - | 76575 | 200 x30 |
| GET /api/runs/{id}/airside | 30 | 126.9 | 161.2 | 163.2 | 163.2 | 0 | - | - | 21363 | 200 x30 |
| GET /api/runs/{id}/control | 30 | 12.2 | 12.7 | 12.8 | 12.8 | 0 | - | - | 9845 | 200 x30 |
| GET /api/runs/{id}/equipment/{equipment_id} | 30 | 14.9 | 29.2 | 163.6 | 163.6 | 0 | - | - | 16762 | 200 x30 |
| POST /api/runs/{id}/stop | 1 | 129.2 | 129.2 | 129.2 | 129.2 | 0 | - | - | 90 | 202 x1 |

| After | Server and engines, MB | Peak MB in that part | Processes | Handles | Stores on disk, MB |
| --- | ---: | ---: | ---: | ---: | ---: |
| empty server | 56.3 | 56.3 | 2 | 221 | 0.4 |
| import and candidate | 86.3 | 102.7 | 2 | 224 | 3.9 |
| static check | 90.1 | 100.7 | 2 | 225 | 3.9 |
| simulated check | 90.9 | 973.2 | 2 | 226 | 3.9 |
| publish and revert | 90.9 | 973.2 | 2 | 226 | 3.9 |
| geometry and graph | 94.2 | 101.3 | 2 | 225 | 3.9 |
| traces | 135.5 | 211.7 | 2 | 225 | 16.4 |
| forecasts | 172.5 | 655.7 | 2 | 227 | 23.4 |
| series and drill-down | 176.4 | 179.8 | 2 | 227 | 23.4 |
| events and diagnosis | 176.4 | 177.3 | 2 | 227 | 23.4 |
| start and cancel | 596.4 | 677.1 | 3 | 369 | 30.6 |
| cold reads after restarts | 169.8 | 169.8 | 2 | 221 | 31.7 |
| live run (server started for it) | 89.0 | 532.6 | 2 | 228 | 6.3 |

Disk per import 118237 bytes, a forecast takes 271857 bytes besides its minutes.

**Time per predicted minute.** 4.02 s for 839 simulated minutes (720 lead-in, 120 predicted), engine start included: 4.8 ms a minute. One step alone: p50 3.1, p99 14.58, largest 48.48 ms. A minute's work fits in a minute 1238 times over at the largest step. From the request to the finished forecast: 27.8 s.

**Disk per day, extrapolated.** Basis: one forecast that runs all day, 953 compressed bytes a minute (measured over 839 stored minutes) times 1440, plus one stored day of recording (336304 bytes): 1.7 MB a day before database overhead. The limit of 2000 MB for traces and forecasts is then reached after about 1171 days.

## hospital: ASHRAE901_Hospital_STD2019_Denver.idf

- idf_bytes: 1625928
- weather: "USA_CO_Golden-NREL.724666_TMY3.epw"
- import: {"readiness": "static_ok", "errors": 0, "warnings": 0, "format": "IDF", "changes": ["line ends changed to \\n"], "findings": ["info: the model uses 4 timesteps per hour and live runs use 60", "info: 3 RunPeriod objects; a run uses one period of its own"]}
- check: {"readiness": "simulated", "errors": 0, "warnings": 1, "first_errors": [], "cases": [{"name": "winter", "ok": true, "minutes": 60, "error": null, "missing_points": 8}, {"name": "summer", "ok": true, "minutes": 60, "error": null, "missing_points": 8}]}
- published: true
- building: {"zones": 55, "equipment": 265, "points": 1017, "connections": 212, "geometry_keys": {"other_weather": 0, "zones": 55, "surfaces": 402, "fenestration": 57, "shading": 0, "unsupported": 55, "notes": 0}, "drawing": {"kind": null, "zones": ["Basement", "ER_Exam1_Mult4_Flr_1", "ER_Trauma1_Flr_1", "ER_Exam3_Mult4_Flr_1", "ER_Trauma2_Flr_1", "ER_Triage_Mult4_Flr_1", "Office1_Mult4_Flr_1", "Lobby_Records_Flr_1", "Corridor_Flr_1", "ER_NurseStn_Lobby_Flr_1", "OR1_Flr_2", "OR2_Mult5_Flr_2", "OR3_Flr_2", "OR4_Flr_2", "IC_PatRoom1_Mult5_Flr_2", "IC_PatRoom2_Flr_2", "IC_PatRoom3_Mult6_Flr_2", "ICU_Flr_2", "ICU_NurseStn_Lobby_Flr_2", "Corridor_Flr_2", "OR_NurseStn_Lobby_Flr_2", "PatRoom1_Mult10_Flr_3", "PatRoom2_Flr_3", "PatRoom3_Mult10_Flr_3", "PatRoom4_Flr_3", "PatRoom5_Mult10_Flr_3", "PhysTherapy_Flr_3", "PatRoom6_Flr_3", "PatRoom7_Mult10_Flr_3", "PatRoom8_Flr_3", "NurseStn_Lobby_Flr_3", "Lab_Flr_3", "Corridor_SE_Flr_3", "Corridor_NW_Flr_3", "PatRoom1_Mult10_Flr_4", "PatRoom2_Flr_4", "PatRoom3_Mult10_Flr_4", "PatRoom4_Flr_4", "PatRoom5_Mult10_Flr_4", "Radiology_Flr_4", "PatRoom6_Flr_4", "PatRoom7_Mult10_Flr_4", "PatRoom8_Flr_4", "NurseStn_Lobby_Flr_4", "Lab_Flr_4", "Corridor_SE_Flr_4", "Corridor_NW_Flr_4", "Dining_Flr_5", "NurseStn_Lobby_Flr_5", "Kitchen_Flr_5", "Office1_Flr_5", "Office2_Mult5_Flr_5", "Office3_Flr_5", "Office4_Mult6_Flr_5", "Corridor_Flr_5"], "reason": "zones or surfaces differ from the bundled house, and this server makes no drawing of another building"}}
- recording: {"engine_start_s": 90.9, "made_s": 106.8, "engine_missing": ["cav_kitchen_coolc.latent_cooling_w", "vav_1_coolc.latent_cooling_w", "vav_2_coolc.latent_cooling_w", "vav_er_coolc.latent_cooling_w", "vav_icu_coolc.latent_cooling_w", "vav_labs_coolc.latent_cooling_w", "vav_or_coolc.latent_cooling_w", "vav_patrms_coolc.latent_cooling_w"], "zones_recorded": 55, "readings": 87839, "bytes": 11414570, "bound": {"ok": 61}}
- two_day_trace: {"status": 0, "answer": "\"[WinError 10053] An established connection was aborted by the software in your host machine\""}
- forecast: {"state": "done", "error": null, "end_to_end_s": [63.2, 51.4, 55.3], "targets": 55, "intervals": 120, "lead_in": 720, "steps": 839, "issued": 120, "withheld": 0, "wall_s": 6.52, "step_ms": {"p50": 5.38, "p95": 7.02, "p99": 7.91, "max": 32.18}, "engine_missing": 8}
- events: {"count": 0, "more": false}
- run: {"status": "ready", "error": null, "start_s": 54.0}
- storage: {"steps": 839, "bytes_per_step": 1547, "stored_trace_bytes": 682580}
- forecast_doc_bytes: 581155
- server_start_s: 2.9
- restart_s: [2.7, 2.2, 2.2, 2.2, 2.2]
- cpu_percent_whole_computer: 68.5
- notes: []

Times in ms. Cold is the first request after a server start (or the very first write); warm is every later one.

| Route | warm n | p50 | p95 | p99 | largest | cold n | cold p50 | cold largest | answer bytes | status |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| POST /api/model/imports | 29 | 688.5 | 878.7 | 959.9 | 959.9 | 1 | 1100.3 | 1100.3 | 1966 | 201 x30 |
| GET /api/model/imports | 30 | 8.7 | 30.7 | 31.3 | 31.3 | 0 | - | - | 44733 | 200 x30 |
| GET /api/model/imports/{id} | 30 | 5.3 | 25.2 | 26.9 | 26.9 | 0 | - | - | 1965 | 200 x30 |
| GET /api/model/imports/{id}/files/{name} | 30 | 23.3 | 39.6 | 44.8 | 44.8 | 0 | - | - | 1625928 | 200 x30 |
| POST /api/model/imports/{id}/candidate | 29 | 200.1 | 228.2 | 233.4 | 233.4 | 1 | 186.9 | 186.9 | 341 | 201 x30 |
| GET /api/model/candidates | 30 | 6.0 | 29.4 | 29.4 | 29.4 | 0 | - | - | 10276 | 200 x30 |
| GET /api/model/candidates/{id}/idf | 30 | 23.8 | 53.9 | 54.5 | 54.5 | 0 | - | - | 1594777 | 200 x30 |
| DELETE /api/model/candidates/{id} | 29 | 10.8 | 31.7 | 32.2 | 32.2 | 0 | - | - | 52 | 200 x29 |
| DELETE /api/model/imports/{id} | 29 | 30.4 | 33.7 | 34.6 | 34.6 | 0 | - | - | 50 | 200 x29 |
| POST /api/model/check (simulate false) | 30 | 603.3 | 932.8 | 944.4 | 944.4 | 0 | - | - | 1859 | 200 x30 |
| POST /api/model/candidates/{id}/check | 2 | 67888.8 | 80291.8 | 80291.8 | 80291.8 | 1 | 96376.3 | 96376.3 | 204734 | 200 x3 |
| POST /api/model/candidates/{id}/publish | 0 | - | - | - | - | 1 | 351.9 | 351.9 | 453 | 200 x1 |
| GET /api/model/history | 31 | 15.3 | 25.5 | 28.0 | 28.0 | 5 | 5.7 | 6.0 | 13710 | 200 x36 |
| POST /api/model/revert (to the house) | 30 | 55.6 | 64.0 | 64.3 | 64.3 | 0 | - | - | 365 | 200 x30 |
| POST /api/model/revert (to this building, stored check) | 30 | 357.2 | 395.9 | 444.9 | 444.9 | 0 | - | - | 432 | 200 x30 |
| GET /api/model/geometry | 30 | 43.8 | 47.3 | 311.0 | 311.0 | 5 | 377.2 | 383.2 | 187329 | 200 x35 |
| GET /api/model/graph | 30 | 245.3 | 279.5 | 289.3 | 289.3 | 5 | 528.5 | 555.8 | 505376 | 200 x35 |
| GET /api/model/identity | 30 | 46.2 | 47.8 | 49.2 | 49.2 | 5 | 290.2 | 295.6 | 2241 | 200 x35 |
| GET /api/model/score | 30 | 46.0 | 47.8 | 48.1 | 48.1 | 5 | 29.5 | 43.1 | 991 | 200 x35 |
| GET /api/model/report | 30 | 44.9 | 50.5 | 56.8 | 56.8 | 5 | 34.4 | 48.5 | 204734 | 200 x35 |
| GET /api/model/export | 30 | 81.6 | 95.0 | 104.2 | 104.2 | 5 | 78.4 | 92.5 | 3996680 | 200 x35 |
| GET /api/model/idf | 30 | 30.1 | 35.9 | 36.4 | 36.4 | 5 | 12.7 | 13.5 | 1594777 | 200 x35 |
| GET /api/model/compare | 30 | 376.3 | 400.9 | 423.2 | 423.2 | 5 | 413.8 | 427.0 | 83871 | 200 x35 |
| GET /api/model/physics | 30 | 9698.1 | 14010.6 | 15110.7 | 15110.7 | 5 | 11363.2 | 11661.0 | 159302 | 200 x35 |
| POST /api/traces | 29 | 2588.2 | 4496.9 | 4804.4 | 4804.4 | 1 | 4773.4 | 4773.4 | 8328 | 201 x30 |
| POST /api/traces (two days in one recording) | 0 | - | - | - | - | 1 | 15.7 | 15.7 | 91 | 0 x1 |
| GET /api/traces | 30 | 10.6 | 33.1 | 185.1 | 185.1 | 0 | - | - | 14222 | 200 x30 |
| GET /api/traces/{id} | 30 | 444.9 | 708.7 | 853.8 | 853.8 | 5 | 307.7 | 317.1 | 37296 | 200 x35 |
| POST /api/forecasts | 2 | 1694.1 | 1784.4 | 1784.4 | 1784.4 | 1 | 3461.1 | 3461.1 | 32751 | 202 x3 |
| GET /api/forecasts/{id} (while it runs) | 157 | 19.6 | 163.1 | 406.8 | 521.6 | 0 | - | - | 157024 | 200 x157 |
| GET /api/forecasts | 30 | 38.6 | 69.6 | 124.1 | 124.1 | 5 | 259.3 | 272.8 | 96531 | 200 x35 |
| GET /api/forecasts/{id} | 30 | 32.2 | 47.8 | 48.0 | 48.0 | 5 | 29.2 | 36.4 | 156945 | 200 x35 |
| GET /api/forecasts/{id}/graph | 30 | 50.6 | 84.6 | 103.2 | 103.2 | 5 | 47.6 | 59.2 | 534233 | 200 x35 |
| GET /api/forecasts/{id}/commands | 30 | 177.7 | 269.7 | 310.2 | 310.2 | 5 | 161.3 | 192.8 | 90 | 200 x35 |
| GET /api/forecasts/{id}/series | 30 | 288.1 | 409.4 | 435.1 | 435.1 | 5 | 2323.8 | 2413.4 | 22385 | 200 x35 |
| GET /api/forecasts/{id}/steps/{k} | 30 | 21.1 | 33.5 | 111.0 | 111.0 | 0 | - | - | 10277 | 200 x30 |
| GET /api/forecasts/{id}/equipment/{equipment_id} | 30 | 22.3 | 65.5 | 2223.2 | 2223.2 | 5 | 2109.1 | 2275.6 | 13193 | 200 x35 |
| POST /api/diagnosis/references | 29 | 770.5 | 975.2 | 981.6 | 981.6 | 1 | 860.2 | 860.2 | 4568 | 201 x30 |
| GET /api/diagnosis/references | 30 | 15.5 | 26.4 | 30.3 | 30.3 | 0 | - | - | 4585 | 200 x30 |
| GET /api/diagnosis/references/{id} | 30 | 15.3 | 29.9 | 35.3 | 35.3 | 0 | - | - | 13133 | 200 x30 |
| GET /api/forecasts/{id}/events | 30 | 21.6 | 36.1 | 45.7 | 45.7 | 6 | 461.9 | 516.3 | 2228 | 200 x36 |
| GET /api/forecasts/{id}/diagnosis | 30 | 30.7 | 37.5 | 119.9 | 119.9 | 6 | 13.2 | 33.0 | 2275 | 200 x36 |
| POST /api/forecasts (then cancelled) | 30 | 2072.1 | 3964.1 | 4782.5 | 4782.5 | 0 | - | - | 32751 | 202 x30 |
| DELETE /api/forecasts/{id} | 30 | 50.5 | 196.9 | 239.1 | 239.1 | 0 | - | - | 32754 | 200 x30 |
| POST /api/runs | 0 | - | - | - | - | 1 | 774.8 | 774.8 | 1163 | 202 x1 |
| POST /api/runs/{id}/advance | 30 | 2.7 | 26.9 | 27.5 | 27.5 | 0 | - | - | 95 | 202 x30 |
| one run step, request to stored | 30 | 18.1 | 42.8 | 44.0 | 44.0 | 0 | - | - | 0 |  |
| GET /api/runs/{id} | 30 | 2.2 | 23.1 | 27.3 | 27.3 | 0 | - | - | 1235 | 200 x30 |
| GET /api/runs/{id}/points | 30 | 18.8 | 35.0 | 41.4 | 41.4 | 0 | - | - | 234298 | 200 x30 |
| GET /api/runs/{id}/values | 30 | 17.7 | 39.1 | 40.4 | 40.4 | 0 | - | - | 153922 | 200 x30 |
| GET /api/runs/{id}/airside | 30 | 252.4 | 294.3 | 296.2 | 296.2 | 0 | - | - | 52817 | 200 x30 |
| GET /api/runs/{id}/control | 30 | 24.3 | 46.2 | 46.8 | 46.8 | 0 | - | - | 27278 | 200 x30 |
| GET /api/runs/{id}/equipment/{equipment_id} | 30 | 29.4 | 48.8 | 286.1 | 286.1 | 0 | - | - | 11365 | 200 x30 |
| POST /api/runs/{id}/stop | 1 | 165.8 | 165.8 | 165.8 | 165.8 | 0 | - | - | 90 | 202 x1 |

Refused or failed, first message of each:

- `POST /api/traces (two days in one recording)`: 0: [WinError 10053] An established connection was aborted by the software in your host machine

| After | Server and engines, MB | Peak MB in that part | Processes | Handles | Stores on disk, MB |
| --- | ---: | ---: | ---: | ---: | ---: |
| empty server | 57.9 | 57.9 | 2 | 221 | 0.4 |
| import and candidate | 88.9 | 110.0 | 2 | 225 | 5.4 |
| static check | 95.9 | 105.0 | 2 | 225 | 5.4 |
| simulated check | 101.7 | 1762.1 | 2 | 226 | 5.4 |
| publish and revert | 98.9 | 107.1 | 2 | 225 | 5.4 |
| geometry and graph | 111.9 | 119.7 | 2 | 225 | 5.4 |
| traces | 163.8 | 223.2 | 2 | 225 | 30.3 |
| forecasts | 262.1 | 1156.0 | 2 | 228 | 37.5 |
| series and drill-down | 275.6 | 275.6 | 2 | 228 | 37.5 |
| events and diagnosis | 276.3 | 276.3 | 2 | 228 | 37.5 |
| start and cancel | 989.7 | 1235.6 | 3 | 370 | 55.5 |
| cold reads after restarts | 271.7 | 271.7 | 2 | 221 | 57.5 |
| live run (server started for it) | 96.9 | 879.6 | 2 | 226 | 9.6 |

Disk per import 166707 bytes, a forecast takes 581155 bytes besides its minutes.

**Time per predicted minute.** 6.52 s for 839 simulated minutes (720 lead-in, 120 predicted), engine start included: 7.8 ms a minute. One step alone: p50 5.38, p99 7.91, largest 32.18 ms. A minute's work fits in a minute 1865 times over at the largest step. From the request to the finished forecast: 63.2 s.

**Disk per day, extrapolated.** Basis: one forecast that runs all day, 1547 compressed bytes a minute (measured over 839 stored minutes) times 1440, plus one stored day of recording (682580 bytes): 2.9 MB a day before database overhead. The limit of 2000 MB for traces and forecasts is then reached after about 687 days.
