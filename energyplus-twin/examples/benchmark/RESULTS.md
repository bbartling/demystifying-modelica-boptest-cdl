# Benchmark of the fault detector

**The second set, drawn from a new secret seed after the rules were frozen, and graded once.** Its days were never seen, but they come from the same generator: the same building, and the same kinds of fault as the [first set](RESULTS_FIRST.md), from which the rules were improved. It is no test of another building or of another kind of fault. Compared with the first set: 52 of 69 observable faults noticed instead of 40, 32 causes right instead of 7, 1 false alarm on 14 healthy days instead of 23. Afterwards the judge was made stricter: a deviation that began before the fault no longer counts for it. The same answers were scored again and every number stayed the same. The price is that 73 % of the point-hours are judged instead of 94 %, and in winter only 8 of 19 faults are noticed.

Written by `grade.py`. **Everything here is synthetic.** These numbers are no promise for a real building. [README.md](README.md) says how an answer is judged.

112 graded days on 14 base days. Code of git revision 70273b0ec208339dcb540e73814001ea82f9eae2, EnergyPlus 26.1.0 (6f2e40d102), limits of 17 reference days, frozen 2026-12-28T22:50:27.664385+00:00.
95 % intervals are a percentile bootstrap over base days (2000 draws, fixed seed), given only where at least 12 base days contribute.

## Results

| Question | Answer | 95 % interval | Base days |
| --- | --- | --- | --- |
| Eligible hours of all days (days x 24 h) | 2688 h on 112 days | — | 14 |
| Judged share of the eligible point-hours | 23688.4 of 32256 (73 %) | 63 to 81 % | 14 |
| False alarms per eligible healthy day | 0.07 (1 events on 14 days) | 0.00 to 0.21 | 14 |
| False alarms per eligible nuisance day | 0.65 (13 events on 20 days) | 0.11 to 1.37 | 14 |
| Healthy days without any event | 13 of 14 (93 %) | 79 to 100 % | 14 |
| Nuisance days without any event | 15 of 20 (75 %) | 57 to 91 % | 14 |
| False alarms on all days, also before an onset | 19 events on 112 days | — | 14 |
| Observable faults | 69 | — | 14 |
| Recall: observable faults noticed | 52 of 69 (75 %) | 61 to 88 % | 14 |
| Missed observable faults | 17 of 69 (25 %) | 12 to 39 % | 14 |
| Unobservable faults (no recorded value shows them) | 15 | — | 10 |
| Unobservable faults where no cause was named | 14 of 15 (93 %) | — | 10 |
| Recall when unobservable faults count as missed | 52 of 84 (62 %) | 51 to 72 % | 14 |
| Precision of events: matched / (matched + false alarms) | 52 of 71 (73 %) | 61 to 89 % | 14 |
| Further events of a fault already matched (neither right nor false) | 89 | — | 12 |
| Precision of named causes: named causes that are the true cause of the matched fault | 32 of 33 (97 %) | 89 to 100 % | 14 |
| Right cause and no other | 32 of 69 (46 %) | 37 to 55 % | 14 |
| Right cause together with others | 0 of 69 (0 %) | 0 to 0 % | 14 |
| Wrong cause named | 1 of 69 (1 %) | 0 to 4 % | 14 |
| Right abstention: observable faults whose cause could not be known, noticed and no cause named | 4 of 11 (36 %) | — | 9 |
| Abstained although one cause could be known (of the observable faults with one) | 15 of 58 (26 %) | 17 to 35 % | 14 |
| Noticed, and no diagnosis of the matched event | 0 of 69 (0 %) | 0 to 0 % | 14 |
| Named although other causes look the same (of the unknowable ones noticed) | 2 of 6 (33 %) | — | 6 |
| Delay from the first observable minute to the arrival of the alarm, min: median, p90, max | 22, 444, 824 (52 detected faults, 14 base days) | — | 14 |

## Matched pairs

An event that the healthy twin of the same day raises as well (same point, kind and direction, overlapping periods) is no evidence for the fault.

| Question | Answer | 95 % interval | Base days |
| --- | --- | --- | --- |
| Recall, faults of days with a twin | 52 of 69 (75 %) | 61 to 88 % | 14 |
| Recall without the events the twin raises too | 52 of 69 (75 %) | 61 to 88 % | 14 |
| Matched events that the twin raises too | 0 of 52 (0 %) | 0 to 0 % | 14 |
| False alarms of these days that the twin raises too | 4 of 18 (22 %) | — | 7 |

0 days with faults have no twin among the judged days.

## By season

| Season | Faults | Noticed | 95 % | Right cause only | Wrong cause | Unobservable | Delay, min: median, p90, max | Base days |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| shoulder | 38 | 27 of 30 (90 %) | — | 15 of 30 (50 %) | 1 of 30 (3 %) | 8 | 24, 470, 824 (27 detected faults, 6 base days) | 6 |
| summer | 25 | 17 of 20 (85 %) | — | 11 of 20 (55 %) | 0 of 20 (0 %) | 5 | 21, 421, 444 (17 detected faults, 4 base days) | 4 |
| winter | 21 | 8 of 19 (42 %) | — | 6 of 19 (32 %) | 0 of 19 (0 %) | 2 | 20.5, 749, 749 (8 detected faults, 4 base days) | 4 |

## By kind of day

| Kind of day | Faults | Noticed | 95 % | Right cause only | Wrong cause | Unobservable | Delay, min: median, p90, max | Base days |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| airflow restriction | 9 | 7 of 9 (78 %) | — | 1 of 9 (11 %) | 0 of 9 (0 %) | 0 | 444, 824, 824 (7 detected faults, 7 base days) | 9 |
| ambiguous | 4 | 2 of 3 (67 %) | — | 0 of 3 (0 %) | 0 of 3 (0 %) | 1 | 361.5, 395, 395 (2 detected faults, 2 base days) | 3 |
| coil capacity loss | 9 | 2 of 2 (100 %) | — | 2 of 2 (100 %) | 0 of 2 (0 %) | 7 | 16, 17, 17 (2 detected faults, 2 base days) | 2 |
| sensor of the controller | 8 | 4 of 8 (50 %) | — | 2 of 8 (25 %) | 0 of 8 (0 %) | 0 | 17, 21, 21 (4 detected faults, 4 base days) | 8 |
| stuck sensor | 8 | 7 of 7 (100 %) | — | 7 of 7 (100 %) | 0 of 7 (0 %) | 1 | -2, 236, 236 (7 detected faults, 7 base days) | 7 |
| supply sensor bias | 8 | 8 of 8 (100 %) | — | 8 of 8 (100 %) | 0 of 8 (0 %) | 0 | 16, 25, 25 (8 detected faults, 8 base days) | 8 |
| two faults | 12 | 9 of 10 (90 %) | — | 5 of 10 (50 %) | 1 of 10 (10 %) | 2 | 23, 544, 544 (9 detected faults, 6 base days) | 6 |
| unobservable | 4 | 0 of 0 | — | 0 of 0 | 0 of 0 | 4 | — (0 detected faults, 0 base days) | 0 |
| zone sensor bias | 12 | 9 of 12 (75 %) | 50 to 100 % | 7 of 12 (58 %) | 0 of 12 (0 %) | 0 | 17, 470, 470 (9 detected faults, 9 base days) | 12 |
| zone sensor drift | 10 | 4 of 10 (40 %) | — | 0 of 10 (0 %) | 0 of 10 (0 %) | 0 | 103, 437, 437 (4 detected faults, 4 base days) | 10 |

## By fault

| Fault | Faults | Noticed | 95 % | Right cause only | Wrong cause | Unobservable | Delay, min: median, p90, max | Base days |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| airflow restriction | 14 | 11 of 14 (79 %) | — | 2 of 14 (14 %) | 0 of 14 (0 %) | 0 | 421, 749, 824 (11 detected faults, 9 base days) | 11 |
| coil capacity loss | 14 | 3 of 3 (100 %) | — | 3 of 3 (100 %) | 0 of 3 (0 %) | 11 | 15, 17, 17 (3 detected faults, 3 base days) | 3 |
| reheat capacity loss | 3 | 0 of 0 | — | 0 of 0 | 0 of 0 | 3 | — (0 detected faults, 0 base days) | 0 |
| sensor of the controller | 8 | 4 of 8 (50 %) | — | 2 of 8 (25 %) | 0 of 8 (0 %) | 0 | 17, 21, 21 (4 detected faults, 4 base days) | 8 |
| stuck sensor | 8 | 7 of 7 (100 %) | — | 7 of 7 (100 %) | 0 of 7 (0 %) | 1 | -2, 236, 236 (7 detected faults, 7 base days) | 7 |
| supply sensor bias | 11 | 11 of 11 (100 %) | — | 11 of 11 (100 %) | 0 of 11 (0 %) | 0 | 16, 22, 25 (11 detected faults, 10 base days) | 10 |
| zone sensor bias | 14 | 11 of 14 (79 %) | 50 to 100 % | 7 of 14 (50 %) | 0 of 14 (0 %) | 0 | 22, 268, 470 (11 detected faults, 9 base days) | 12 |
| zone sensor drift | 12 | 5 of 12 (42 %) | — | 0 of 12 (0 %) | 1 of 12 (8 %) | 0 | 121, 437, 437 (5 detected faults, 4 base days) | 11 |

## By size

| Size | Faults | Noticed | 95 % | Right cause only | Wrong cause | Unobservable | Delay, min: median, p90, max | Base days |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| airflow restriction: 0.4 | 5 | 4 of 5 (80 %) | — | 2 of 5 (40 %) | 0 of 5 (0 %) | 0 | 175.5, 749, 749 (4 detected faults, 4 base days) | 5 |
| airflow restriction: 0.6 | 4 | 3 of 4 (75 %) | — | 0 of 4 (0 %) | 0 of 4 (0 %) | 0 | 444, 544, 544 (3 detected faults, 3 base days) | 4 |
| airflow restriction: 0.8 | 5 | 4 of 5 (80 %) | — | 0 of 5 (0 %) | 0 of 5 (0 %) | 0 | 436.5, 824, 824 (4 detected faults, 4 base days) | 5 |
| coil capacity loss: 0.45 | 4 | 2 of 2 (100 %) | — | 2 of 2 (100 %) | 0 of 2 (0 %) | 2 | 15, 15, 15 (2 detected faults, 2 base days) | 2 |
| coil capacity loss: 0.65 | 5 | 1 of 1 (100 %) | — | 1 of 1 (100 %) | 0 of 1 (0 %) | 4 | 17, 17, 17 (1 detected faults, 1 base days) | 1 |
| coil capacity loss: 0.85 | 5 | 0 of 0 | — | 0 of 0 | 0 of 0 | 5 | — (0 detected faults, 0 base days) | 0 |
| reheat capacity loss: 100 | 2 | 0 of 0 | — | 0 of 0 | 0 of 0 | 2 | — (0 detected faults, 0 base days) | 0 |
| reheat capacity loss: 300 | 1 | 0 of 0 | — | 0 of 0 | 0 of 0 | 1 | — (0 detected faults, 0 base days) | 0 |
| sensor of the controller: 0.3 | 3 | 1 of 3 (33 %) | — | 0 of 3 (0 %) | 0 of 3 (0 %) | 0 | 14, 14, 14 (1 detected faults, 1 base days) | 3 |
| sensor of the controller: 0.8 | 3 | 2 of 3 (67 %) | — | 1 of 3 (33 %) | 0 of 3 (0 %) | 0 | 18, 21, 21 (2 detected faults, 2 base days) | 3 |
| sensor of the controller: 1.5 | 2 | 1 of 2 (50 %) | — | 1 of 2 (50 %) | 0 of 2 (0 %) | 0 | 19, 19, 19 (1 detected faults, 1 base days) | 2 |
| stuck sensor: 120 | 2 | 1 of 1 (100 %) | — | 1 of 1 (100 %) | 0 of 1 (0 %) | 1 | 56, 56, 56 (1 detected faults, 1 base days) | 1 |
| stuck sensor: 1440 | 3 | 3 of 3 (100 %) | — | 3 of 3 (100 %) | 0 of 3 (0 %) | 0 | 55, 236, 236 (3 detected faults, 3 base days) | 3 |
| stuck sensor: 360 | 3 | 3 of 3 (100 %) | — | 3 of 3 (100 %) | 0 of 3 (0 %) | 0 | -24, -2, -2 (3 detected faults, 3 base days) | 3 |
| supply sensor bias: 0.3 | 3 | 3 of 3 (100 %) | — | 3 of 3 (100 %) | 0 of 3 (0 %) | 0 | 22, 25, 25 (3 detected faults, 2 base days) | 2 |
| supply sensor bias: 1 | 4 | 4 of 4 (100 %) | — | 4 of 4 (100 %) | 0 of 4 (0 %) | 0 | 16, 18, 18 (4 detected faults, 4 base days) | 4 |
| supply sensor bias: 2 | 4 | 4 of 4 (100 %) | — | 4 of 4 (100 %) | 0 of 4 (0 %) | 0 | 15, 15, 15 (4 detected faults, 4 base days) | 4 |
| zone sensor bias: 0.2 | 3 | 1 of 3 (33 %) | — | 0 of 3 (0 %) | 0 of 3 (0 %) | 0 | 268, 268, 268 (1 detected faults, 1 base days) | 3 |
| zone sensor bias: 0.5 | 4 | 4 of 4 (100 %) | — | 2 of 4 (50 %) | 0 of 4 (0 %) | 0 | 19.5, 470, 470 (4 detected faults, 4 base days) | 4 |
| zone sensor bias: 1 | 3 | 2 of 3 (67 %) | — | 2 of 3 (67 %) | 0 of 3 (0 %) | 0 | 20.5, 24, 24 (2 detected faults, 2 base days) | 3 |
| zone sensor bias: 2 | 4 | 4 of 4 (100 %) | — | 3 of 4 (75 %) | 0 of 4 (0 %) | 0 | 20, 247, 247 (4 detected faults, 4 base days) | 4 |
| zone sensor drift: 0.03 | 4 | 2 of 4 (50 %) | — | 0 of 4 (0 %) | 0 of 4 (0 %) | 0 | 103, 121, 121 (2 detected faults, 2 base days) | 4 |
| zone sensor drift: 0.08 | 4 | 1 of 4 (25 %) | — | 0 of 4 (0 %) | 0 of 4 (0 %) | 0 | 437, 437, 437 (1 detected faults, 1 base days) | 4 |
| zone sensor drift: 0.2 | 4 | 2 of 4 (50 %) | — | 0 of 4 (0 %) | 1 of 4 (25 %) | 0 | 205, 352, 352 (2 detected faults, 2 base days) | 4 |

## By place

| Place | Faults | Noticed | 95 % | Right cause only | Wrong cause | Unobservable | Delay, min: median, p90, max | Base days |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| plant | 39 | 18 of 25 (72 %) | 50 to 91 % | 7 of 25 (28 %) | 0 of 25 (0 %) | 14 | 175.5, 749, 824 (18 detected faults, 13 base days) | 14 |
| telemetry | 45 | 34 of 44 (77 %) | 64 to 89 % | 25 of 44 (57 %) | 1 of 44 (2 %) | 1 | 19.5, 268, 470 (34 detected faults, 13 base days) | 14 |

## Healthy and nuisance days by season

| Season | Healthy: false alarms per day | 95 % | Base days | Nuisance: false alarms per day | 95 % | Base days |
| --- | --- | --- | --- | --- | --- | --- |
| shoulder | 0.00 (0 events on 6 days) | — | 6 | 0.62 (5 events on 8 days) | — | 6 |
| summer | 0.25 (1 events on 4 days) | — | 4 | 1.20 (6 events on 5 days) | — | 4 |
| winter | 0.00 (0 events on 4 days) | — | 4 | 0.29 (2 events on 7 days) | — | 4 |

## Healthy and nuisance days by kind

| Kind | Days | False alarms per eligible day | 95 % | Base days |
| --- | --- | --- | --- | --- |
| controller deadband | 4 | 2.75 (11 events on 4 days) | — | 4 |
| feedback lag | 4 | 0.25 (1 events on 4 days) | — | 4 |
| healthy twin | 14 | 0.07 (1 events on 14 days) | 0.00 to 0.21 | 14 |
| other occupancy | 4 | 0.25 (1 events on 4 days) | — | 4 |
| schedule shifted | 4 | 0.00 (0 events on 4 days) | — | 4 |
| weather station dropout | 4 | 0.00 (0 events on 4 days) | — | 4 |

## Missed faults (17)

| Day | Base day | Season | Kind | Cause | Size | Onset | First observable | Affected |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0aade7ab2066eb81 | b00 | winter | ambiguous | air flow restriction | 0.6 | 2026-01-20T18:00:00+00:00 | 2026-01-20T18:00:00+00:00 | ZA-T, ZB-T, AHU-SAT, AHU-FLOW, ZA-FLOW, ZB-FLOW, ZB-DAMPER, ZA-DAT, ZB-DAT, ZA-REHEAT |
| 21a4801ec2b86899 | b02 | winter | sensor of the controller | zone air sensor | 0.8 | 2026-01-20T21:10:00+00:00 | 2026-01-20T21:11:00+00:00 | ZB-T, AHU-FLOW, ZB-FLOW, ZB-DAMPER |
| 53bdc7e6958a5f07 | b05 | summer | zone sensor drift | zone air sensor | 0.03 | 2026-08-25T20:22:00+00:00 | 2026-08-26T00:13:00+00:00 | ZB-T |
| 76c347c8161f81b3 | b02 | winter | zone sensor drift | zone air sensor | 0.2 | 2026-01-20T13:30:00+00:00 | 2026-01-20T14:02:00+00:00 | ZB-T |
| 7cdd4b3a099640e1 | b00 | winter | zone sensor bias | zone air sensor | 1.0 | 2026-01-21T15:17:00+00:00 | 2026-01-21T15:17:00+00:00 | ZB-T |
| 87c63b1d5844f240 | b07 | summer | sensor of the controller | zone air sensor | -1.5 | 2026-07-28T14:12:00+00:00 | 2026-07-28T14:13:00+00:00 | ZB-T, AHU-FLOW, ZB-FLOW, ZB-DAMPER |
| 94787d008393c878 | b03 | winter | zone sensor drift | zone air sensor | -0.08 | 2026-12-15T14:31:00+00:00 | 2026-12-15T15:58:00+00:00 | ZB-T |
| 9e3a405f765ebd1b | b01 | winter | zone sensor drift | zone air sensor | 0.08 | 2026-02-24T16:51:00+00:00 | 2026-02-24T18:18:00+00:00 | ZB-T |
| ac910bc20e0ab653 | b13 | shoulder | two faults | zone air sensor | -0.08 | 2026-10-16T19:23:00+00:00 | 2026-10-16T20:42:00+00:00 | ZB-T |
| b25a4a3f128e7b9a | b06 | summer | zone sensor drift | zone air sensor | -0.2 | 2026-07-03T19:34:00+00:00 | 2026-07-03T20:09:00+00:00 | ZA-T |
| b6aea738ad7f910a | b00 | winter | sensor of the controller | zone air sensor | 0.3 | 2026-01-21T17:31:00+00:00 | 2026-01-21T17:31:00+00:00 | ZB-T, AHU-FLOW, ZB-FLOW, ZB-DAMPER |
| cac6f446ebc4b83f | b00 | winter | zone sensor drift | zone air sensor | -0.03 | 2026-01-21T19:17:00+00:00 | 2026-01-21T22:54:00+00:00 | ZA-T |
| e2646973e8f9ae3f | b01 | winter | airflow restriction | air flow restriction | 0.8 | 2026-02-23T18:00:00+00:00 | 2026-02-23T18:00:00+00:00 | ZB-T, AHU-SAT, AHU-FLOW, ZB-FLOW, ZB-DAMPER, ZA-DAT, ZB-DAT |
| ea4de01ca63bffe1 | b13 | shoulder | sensor of the controller | zone air sensor | 0.3 | 2026-10-16T20:00:00+00:00 | 2026-10-16T20:00:00+00:00 | ZB-T, ZB-FLOW, ZB-DAMPER |
| eb2e926c65e68dc9 | b08 | shoulder | zone sensor bias | zone air sensor | 0.2 | 2026-11-18T13:36:00+00:00 | 2026-11-18T13:36:00+00:00 | ZA-T |
| efc0a5df0c0c5f15 | b03 | winter | zone sensor bias | zone air sensor | 0.2 | 2026-12-15T16:44:00+00:00 | 2026-12-15T16:44:00+00:00 | ZA-T |
| f493229d3878de07 | b00 | winter | airflow restriction | air flow restriction | 0.4 | 2026-01-20T18:00:00+00:00 | 2026-01-20T18:00:00+00:00 | ZA-T, ZB-T, AHU-SAT, AHU-FLOW, ZB-FLOW, ZB-DAMPER, ZA-DAT, ZB-DAT, ZA-REHEAT |

## Unobservable faults (15)

| Day | Base day | Season | Kind | Cause | Size | Onset |
| --- | --- | --- | --- | --- | --- | --- |
| 225daa1e075470d6 | b03 | winter | stuck sensor | stuck sensor | 120 | 2026-12-15T15:40:00+00:00 |
| 25191f19f9c47ba3 | b13 | shoulder | coil capacity loss | less cooling from the coil | 0.65 | 2026-10-16T18:39:00+00:00 |
| 29696a8587450ef3 | b04 | summer | coil capacity loss | less cooling from the coil | 0.65 | 2026-06-09T20:12:00+00:00 |
| 2bea9f044ca4e483 | b08 | shoulder | coil capacity loss | less cooling from the coil | 0.85 | 2026-11-18T19:18:00+00:00 |
| 2f5526c36a47eb48 | b03 | winter | unobservable | less cooling from the coil | 0.45 | 2026-12-15T14:05:00+00:00 |
| 49f17a2ab86d08cb | b08 | shoulder | two faults | less cooling from the coil | 0.65 | 2026-11-18T16:50:00+00:00 |
| 4de6364b8c77cb44 | b04 | summer | unobservable | less heat from the reheat coil | 300.0 | 2026-06-08T18:00:00+00:00 |
| 4f21cc0842f3f76e | b06 | summer | unobservable | less heat from the reheat coil | 100.0 | 2026-07-02T18:00:00+00:00 |
| 681bcc6e7ccc5c04 | b08 | shoulder | ambiguous | less cooling from the coil | 0.85 | 2026-11-18T18:00:00+00:00 |
| 6f7693e3365102ed | b11 | shoulder | coil capacity loss | less cooling from the coil | 0.85 | 2026-10-08T16:58:00+00:00 |
| 820a348575eae8c6 | b12 | shoulder | coil capacity loss | less cooling from the coil | 0.85 | 2026-05-01T16:40:00+00:00 |
| 93cf2e83e13d9aa9 | b04 | summer | two faults | less cooling from the coil | 0.85 | 2026-06-09T18:00:00+00:00 |
| aac617c24ac738e6 | b07 | summer | unobservable | less heat from the reheat coil | 100.0 | 2026-07-27T18:00:00+00:00 |
| e86107a271408ddb | b10 | shoulder | coil capacity loss | less cooling from the coil | 0.65 | 2026-05-07T15:59:00+00:00 |
| fd463f55cf998770 | b09 | shoulder | coil capacity loss | less cooling from the coil | 0.45 | 2026-04-29T15:12:00+00:00 |

## Wrong causes (1)

| Day | Base day | Season | Kind | True cause | Named | Alike | Event |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 3340390e85d8e6c9 | b10 | shoulder | two faults | zone air sensor | less cooling from the coil | zone air sensor | ZA-T/deviation/2026-05-08T02:31:00+00:00 |

## Causes named that no matched event supports (1)

| Day | Base day | Season | Kind | Named | Points |
| --- | --- | --- | --- | --- | --- |
| 225daa1e075470d6 | b03 | winter | stuck sensor | stuck sensor | ZA-T |

## False alarms (19)

| Day | Base day | Season | Kind | Point | Event | Onset estimate | Arrived | Also on the twin |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 054f415007af62ee | b06 | summer | controller deadband | ZA-T | deviation | 2026-07-03T12:21:00+00:00 | 2026-07-03T12:49:04.400000+00:00 | no |
| 054f415007af62ee | b06 | summer | controller deadband | ZB-T | deviation | 2026-07-03T12:52:00+00:00 | 2026-07-03T13:20:07.900000+00:00 | no |
| 054f415007af62ee | b06 | summer | controller deadband | ZB-T | deviation | 2026-07-03T16:14:00+00:00 | 2026-07-03T16:37:02.400000+00:00 | no |
| 054f415007af62ee | b06 | summer | controller deadband | ZB-T | deviation | 2026-07-04T01:32:00+00:00 | 2026-07-04T02:00:04.500000+00:00 | no |
| 054f415007af62ee | b06 | summer | controller deadband | ZB-T | deviation | 2026-07-04T03:21:00+00:00 | 2026-07-04T03:44:05.200000+00:00 | no |
| 225daa1e075470d6 | b03 | winter | stuck sensor | ZA-T | still | 2026-12-15T15:38:00+00:00 | 2026-12-15T16:39:05.400000+00:00 | no |
| 53bdc7e6958a5f07 | b05 | summer | zone sensor drift | ZB-DAMPER | deviation | 2026-08-25T12:47:00+00:00 | 2026-08-25T13:15:03.300000+00:00 | yes |
| 54b7ff6357a73b51 | b05 | summer | healthy twin | ZB-DAMPER | deviation | 2026-08-25T12:47:00+00:00 | 2026-08-25T13:15:03.300000+00:00 | no twin |
| 60c3e0e984c394e0 | b04 | summer | feedback lag | ZB-FLOW | deviation | 2026-06-09T11:49:00+00:00 | 2026-06-09T12:17:07.300000+00:00 | no |
| 776a6a478c9285f4 | b01 | winter | other occupancy | ZB-T | deviation | 2026-02-24T08:30:00+00:00 | 2026-02-24T08:58:05.300000+00:00 | no |
| 7c7e08e5459ccaba | b02 | winter | controller deadband | ZA-T | deviation | 2026-01-20T18:24:00+00:00 | 2026-01-20T18:47:02.400000+00:00 | no |
| a09ea36d94dd31db | b09 | shoulder | controller deadband | ZA-T | deviation | 2026-04-29T14:28:00+00:00 | 2026-04-29T14:59:00+00:00 | no |
| a09ea36d94dd31db | b09 | shoulder | controller deadband | ZB-T | deviation | 2026-04-29T14:37:00+00:00 | 2026-04-29T15:05:07.300000+00:00 | no |
| a09ea36d94dd31db | b09 | shoulder | controller deadband | ZA-T | deviation | 2026-04-29T19:17:00+00:00 | 2026-04-29T19:45:02+00:00 | no |
| a09ea36d94dd31db | b09 | shoulder | controller deadband | ZB-T | deviation | 2026-04-29T19:17:00+00:00 | 2026-04-29T19:45:07.600000+00:00 | no |
| a09ea36d94dd31db | b09 | shoulder | controller deadband | ZB-T | deviation | 2026-04-29T22:32:00+00:00 | 2026-04-29T22:55:07.100000+00:00 | no |
| a966a14b5c4a2137 | b05 | summer | supply sensor bias | ZB-DAMPER | deviation | 2026-08-25T12:47:00+00:00 | 2026-08-25T13:15:03.300000+00:00 | yes |
| c589508b73a495b5 | b05 | summer | zone sensor bias | ZB-DAMPER | deviation | 2026-08-25T12:47:00+00:00 | 2026-08-25T13:15:03.300000+00:00 | yes |
| f23681f3485faef8 | b05 | summer | coil capacity loss | ZB-DAMPER | deviation | 2026-08-25T12:47:00+00:00 | 2026-08-25T13:15:03.300000+00:00 | yes |

## Online check

36 times cut on 12 days: 42 events said by the cut, compared between the whole recording, the recording cut there, and the recording with every later value replaced by nonsense. **0 differences.**

## Limits learned from the reference days

One set for all seasons; the detector separates them by mode of operation and outdoor temperature. 4 steady modes:

1. `ahu.cooling_supply_setpoint_c=13, zone_a.cooling_setpoint_c=24, zone_a.heating_setpoint_c=21, zone_b.cooling_setpoint_c=23.5, zone_b.heating_setpoint_c=21, zone_b_vav_reheat.min_flow_fraction=0.35`
2. `ahu.cooling_supply_setpoint_c=13, zone_a.cooling_setpoint_c=28, zone_a.heating_setpoint_c=16, zone_b.cooling_setpoint_c=28, zone_b.heating_setpoint_c=16, zone_b_vav_reheat.min_flow_fraction=0.3`
3. `ahu.cooling_supply_setpoint_c=14.5, zone_a.cooling_setpoint_c=24, zone_a.heating_setpoint_c=21, zone_b.cooling_setpoint_c=23.5, zone_b.heating_setpoint_c=21, zone_b_vav_reheat.min_flow_fraction=0.35`
4. `ahu.cooling_supply_setpoint_c=14.5, zone_a.cooling_setpoint_c=28, zone_a.heating_setpoint_c=16, zone_b.cooling_setpoint_c=28, zone_b.heating_setpoint_c=16, zone_b_vav_reheat.min_flow_fraction=0.3`
