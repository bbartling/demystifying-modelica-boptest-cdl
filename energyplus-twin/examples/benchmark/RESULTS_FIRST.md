# Benchmark of the fault detector

**This is the first set, judged by the rules of that time.** The rules were rewritten after it was opened, so it says nothing about the present ones. The test of those is [RESULTS.md](RESULTS.md).

Written by `grade.py`. **Everything here is synthetic.** These numbers are no promise for a real building. [README.md](README.md) says how an answer is judged.

112 graded days on 14 base days. Code of git revision 2b294e927cc567ff3908d4e6fef350e898bc5703, EnergyPlus 26.1.0 (6f2e40d102), limits of 17 reference days, frozen 2026-12-28T21:27:31.366684+00:00.
95 % intervals are a percentile bootstrap over base days (2000 draws, fixed seed), given only where at least 12 base days contribute.

## Results

| Question | Answer | 95 % interval | Base days |
| --- | --- | --- | --- |
| Eligible hours of all days (days x 24 h) | 2688 h on 112 days | — | 14 |
| Judged share of the eligible point-hours | 30387.4 of 32256 (94 %) | 93 to 95 % | 14 |
| False alarms per eligible healthy day | 1.64 (23 events on 14 days) | 0.00 to 3.93 | 14 |
| False alarms per eligible nuisance day | 2.05 (41 events on 20 days) | — | 11 |
| Healthy days without any event | 11 of 14 (79 %) | 57 to 100 % | 14 |
| Nuisance days without any event | 16 of 20 (80 %) | — | 11 |
| False alarms on all days, also before an onset | 169 events on 112 days | — | 14 |
| Observable faults | 69 | — | 14 |
| Recall: observable faults noticed | 40 of 69 (58 %) | 47 to 70 % | 14 |
| Missed observable faults | 29 of 69 (42 %) | 30 to 53 % | 14 |
| Unobservable faults (no recorded value shows them) | 15 | — | 10 |
| Unobservable faults where no cause was named | 12 of 15 (80 %) | — | 10 |
| Recall when unobservable faults count as missed | 40 of 84 (48 %) | 39 to 56 % | 14 |
| Precision of events: matched / (matched + false alarms) | 40 of 209 (19 %) | 9 to 78 % | 14 |
| Further events of a fault already matched (neither right nor false) | 101 | — | 12 |
| Precision of named causes: named causes that are the true cause of the matched fault | 7 of 11 (64 %) | — | 9 |
| Right cause and no other | 7 of 69 (10 %) | 4 to 17 % | 14 |
| Right cause together with others | 0 of 69 (0 %) | 0 to 0 % | 14 |
| Wrong cause named | 1 of 69 (1 %) | 0 to 5 % | 14 |
| Right abstention: observable faults whose cause could not be known, noticed and no cause named | 6 of 12 (50 %) | — | 10 |
| Abstained although one cause could be known (of the observable faults with one) | 26 of 57 (46 %) | 32 to 58 % | 14 |
| Noticed, and no diagnosis of the matched event | 0 of 69 (0 %) | 0 to 0 % | 14 |
| Named although other causes look the same (of the unknowable ones noticed) | 1 of 7 (14 %) | — | 5 |
| Delay from the first observable minute to the arrival of the alarm, min: median, p90, max | 42.5, 715, 887 (40 detected faults, 14 base days) | — | 14 |

## Matched pairs

An event that the healthy twin of the same day raises as well (same point, kind and direction, overlapping periods) is no evidence for the fault.

| Question | Answer | 95 % interval | Base days |
| --- | --- | --- | --- |
| Recall, faults of days with a twin | 40 of 69 (58 %) | 47 to 70 % | 14 |
| Recall without the events the twin raises too | 40 of 69 (58 %) | 47 to 70 % | 14 |
| Matched events that the twin raises too | 6 of 40 (15 %) | 0 to 32 % | 14 |
| False alarms of these days that the twin raises too | 129 of 146 (88 %) | — | 6 |

0 days with faults have no twin among the judged days.

## By season

| Season | Faults | Noticed | 95 % | Right cause only | Wrong cause | Unobservable | Delay, min: median, p90, max | Base days |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| shoulder | 29 | 13 of 22 (59 %) | — | 2 of 22 (9 %) | 1 of 22 (5 %) | 7 | 96, 464, 870 (13 detected faults, 5 base days) | 5 |
| summer | 26 | 12 of 23 (52 %) | — | 2 of 23 (9 %) | 0 of 23 (0 %) | 3 | 87.5, 715, 794 (12 detected faults, 4 base days) | 4 |
| winter | 29 | 15 of 24 (62 %) | — | 3 of 24 (12 %) | 0 of 24 (0 %) | 5 | 24, 884, 887 (15 detected faults, 5 base days) | 5 |

## By kind of day

| Kind of day | Faults | Noticed | 95 % | Right cause only | Wrong cause | Unobservable | Delay, min: median, p90, max | Base days |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| airflow restriction | 9 | 9 of 9 (100 %) | — | 0 of 9 (0 %) | 1 of 9 (11 %) | 0 | 715, 887, 887 (9 detected faults, 9 base days) | 9 |
| ambiguous | 4 | 3 of 4 (75 %) | — | 0 of 4 (0 %) | 0 of 4 (0 %) | 0 | 23, 404, 404 (3 detected faults, 3 base days) | 4 |
| coil capacity loss | 9 | 2 of 5 (40 %) | — | 0 of 5 (0 %) | 0 of 5 (0 %) | 4 | 76, 128, 128 (2 detected faults, 2 base days) | 5 |
| sensor of the controller | 8 | 4 of 8 (50 %) | — | 1 of 8 (12 %) | 0 of 8 (0 %) | 0 | 31, 346, 346 (4 detected faults, 4 base days) | 8 |
| stuck sensor | 8 | 5 of 5 (100 %) | — | 5 of 5 (100 %) | 0 of 5 (0 %) | 3 | 17, 47, 47 (5 detected faults, 5 base days) | 5 |
| supply sensor bias | 8 | 3 of 8 (38 %) | — | 0 of 8 (0 %) | 0 of 8 (0 %) | 0 | 187, 274, 274 (3 detected faults, 3 base days) | 8 |
| two faults | 12 | 2 of 8 (25 %) | — | 0 of 8 (0 %) | 0 of 8 (0 %) | 4 | 195, 367, 367 (2 detected faults, 2 base days) | 6 |
| unobservable | 4 | 0 of 0 | — | 0 of 0 | 0 of 0 | 4 | — (0 detected faults, 0 base days) | 0 |
| zone sensor bias | 12 | 7 of 12 (58 %) | 33 to 83 % | 1 of 12 (8 %) | 0 of 12 (0 %) | 0 | 27, 96, 96 (7 detected faults, 7 base days) | 12 |
| zone sensor drift | 10 | 5 of 10 (50 %) | — | 0 of 10 (0 %) | 0 of 10 (0 %) | 0 | 349, 398, 398 (5 detected faults, 5 base days) | 10 |

## By fault

| Fault | Faults | Noticed | 95 % | Right cause only | Wrong cause | Unobservable | Delay, min: median, p90, max | Base days |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| airflow restriction | 14 | 13 of 14 (93 %) | — | 0 of 14 (0 %) | 1 of 14 (7 %) | 0 | 404, 884, 887 (13 detected faults, 9 base days) | 9 |
| coil capacity loss | 19 | 2 of 7 (29 %) | — | 0 of 7 (0 %) | 0 of 7 (0 %) | 12 | 76, 128, 128 (2 detected faults, 2 base days) | 5 |
| sensor of the controller | 8 | 4 of 8 (50 %) | — | 1 of 8 (12 %) | 0 of 8 (0 %) | 0 | 31, 346, 346 (4 detected faults, 4 base days) | 8 |
| stuck sensor | 8 | 5 of 5 (100 %) | — | 5 of 5 (100 %) | 0 of 5 (0 %) | 3 | 17, 47, 47 (5 detected faults, 5 base days) | 5 |
| supply sensor bias | 9 | 3 of 9 (33 %) | — | 0 of 9 (0 %) | 0 of 9 (0 %) | 0 | 187, 274, 274 (3 detected faults, 3 base days) | 8 |
| zone sensor bias | 13 | 7 of 13 (54 %) | 27 to 83 % | 1 of 13 (8 %) | 0 of 13 (0 %) | 0 | 27, 96, 96 (7 detected faults, 7 base days) | 12 |
| zone sensor drift | 13 | 6 of 13 (46 %) | — | 0 of 13 (0 %) | 0 of 13 (0 %) | 0 | 358, 398, 398 (6 detected faults, 5 base days) | 11 |

## By size

| Size | Faults | Noticed | 95 % | Right cause only | Wrong cause | Unobservable | Delay, min: median, p90, max | Base days |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| airflow restriction: 0.4 | 4 | 4 of 4 (100 %) | — | 0 of 4 (0 %) | 1 of 4 (25 %) | 0 | 213.5, 464, 464 (4 detected faults, 4 base days) | 4 |
| airflow restriction: 0.6 | 5 | 5 of 5 (100 %) | — | 0 of 5 (0 %) | 0 of 5 (0 %) | 0 | 23, 884, 884 (5 detected faults, 5 base days) | 5 |
| airflow restriction: 0.8 | 5 | 4 of 5 (80 %) | — | 0 of 5 (0 %) | 0 of 5 (0 %) | 0 | 832, 887, 887 (4 detected faults, 4 base days) | 5 |
| coil capacity loss: 0.45 | 7 | 2 of 5 (40 %) | — | 0 of 5 (0 %) | 0 of 5 (0 %) | 2 | 76, 128, 128 (2 detected faults, 2 base days) | 5 |
| coil capacity loss: 0.65 | 6 | 0 of 2 (0 %) | — | 0 of 2 (0 %) | 0 of 2 (0 %) | 4 | — (0 detected faults, 0 base days) | 1 |
| coil capacity loss: 0.85 | 6 | 0 of 0 | — | 0 of 0 | 0 of 0 | 6 | — (0 detected faults, 0 base days) | 0 |
| sensor of the controller: 0.3 | 3 | 0 of 3 (0 %) | — | 0 of 3 (0 %) | 0 of 3 (0 %) | 0 | — (0 detected faults, 0 base days) | 3 |
| sensor of the controller: 0.8 | 3 | 2 of 3 (67 %) | — | 1 of 3 (33 %) | 0 of 3 (0 %) | 0 | 185, 346, 346 (2 detected faults, 2 base days) | 3 |
| sensor of the controller: 1.5 | 2 | 2 of 2 (100 %) | — | 0 of 2 (0 %) | 0 of 2 (0 %) | 0 | 26.5, 38, 38 (2 detected faults, 2 base days) | 2 |
| stuck sensor: 120 | 3 | 0 of 0 | — | 0 of 0 | 0 of 0 | 3 | — (0 detected faults, 0 base days) | 0 |
| stuck sensor: 1440 | 3 | 3 of 3 (100 %) | — | 3 of 3 (100 %) | 0 of 3 (0 %) | 0 | -243, 25, 25 (3 detected faults, 3 base days) | 3 |
| stuck sensor: 360 | 2 | 2 of 2 (100 %) | — | 2 of 2 (100 %) | 0 of 2 (0 %) | 0 | 32, 47, 47 (2 detected faults, 2 base days) | 2 |
| supply sensor bias: 0.3 | 3 | 0 of 3 (0 %) | — | 0 of 3 (0 %) | 0 of 3 (0 %) | 0 | — (0 detected faults, 0 base days) | 3 |
| supply sensor bias: 1 | 3 | 0 of 3 (0 %) | — | 0 of 3 (0 %) | 0 of 3 (0 %) | 0 | — (0 detected faults, 0 base days) | 3 |
| supply sensor bias: 2 | 3 | 3 of 3 (100 %) | — | 0 of 3 (0 %) | 0 of 3 (0 %) | 0 | 187, 274, 274 (3 detected faults, 3 base days) | 3 |
| zone sensor bias: 0.2 | 4 | 1 of 4 (25 %) | — | 0 of 4 (0 %) | 0 of 4 (0 %) | 0 | 23, 23, 23 (1 detected faults, 1 base days) | 4 |
| zone sensor bias: 0.5 | 3 | 1 of 3 (33 %) | — | 0 of 3 (0 %) | 0 of 3 (0 %) | 0 | 27, 27, 27 (1 detected faults, 1 base days) | 3 |
| zone sensor bias: 1 | 3 | 2 of 3 (67 %) | — | 1 of 3 (33 %) | 0 of 3 (0 %) | 0 | 42.5, 56, 56 (2 detected faults, 2 base days) | 3 |
| zone sensor bias: 2 | 3 | 3 of 3 (100 %) | — | 0 of 3 (0 %) | 0 of 3 (0 %) | 0 | 20, 96, 96 (3 detected faults, 3 base days) | 3 |
| zone sensor drift: 0.03 | 4 | 1 of 4 (25 %) | — | 0 of 4 (0 %) | 0 of 4 (0 %) | 0 | 349, 349, 349 (1 detected faults, 1 base days) | 4 |
| zone sensor drift: 0.08 | 5 | 1 of 5 (20 %) | — | 0 of 5 (0 %) | 0 of 5 (0 %) | 0 | 367, 367, 367 (1 detected faults, 1 base days) | 5 |
| zone sensor drift: 0.2 | 4 | 4 of 4 (100 %) | — | 0 of 4 (0 %) | 0 of 4 (0 %) | 0 | 312.5, 398, 398 (4 detected faults, 4 base days) | 4 |

## By place

| Place | Faults | Noticed | 95 % | Right cause only | Wrong cause | Unobservable | Delay, min: median, p90, max | Base days |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| plant | 41 | 19 of 29 (66 %) | 45 to 85 % | 1 of 29 (3 %) | 1 of 29 (3 %) | 12 | 38, 884, 887 (19 detected faults, 11 base days) | 13 |
| telemetry | 43 | 21 of 40 (52 %) | 37 to 69 % | 6 of 40 (15 %) | 0 of 40 (0 %) | 3 | 47, 367, 398 (21 detected faults, 13 base days) | 14 |

## Healthy and nuisance days by season

| Season | Healthy: false alarms per day | 95 % | Base days | Nuisance: false alarms per day | 95 % | Base days |
| --- | --- | --- | --- | --- | --- | --- |
| shoulder | 2.60 (13 events on 5 days) | — | 5 | 2.22 (20 events on 9 days) | — | 5 |
| summer | 0.00 (0 events on 4 days) | — | 4 | 3.00 (12 events on 4 days) | — | 2 |
| winter | 2.00 (10 events on 5 days) | — | 5 | 1.29 (9 events on 7 days) | — | 4 |

## Healthy and nuisance days by kind

| Kind | Days | False alarms per eligible day | 95 % | Base days |
| --- | --- | --- | --- | --- |
| controller deadband | 4 | 1.75 (7 events on 4 days) | — | 4 |
| feedback lag | 4 | 0.00 (0 events on 4 days) | — | 4 |
| healthy twin | 14 | 1.64 (23 events on 14 days) | 0.00 to 3.93 | 14 |
| other occupancy | 4 | 3.00 (12 events on 4 days) | — | 4 |
| schedule shifted | 4 | 3.25 (13 events on 4 days) | — | 4 |
| weather station dropout | 4 | 2.25 (9 events on 4 days) | — | 4 |

## Missed faults (29)

| Day | Base day | Season | Kind | Cause | Size | Onset | First observable | Affected |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 06c2cca8bb853cf9 | b04 | summer | ambiguous | less cooling from the coil | 0.65 | 2026-08-06T12:34:00+00:00 | 2026-08-06T15:14:00+00:00 | ZA-T, ZB-T, AHU-SAT, AHU-FLOW, ZB-FLOW, ZB-DAMPER, ZA-DAT, ZB-DAT |
| 0cc0e41eb4e4bb31 | b13 | winter | sensor of the controller | zone air sensor | 0.8 | 2026-02-13T12:26:00+00:00 | 2026-02-13T12:26:00+00:00 | ZB-T, AHU-SAT, AHU-FLOW, ZB-FLOW, ZB-DAMPER, ZA-DAT, ZB-DAT |
| 173610b82637ad96 | b12 | shoulder | supply sensor bias | supply air sensor | 1.0 | 2026-04-06T14:57:00+00:00 | 2026-04-06T14:57:00+00:00 | AHU-SAT |
| 198fb68ee46c467e | b11 | shoulder | sensor of the controller | zone air sensor | 0.3 | 2026-11-25T18:15:00+00:00 | 2026-11-25T18:16:00+00:00 | ZB-T, AHU-FLOW, ZB-FLOW, ZB-DAMPER |
| 1d5b3b65fda2bf42 | b06 | summer | supply sensor bias | supply air sensor | 0.3 | 2026-06-30T20:16:00+00:00 | 2026-06-30T20:16:00+00:00 | AHU-SAT |
| 2058f37f14264aad | b02 | winter | zone sensor bias | zone air sensor | -0.2 | 2026-02-03T21:24:00+00:00 | 2026-02-03T21:24:00+00:00 | ZB-T |
| 2143ea1b394c9ac2 | b10 | shoulder | sensor of the controller | zone air sensor | -0.3 | 2026-05-01T13:02:00+00:00 | 2026-05-01T13:03:00+00:00 | ZA-T, ZA-DAT, ZA-REHEAT |
| 24ec305989e32f08 | b08 | shoulder | zone sensor drift | zone air sensor | -0.08 | 2026-03-04T19:55:00+00:00 | 2026-03-04T20:59:00+00:00 | ZB-T |
| 28b1c4aa5073e862 | b13 | winter | zone sensor bias | zone air sensor | 0.2 | 2026-02-13T20:49:00+00:00 | 2026-02-13T20:49:00+00:00 | ZB-T |
| 302edd4a1061096c | b05 | summer | zone sensor bias | zone air sensor | -1.0 | 2026-06-18T19:21:00+00:00 | 2026-06-18T19:21:00+00:00 | ZA-T |
| 3399425c484575ad | b04 | summer | zone sensor drift | zone air sensor | 0.03 | 2026-08-06T17:31:00+00:00 | 2026-08-06T21:02:00+00:00 | ZB-T |
| 39d7e9ea8f4faa6d | b00 | winter | zone sensor bias | zone air sensor | 0.5 | 2026-02-06T12:11:00+00:00 | 2026-02-06T12:11:00+00:00 | ZA-T |
| 47fc94dab64def54 | b00 | winter | supply sensor bias | supply air sensor | 1.0 | 2026-02-06T14:27:00+00:00 | 2026-02-06T14:27:00+00:00 | AHU-SAT |
| 48916733a65ae98f | b08 | shoulder | coil capacity loss | less cooling from the coil | 0.45 | 2026-03-04T12:07:00+00:00 | 2026-03-04T13:01:00+00:00 | ZA-DAT |
| 4a2d9b5795cd18ed | b13 | winter | zone sensor drift | zone air sensor | -0.08 | 2026-02-13T21:05:00+00:00 | 2026-02-13T22:17:00+00:00 | ZB-T |
| 57821d1039307e89 | b08 | shoulder | two faults | air flow restriction | 0.8 | 2026-03-03T18:00:00+00:00 | 2026-03-03T18:00:00+00:00 | ZB-T, AHU-FLOW, ZB-FLOW, ZB-DAMPER |
| 5f167c1f9644056a | b07 | summer | zone sensor bias | zone air sensor | -0.5 | 2026-07-14T19:42:00+00:00 | 2026-07-14T19:42:00+00:00 | ZA-T |
| 664735439f09b0f3 | b05 | summer | zone sensor drift | zone air sensor | -0.08 | 2026-06-18T16:51:00+00:00 | 2026-06-18T18:03:00+00:00 | ZB-T |
| 7e5b6932bb002c33 | b11 | shoulder | coil capacity loss | less cooling from the coil | 0.45 | 2026-11-25T20:37:00+00:00 | 2026-11-25T20:38:00+00:00 | ZB-T, AHU-SAT, ZA-DAT, ZB-DAT |
| 8f01d9496e637d6a | b04 | summer | two faults | less cooling from the coil | 0.65 | 2026-08-06T14:20:00+00:00 | 2026-08-06T15:14:00+00:00 | ZA-T, ZB-T, AHU-SAT, AHU-FLOW, ZB-FLOW, ZB-DAMPER, ZA-DAT, ZB-DAT |
| 8f01d9496e637d6a | b04 | summer | two faults | supply air sensor | -1.0 | 2026-08-06T20:04:00+00:00 | 2026-08-06T20:04:00+00:00 | AHU-SAT |
| 918a4b9e97cf4933 | b09 | shoulder | coil capacity loss | less cooling from the coil | 0.45 | 2026-10-12T21:27:00+00:00 | 2026-10-12T21:28:00+00:00 | ZB-T, AHU-SAT, ZA-DAT, ZB-DAT |
| 977d08bb4e424c86 | b01 | winter | zone sensor drift | zone air sensor | -0.08 | 2026-12-22T17:28:00+00:00 | 2026-12-22T18:33:00+00:00 | ZA-T |
| 97b629f4ce9320aa | b04 | summer | supply sensor bias | supply air sensor | 0.3 | 2026-08-06T18:40:00+00:00 | 2026-08-06T18:40:00+00:00 | AHU-SAT |
| addf725599457751 | b13 | winter | supply sensor bias | supply air sensor | 0.3 | 2026-02-13T21:25:00+00:00 | 2026-02-13T21:25:00+00:00 | AHU-SAT |
| b0b6cb077551cd4a | b09 | shoulder | two faults | zone air sensor | -0.03 | 2026-10-12T17:24:00+00:00 | 2026-10-12T21:15:00+00:00 | ZB-T |
| bf26055f457c0a4e | b07 | summer | two faults | zone air sensor | -0.2 | 2026-07-14T14:05:00+00:00 | 2026-07-14T14:05:00+00:00 | ZB-T |
| d8f38fea8ab1b523 | b05 | summer | sensor of the controller | zone air sensor | -0.3 | 2026-06-18T18:21:00+00:00 | 2026-06-18T18:21:00+00:00 | ZA-T |
| f7e13e724efbb5d4 | b00 | winter | two faults | zone air sensor | -0.03 | 2026-02-06T17:32:00+00:00 | 2026-02-06T21:06:00+00:00 | ZB-T |

## Unobservable faults (15)

| Day | Base day | Season | Kind | Cause | Size | Onset |
| --- | --- | --- | --- | --- | --- | --- |
| 0dfbbef89f9a19d5 | b05 | summer | coil capacity loss | less cooling from the coil | 0.85 | 2026-06-18T14:06:00+00:00 |
| 1dfbeafad70b807c | b09 | shoulder | stuck sensor | stuck sensor | 120 | 2026-10-12T16:58:00+00:00 |
| 2f6f0a746c17bf89 | b10 | shoulder | two faults | less cooling from the coil | 0.85 | 2026-05-01T19:09:00+00:00 |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | stuck sensor | 120 | 2026-04-06T16:52:00+00:00 |
| 5752bbeafb9975f0 | b07 | summer | coil capacity loss | less cooling from the coil | 0.65 | 2026-07-14T16:10:00+00:00 |
| 57821d1039307e89 | b08 | shoulder | two faults | less cooling from the coil | 0.85 | 2026-03-04T20:33:00+00:00 |
| 7035047c8d92c11f | b00 | winter | unobservable | less cooling from the coil | 0.45 | 2026-02-06T19:13:00+00:00 |
| 7a1268d19461b8d2 | b01 | winter | stuck sensor | stuck sensor | 120 | 2026-12-22T18:57:00+00:00 |
| 896eb45885f6f058 | b12 | shoulder | coil capacity loss | less cooling from the coil | 0.45 | 2026-04-06T17:29:00+00:00 |
| adaeeaad4d91d991 | b01 | winter | unobservable | less cooling from the coil | 0.85 | 2026-12-22T15:24:00+00:00 |
| b0b6cb077551cd4a | b09 | shoulder | two faults | less cooling from the coil | 0.65 | 2026-10-12T17:44:00+00:00 |
| bad0b844a5e78a62 | b10 | shoulder | coil capacity loss | less cooling from the coil | 0.65 | 2026-05-01T18:09:00+00:00 |
| bf26055f457c0a4e | b07 | summer | two faults | less cooling from the coil | 0.85 | 2026-07-14T14:11:00+00:00 |
| d7f7b6b2129c70d6 | b03 | winter | unobservable | less cooling from the coil | 0.85 | 2026-01-23T14:45:00+00:00 |
| daf3ab73a81c6dfb | b02 | winter | unobservable | less cooling from the coil | 0.65 | 2026-02-03T13:06:00+00:00 |

## Wrong causes (1)

| Day | Base day | Season | Kind | True cause | Named | Alike | Event |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 947d99a0664677ba | b08 | shoulder | airflow restriction | air flow restriction | zone air sensor | air flow restriction | ZB-T/deviation/2026-03-04T13:45:00+00:00 |

## Causes named that no matched event supports (4)

| Day | Base day | Season | Kind | Named | Points |
| --- | --- | --- | --- | --- | --- |
| 1dfbeafad70b807c | b09 | shoulder | stuck sensor | stuck sensor | ZA-T |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | stuck sensor | ZA-T |
| 7a1268d19461b8d2 | b01 | winter | stuck sensor | stuck sensor | ZA-T |
| 947d99a0664677ba | b08 | shoulder | airflow restriction | zone air sensor | ZB-T |

## False alarms (169)

| Day | Base day | Season | Kind | Point | Event | Onset estimate | Arrived | Also on the twin |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 08fd6aba120f7773 | b12 | shoulder | controller deadband | ZB-T | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:45:01.500000+00:00 | yes |
| 08fd6aba120f7773 | b12 | shoulder | controller deadband | ZB-T | deviation | 2026-04-06T13:05:00+00:00 | 2026-04-06T13:28:02.400000+00:00 | yes |
| 08fd6aba120f7773 | b12 | shoulder | controller deadband | ZB-T | deviation | 2026-04-06T15:21:00+00:00 | 2026-04-06T15:44:03.800000+00:00 | yes |
| 08fd6aba120f7773 | b12 | shoulder | controller deadband | ZB-T | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:05.700000+00:00 | yes |
| 08fd6aba120f7773 | b12 | shoulder | controller deadband | ZB-DAMPER | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:04.100000+00:00 | yes |
| 08fd6aba120f7773 | b12 | shoulder | controller deadband | ZA-T | deviation | 2026-04-07T01:31:00+00:00 | 2026-04-07T01:59:03.700000+00:00 | yes |
| 08fd6aba120f7773 | b12 | shoulder | controller deadband | ZA-T | deviation | 2026-04-07T04:48:00+00:00 | 2026-04-07T05:11:02.300000+00:00 | yes |
| 0a97116771bcb0fe | b12 | shoulder | schedule shifted | ZB-T | deviation | 2026-04-06T11:17:00+00:00 | 2026-04-06T11:45:05.800000+00:00 | yes |
| 0a97116771bcb0fe | b12 | shoulder | schedule shifted | ZA-REHEAT | deviation | 2026-04-06T11:17:00+00:00 | 2026-04-06T11:45:03.200000+00:00 | no |
| 0a97116771bcb0fe | b12 | shoulder | schedule shifted | ZB-REHEAT | deviation | 2026-04-06T11:28:00+00:00 | 2026-04-06T11:56:02.100000+00:00 | no |
| 0a97116771bcb0fe | b12 | shoulder | schedule shifted | ZB-REHEAT | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:40:01.700000+00:00 | yes |
| 0a97116771bcb0fe | b12 | shoulder | schedule shifted | ZB-T | deviation | 2026-04-06T13:05:00+00:00 | 2026-04-06T13:28:02.400000+00:00 | yes |
| 0a97116771bcb0fe | b12 | shoulder | schedule shifted | ZB-T | deviation | 2026-04-06T15:21:00+00:00 | 2026-04-06T15:44:03.800000+00:00 | yes |
| 0a97116771bcb0fe | b12 | shoulder | schedule shifted | ZB-DAMPER | deviation | 2026-04-06T17:47:00+00:00 | 2026-04-06T18:15:06.500000+00:00 | yes |
| 0a97116771bcb0fe | b12 | shoulder | schedule shifted | ZA-REHEAT | deviation | 2026-04-06T17:47:00+00:00 | 2026-04-06T18:15:04.500000+00:00 | yes |
| 0a97116771bcb0fe | b12 | shoulder | schedule shifted | ZA-DAT | deviation | 2026-04-06T18:17:00+00:00 | 2026-04-06T18:45:04.100000+00:00 | yes |
| 0a97116771bcb0fe | b12 | shoulder | schedule shifted | ZB-T | deviation | 2026-04-06T18:44:00+00:00 | 2026-04-06T19:07:01.400000+00:00 | yes |
| 0a97116771bcb0fe | b12 | shoulder | schedule shifted | ZA-REHEAT | deviation | 2026-04-06T19:55:00+00:00 | 2026-04-06T20:18:07.300000+00:00 | yes |
| 0a97116771bcb0fe | b12 | shoulder | schedule shifted | ZA-DAT | deviation | 2026-04-06T21:17:00+00:00 | 2026-04-06T21:40:03.600000+00:00 | yes |
| 0a97116771bcb0fe | b12 | shoulder | schedule shifted | ZA-T | deviation | 2026-04-07T02:00:00+00:00 | 2026-04-07T02:28:06.500000+00:00 | yes |
| 173610b82637ad96 | b12 | shoulder | supply sensor bias | ZB-REHEAT | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:40:01.700000+00:00 | yes |
| 173610b82637ad96 | b12 | shoulder | supply sensor bias | ZB-T | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:45:01.500000+00:00 | yes |
| 173610b82637ad96 | b12 | shoulder | supply sensor bias | ZA-REHEAT | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:45:02.900000+00:00 | yes |
| 173610b82637ad96 | b12 | shoulder | supply sensor bias | ZB-T | deviation | 2026-04-06T13:05:00+00:00 | 2026-04-06T13:28:02.400000+00:00 | yes |
| 173610b82637ad96 | b12 | shoulder | supply sensor bias | ZB-T | deviation | 2026-04-06T15:21:00+00:00 | 2026-04-06T15:44:03.800000+00:00 | yes |
| 173610b82637ad96 | b12 | shoulder | supply sensor bias | ZB-T | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:05.700000+00:00 | yes |
| 173610b82637ad96 | b12 | shoulder | supply sensor bias | ZB-DAMPER | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:04.100000+00:00 | yes |
| 173610b82637ad96 | b12 | shoulder | supply sensor bias | ZA-REHEAT | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:01.400000+00:00 | yes |
| 173610b82637ad96 | b12 | shoulder | supply sensor bias | ZA-DAT | deviation | 2026-04-06T19:17:00+00:00 | 2026-04-06T19:45:05.900000+00:00 | yes |
| 173610b82637ad96 | b12 | shoulder | supply sensor bias | ZA-REHEAT | deviation | 2026-04-06T19:55:00+00:00 | 2026-04-06T20:18:07.300000+00:00 | yes |
| 173610b82637ad96 | b12 | shoulder | supply sensor bias | ZA-DAT | deviation | 2026-04-06T21:17:00+00:00 | 2026-04-06T21:40:03.600000+00:00 | yes |
| 173610b82637ad96 | b12 | shoulder | supply sensor bias | ZA-T | deviation | 2026-04-07T02:11:00+00:00 | 2026-04-07T02:39:06.300000+00:00 | yes |
| 173610b82637ad96 | b12 | shoulder | supply sensor bias | ZA-T | deviation | 2026-04-07T04:48:00+00:00 | 2026-04-07T05:11:02.300000+00:00 | yes |
| 1dfbeafad70b807c | b09 | shoulder | stuck sensor | ZA-T | still | 2026-10-12T16:55:00+00:00 | 2026-10-12T17:55:05.800000+00:00 | no |
| 2058f37f14264aad | b02 | winter | zone sensor bias | ZA-DAT | deviation | 2026-02-03T06:01:00+00:00 | 2026-02-03T06:24:01.900000+00:00 | yes |
| 2058f37f14264aad | b02 | winter | zone sensor bias | ZA-REHEAT | deviation | 2026-02-03T06:01:00+00:00 | 2026-02-03T06:24:03+00:00 | yes |
| 2058f37f14264aad | b02 | winter | zone sensor bias | ZA-DAT | deviation | 2026-02-03T08:03:00+00:00 | 2026-02-03T08:26:03.300000+00:00 | yes |
| 2058f37f14264aad | b02 | winter | zone sensor bias | ZA-REHEAT | deviation | 2026-02-03T11:51:00+00:00 | 2026-02-03T12:14:02+00:00 | yes |
| 2058f37f14264aad | b02 | winter | zone sensor bias | ZA-REHEAT | deviation | 2026-02-03T19:47:00+00:00 | 2026-02-03T20:15:07.200000+00:00 | yes |
| 2058f37f14264aad | b02 | winter | zone sensor bias | ZA-REHEAT | deviation | 2026-02-03T21:27:00+00:00 | 2026-02-03T21:50:06.900000+00:00 | yes |
| 2058f37f14264aad | b02 | winter | zone sensor bias | ZA-DAT | deviation | 2026-02-04T02:20:00+00:00 | 2026-02-04T02:48:07.700000+00:00 | yes |
| 2058f37f14264aad | b02 | winter | zone sensor bias | ZA-REHEAT | deviation | 2026-02-04T02:43:00+00:00 | 2026-02-04T03:11:05+00:00 | yes |
| 2058f37f14264aad | b02 | winter | zone sensor bias | ZA-REHEAT | deviation | 2026-02-04T04:28:00+00:00 | 2026-02-04T04:51:07.800000+00:00 | yes |
| 23790d9a3ff719c9 | b12 | shoulder | healthy twin | ZB-REHEAT | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:40:01.700000+00:00 | no twin |
| 23790d9a3ff719c9 | b12 | shoulder | healthy twin | ZB-T | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:45:01.500000+00:00 | no twin |
| 23790d9a3ff719c9 | b12 | shoulder | healthy twin | ZA-REHEAT | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:45:02.900000+00:00 | no twin |
| 23790d9a3ff719c9 | b12 | shoulder | healthy twin | ZB-T | deviation | 2026-04-06T13:05:00+00:00 | 2026-04-06T13:28:02.400000+00:00 | no twin |
| 23790d9a3ff719c9 | b12 | shoulder | healthy twin | ZB-T | deviation | 2026-04-06T15:21:00+00:00 | 2026-04-06T15:44:03.800000+00:00 | no twin |
| 23790d9a3ff719c9 | b12 | shoulder | healthy twin | ZB-T | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:05.700000+00:00 | no twin |
| 23790d9a3ff719c9 | b12 | shoulder | healthy twin | ZB-DAMPER | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:04.100000+00:00 | no twin |
| 23790d9a3ff719c9 | b12 | shoulder | healthy twin | ZA-REHEAT | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:01.400000+00:00 | no twin |
| 23790d9a3ff719c9 | b12 | shoulder | healthy twin | ZA-DAT | deviation | 2026-04-06T19:17:00+00:00 | 2026-04-06T19:45:05.900000+00:00 | no twin |
| 23790d9a3ff719c9 | b12 | shoulder | healthy twin | ZA-REHEAT | deviation | 2026-04-06T19:55:00+00:00 | 2026-04-06T20:18:07.300000+00:00 | no twin |
| 23790d9a3ff719c9 | b12 | shoulder | healthy twin | ZA-DAT | deviation | 2026-04-06T21:17:00+00:00 | 2026-04-06T21:40:03.600000+00:00 | no twin |
| 23790d9a3ff719c9 | b12 | shoulder | healthy twin | ZA-T | deviation | 2026-04-07T02:11:00+00:00 | 2026-04-07T02:39:06.300000+00:00 | no twin |
| 23790d9a3ff719c9 | b12 | shoulder | healthy twin | ZA-T | deviation | 2026-04-07T04:48:00+00:00 | 2026-04-07T05:11:02.300000+00:00 | no twin |
| 3347ff3bdc209eae | b00 | winter | healthy twin | ZA-DAT | deviation | 2026-02-06T06:01:00+00:00 | 2026-02-06T06:24:06+00:00 | no twin |
| 3878e6597b8f7ea1 | b02 | winter | stuck sensor | ZA-DAT | deviation | 2026-02-03T06:01:00+00:00 | 2026-02-03T06:24:01.900000+00:00 | yes |
| 3878e6597b8f7ea1 | b02 | winter | stuck sensor | ZA-REHEAT | deviation | 2026-02-03T06:01:00+00:00 | 2026-02-03T06:24:03+00:00 | yes |
| 3878e6597b8f7ea1 | b02 | winter | stuck sensor | ZA-DAT | deviation | 2026-02-03T08:03:00+00:00 | 2026-02-03T08:26:03.300000+00:00 | yes |
| 3878e6597b8f7ea1 | b02 | winter | stuck sensor | ZA-REHEAT | deviation | 2026-02-03T11:51:00+00:00 | 2026-02-03T12:14:02+00:00 | yes |
| 3878e6597b8f7ea1 | b02 | winter | stuck sensor | ZA-REHEAT | deviation | 2026-02-03T19:47:00+00:00 | 2026-02-03T20:15:07.200000+00:00 | yes |
| 3878e6597b8f7ea1 | b02 | winter | stuck sensor | ZA-REHEAT | deviation | 2026-02-03T21:27:00+00:00 | 2026-02-03T21:50:06.900000+00:00 | yes |
| 3878e6597b8f7ea1 | b02 | winter | stuck sensor | ZA-DAT | deviation | 2026-02-04T02:20:00+00:00 | 2026-02-04T02:48:07.700000+00:00 | yes |
| 3878e6597b8f7ea1 | b02 | winter | stuck sensor | ZA-REHEAT | deviation | 2026-02-04T02:43:00+00:00 | 2026-02-04T03:11:05+00:00 | yes |
| 3878e6597b8f7ea1 | b02 | winter | stuck sensor | ZA-REHEAT | deviation | 2026-02-04T04:28:00+00:00 | 2026-02-04T04:51:07.800000+00:00 | yes |
| 39d7e9ea8f4faa6d | b00 | winter | zone sensor bias | ZA-DAT | deviation | 2026-02-06T06:01:00+00:00 | 2026-02-06T06:24:06+00:00 | yes |
| 47fc94dab64def54 | b00 | winter | supply sensor bias | ZA-DAT | deviation | 2026-02-06T06:01:00+00:00 | 2026-02-06T06:24:06+00:00 | yes |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | ZB-REHEAT | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:40:01.700000+00:00 | yes |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | ZB-T | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:45:01.500000+00:00 | yes |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | ZA-REHEAT | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:45:02.900000+00:00 | yes |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | ZB-T | deviation | 2026-04-06T13:05:00+00:00 | 2026-04-06T13:28:02.400000+00:00 | yes |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | ZB-T | deviation | 2026-04-06T15:21:00+00:00 | 2026-04-06T15:44:03.800000+00:00 | yes |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | ZA-T | still | 2026-04-06T16:51:00+00:00 | 2026-04-06T17:51:08+00:00 | no |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | ZB-T | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:05.700000+00:00 | yes |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | ZB-DAMPER | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:04.100000+00:00 | yes |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | ZA-REHEAT | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:01.400000+00:00 | yes |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | ZA-DAT | deviation | 2026-04-06T19:17:00+00:00 | 2026-04-06T19:45:05.900000+00:00 | yes |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | ZA-REHEAT | deviation | 2026-04-06T19:55:00+00:00 | 2026-04-06T20:18:07.300000+00:00 | yes |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | ZA-DAT | deviation | 2026-04-06T21:17:00+00:00 | 2026-04-06T21:40:03.600000+00:00 | yes |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | ZA-T | deviation | 2026-04-07T02:11:00+00:00 | 2026-04-07T02:39:06.300000+00:00 | yes |
| 56ecb0edcba0ad9b | b12 | shoulder | stuck sensor | ZA-T | deviation | 2026-04-07T04:48:00+00:00 | 2026-04-07T05:11:02.300000+00:00 | yes |
| 579d532718a2aeb8 | b02 | winter | sensor of the controller | ZA-DAT | deviation | 2026-02-03T06:01:00+00:00 | 2026-02-03T06:24:01.900000+00:00 | yes |
| 579d532718a2aeb8 | b02 | winter | sensor of the controller | ZA-REHEAT | deviation | 2026-02-03T06:01:00+00:00 | 2026-02-03T06:24:03+00:00 | yes |
| 579d532718a2aeb8 | b02 | winter | sensor of the controller | ZA-DAT | deviation | 2026-02-03T08:03:00+00:00 | 2026-02-03T08:26:03.300000+00:00 | yes |
| 579d532718a2aeb8 | b02 | winter | sensor of the controller | ZA-REHEAT | deviation | 2026-02-03T11:51:00+00:00 | 2026-02-03T12:14:02+00:00 | yes |
| 579d532718a2aeb8 | b02 | winter | sensor of the controller | ZA-REHEAT | deviation | 2026-02-03T19:47:00+00:00 | 2026-02-03T20:15:07.200000+00:00 | yes |
| 579d532718a2aeb8 | b02 | winter | sensor of the controller | ZA-REHEAT | deviation | 2026-02-03T21:27:00+00:00 | 2026-02-03T21:50:06.900000+00:00 | yes |
| 579d532718a2aeb8 | b02 | winter | sensor of the controller | ZA-DAT | deviation | 2026-02-04T02:20:00+00:00 | 2026-02-04T02:48:07.700000+00:00 | yes |
| 579d532718a2aeb8 | b02 | winter | sensor of the controller | ZA-REHEAT | deviation | 2026-02-04T02:43:00+00:00 | 2026-02-04T03:11:05+00:00 | yes |
| 579d532718a2aeb8 | b02 | winter | sensor of the controller | ZA-REHEAT | deviation | 2026-02-04T04:28:00+00:00 | 2026-02-04T04:51:07.800000+00:00 | yes |
| 6628a3d9fc6f5a3a | b05 | summer | other occupancy | AHU-FLOW | deviation | 2026-06-18T06:01:00+00:00 | 2026-06-18T06:24:03.200000+00:00 | no |
| 6628a3d9fc6f5a3a | b05 | summer | other occupancy | ZB-FLOW | deviation | 2026-06-18T06:01:00+00:00 | 2026-06-18T06:24:05.500000+00:00 | no |
| 6628a3d9fc6f5a3a | b05 | summer | other occupancy | ZB-DAMPER | deviation | 2026-06-18T06:24:00+00:00 | 2026-06-18T06:47:02.400000+00:00 | no |
| 6628a3d9fc6f5a3a | b05 | summer | other occupancy | AHU-FLOW | deviation | 2026-06-18T23:22:00+00:00 | 2026-06-18T23:50:06.800000+00:00 | no |
| 6628a3d9fc6f5a3a | b05 | summer | other occupancy | ZB-FLOW | deviation | 2026-06-18T23:22:00+00:00 | 2026-06-18T23:50:07.600000+00:00 | no |
| 6628a3d9fc6f5a3a | b05 | summer | other occupancy | ZB-DAMPER | deviation | 2026-06-18T23:57:00+00:00 | 2026-06-19T00:25:06.400000+00:00 | no |
| 6628a3d9fc6f5a3a | b05 | summer | other occupancy | ZB-FLOW | deviation | 2026-06-19T00:52:00+00:00 | 2026-06-19T01:15:03.900000+00:00 | no |
| 6628a3d9fc6f5a3a | b05 | summer | other occupancy | AHU-FLOW | deviation | 2026-06-19T02:33:00+00:00 | 2026-06-19T02:56:04.600000+00:00 | no |
| 6628a3d9fc6f5a3a | b05 | summer | other occupancy | AHU-FLOW | deviation | 2026-06-19T04:35:00+00:00 | 2026-06-19T04:58:06.100000+00:00 | no |
| 6628a3d9fc6f5a3a | b05 | summer | other occupancy | ZB-FLOW | deviation | 2026-06-19T04:44:00+00:00 | 2026-06-19T05:07:06+00:00 | no |
| 6628a3d9fc6f5a3a | b05 | summer | other occupancy | AHU-FLOW | deviation | 2026-06-19T05:32:00+00:00 | 2026-06-19T05:55:04.100000+00:00 | no |
| 6628a3d9fc6f5a3a | b05 | summer | other occupancy | ZB-DAMPER | deviation | 2026-06-19T05:34:00+00:00 | 2026-06-19T05:57:05.600000+00:00 | no |
| 68cbac8e84b3634b | b00 | winter | zone sensor drift | ZA-DAT | deviation | 2026-02-06T06:01:00+00:00 | 2026-02-06T06:24:06+00:00 | yes |
| 7035047c8d92c11f | b00 | winter | unobservable | ZA-DAT | deviation | 2026-02-06T06:01:00+00:00 | 2026-02-06T06:24:06+00:00 | yes |
| 7a1268d19461b8d2 | b01 | winter | stuck sensor | ZA-T | still | 2026-12-22T18:55:00+00:00 | 2026-12-22T19:55:07.200000+00:00 | no |
| 896eb45885f6f058 | b12 | shoulder | coil capacity loss | ZB-REHEAT | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:40:01.700000+00:00 | yes |
| 896eb45885f6f058 | b12 | shoulder | coil capacity loss | ZB-T | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:45:01.500000+00:00 | yes |
| 896eb45885f6f058 | b12 | shoulder | coil capacity loss | ZA-REHEAT | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:45:02.900000+00:00 | yes |
| 896eb45885f6f058 | b12 | shoulder | coil capacity loss | ZB-T | deviation | 2026-04-06T13:05:00+00:00 | 2026-04-06T13:28:02.400000+00:00 | yes |
| 896eb45885f6f058 | b12 | shoulder | coil capacity loss | ZB-T | deviation | 2026-04-06T15:21:00+00:00 | 2026-04-06T15:44:03.800000+00:00 | yes |
| 896eb45885f6f058 | b12 | shoulder | coil capacity loss | ZB-T | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:05.700000+00:00 | yes |
| 896eb45885f6f058 | b12 | shoulder | coil capacity loss | ZB-DAMPER | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:04.100000+00:00 | yes |
| 896eb45885f6f058 | b12 | shoulder | coil capacity loss | ZA-REHEAT | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:01.400000+00:00 | yes |
| 896eb45885f6f058 | b12 | shoulder | coil capacity loss | ZA-DAT | deviation | 2026-04-06T19:17:00+00:00 | 2026-04-06T19:45:05.900000+00:00 | yes |
| 896eb45885f6f058 | b12 | shoulder | coil capacity loss | ZA-REHEAT | deviation | 2026-04-06T19:55:00+00:00 | 2026-04-06T20:18:07.300000+00:00 | yes |
| 896eb45885f6f058 | b12 | shoulder | coil capacity loss | ZA-DAT | deviation | 2026-04-06T21:17:00+00:00 | 2026-04-06T21:40:03.600000+00:00 | yes |
| 896eb45885f6f058 | b12 | shoulder | coil capacity loss | ZA-T | deviation | 2026-04-07T02:11:00+00:00 | 2026-04-07T02:39:06.300000+00:00 | yes |
| 896eb45885f6f058 | b12 | shoulder | coil capacity loss | ZA-T | deviation | 2026-04-07T04:48:00+00:00 | 2026-04-07T05:11:02.300000+00:00 | yes |
| adcfd3cca975d95a | b12 | shoulder | zone sensor drift | ZB-REHEAT | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:40:01.700000+00:00 | yes |
| adcfd3cca975d95a | b12 | shoulder | zone sensor drift | ZB-T | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:45:01.500000+00:00 | yes |
| adcfd3cca975d95a | b12 | shoulder | zone sensor drift | ZA-REHEAT | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:45:02.900000+00:00 | yes |
| adcfd3cca975d95a | b12 | shoulder | zone sensor drift | ZB-T | deviation | 2026-04-06T13:05:00+00:00 | 2026-04-06T13:28:02.400000+00:00 | yes |
| adcfd3cca975d95a | b12 | shoulder | zone sensor drift | ZB-T | deviation | 2026-04-06T15:21:00+00:00 | 2026-04-06T15:44:03.800000+00:00 | yes |
| adcfd3cca975d95a | b12 | shoulder | zone sensor drift | ZB-T | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:05.700000+00:00 | yes |
| adcfd3cca975d95a | b12 | shoulder | zone sensor drift | ZB-DAMPER | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:04.100000+00:00 | yes |
| adcfd3cca975d95a | b12 | shoulder | zone sensor drift | ZA-REHEAT | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:01.400000+00:00 | yes |
| adcfd3cca975d95a | b12 | shoulder | zone sensor drift | ZA-DAT | deviation | 2026-04-06T19:17:00+00:00 | 2026-04-06T19:45:05.900000+00:00 | yes |
| adcfd3cca975d95a | b12 | shoulder | zone sensor drift | ZA-REHEAT | deviation | 2026-04-06T19:55:00+00:00 | 2026-04-06T20:18:07.300000+00:00 | yes |
| adcfd3cca975d95a | b12 | shoulder | zone sensor drift | ZA-DAT | deviation | 2026-04-06T21:17:00+00:00 | 2026-04-06T21:40:03.600000+00:00 | yes |
| c72da2ad0187cfad | b12 | shoulder | zone sensor bias | ZB-REHEAT | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:40:01.700000+00:00 | yes |
| c72da2ad0187cfad | b12 | shoulder | zone sensor bias | ZB-T | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:45:01.500000+00:00 | yes |
| c72da2ad0187cfad | b12 | shoulder | zone sensor bias | ZA-REHEAT | deviation | 2026-04-06T12:17:00+00:00 | 2026-04-06T12:45:02.900000+00:00 | yes |
| c72da2ad0187cfad | b12 | shoulder | zone sensor bias | ZB-T | deviation | 2026-04-06T13:05:00+00:00 | 2026-04-06T13:28:02.400000+00:00 | yes |
| c72da2ad0187cfad | b12 | shoulder | zone sensor bias | ZB-T | deviation | 2026-04-06T15:21:00+00:00 | 2026-04-06T15:44:03.800000+00:00 | yes |
| c72da2ad0187cfad | b12 | shoulder | zone sensor bias | ZB-DAMPER | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:04.100000+00:00 | yes |
| c72da2ad0187cfad | b12 | shoulder | zone sensor bias | ZA-REHEAT | deviation | 2026-04-06T18:47:00+00:00 | 2026-04-06T19:15:01.400000+00:00 | yes |
| c72da2ad0187cfad | b12 | shoulder | zone sensor bias | ZA-DAT | deviation | 2026-04-06T19:17:00+00:00 | 2026-04-06T19:45:05.900000+00:00 | yes |
| c72da2ad0187cfad | b12 | shoulder | zone sensor bias | ZA-REHEAT | deviation | 2026-04-06T19:55:00+00:00 | 2026-04-06T20:18:07.300000+00:00 | yes |
| c72da2ad0187cfad | b12 | shoulder | zone sensor bias | ZA-DAT | deviation | 2026-04-06T21:17:00+00:00 | 2026-04-06T21:40:03.600000+00:00 | yes |
| c72da2ad0187cfad | b12 | shoulder | zone sensor bias | ZA-T | deviation | 2026-04-07T02:11:00+00:00 | 2026-04-07T02:39:06.300000+00:00 | yes |
| c72da2ad0187cfad | b12 | shoulder | zone sensor bias | ZA-T | deviation | 2026-04-07T04:48:00+00:00 | 2026-04-07T05:11:02.300000+00:00 | yes |
| ca4751c9ab580705 | b02 | winter | weather station dropout | ZA-DAT | deviation | 2026-02-03T06:01:00+00:00 | 2026-02-03T06:24:01.900000+00:00 | yes |
| ca4751c9ab580705 | b02 | winter | weather station dropout | ZA-REHEAT | deviation | 2026-02-03T06:01:00+00:00 | 2026-02-03T06:24:03+00:00 | yes |
| ca4751c9ab580705 | b02 | winter | weather station dropout | ZA-DAT | deviation | 2026-02-03T08:03:00+00:00 | 2026-02-03T08:26:03.300000+00:00 | yes |
| ca4751c9ab580705 | b02 | winter | weather station dropout | ZA-REHEAT | deviation | 2026-02-03T11:51:00+00:00 | 2026-02-03T12:14:02+00:00 | yes |
| ca4751c9ab580705 | b02 | winter | weather station dropout | ZA-REHEAT | deviation | 2026-02-03T19:47:00+00:00 | 2026-02-03T20:15:07.200000+00:00 | yes |
| ca4751c9ab580705 | b02 | winter | weather station dropout | ZA-REHEAT | deviation | 2026-02-03T21:27:00+00:00 | 2026-02-03T21:50:06.900000+00:00 | yes |
| ca4751c9ab580705 | b02 | winter | weather station dropout | ZA-DAT | deviation | 2026-02-04T02:20:00+00:00 | 2026-02-04T02:48:07.700000+00:00 | yes |
| ca4751c9ab580705 | b02 | winter | weather station dropout | ZA-REHEAT | deviation | 2026-02-04T02:43:00+00:00 | 2026-02-04T03:11:05+00:00 | yes |
| ca4751c9ab580705 | b02 | winter | weather station dropout | ZA-REHEAT | deviation | 2026-02-04T04:28:00+00:00 | 2026-02-04T04:51:07.800000+00:00 | yes |
| d42160589f087581 | b02 | winter | healthy twin | ZA-DAT | deviation | 2026-02-03T06:01:00+00:00 | 2026-02-03T06:24:01.900000+00:00 | no twin |
| d42160589f087581 | b02 | winter | healthy twin | ZA-REHEAT | deviation | 2026-02-03T06:01:00+00:00 | 2026-02-03T06:24:03+00:00 | no twin |
| d42160589f087581 | b02 | winter | healthy twin | ZA-DAT | deviation | 2026-02-03T08:03:00+00:00 | 2026-02-03T08:26:03.300000+00:00 | no twin |
| d42160589f087581 | b02 | winter | healthy twin | ZA-REHEAT | deviation | 2026-02-03T11:51:00+00:00 | 2026-02-03T12:14:02+00:00 | no twin |
| d42160589f087581 | b02 | winter | healthy twin | ZA-REHEAT | deviation | 2026-02-03T19:47:00+00:00 | 2026-02-03T20:15:07.200000+00:00 | no twin |
| d42160589f087581 | b02 | winter | healthy twin | ZA-REHEAT | deviation | 2026-02-03T21:27:00+00:00 | 2026-02-03T21:50:06.900000+00:00 | no twin |
| d42160589f087581 | b02 | winter | healthy twin | ZA-DAT | deviation | 2026-02-04T02:20:00+00:00 | 2026-02-04T02:48:07.700000+00:00 | no twin |
| d42160589f087581 | b02 | winter | healthy twin | ZA-REHEAT | deviation | 2026-02-04T02:43:00+00:00 | 2026-02-04T03:11:05+00:00 | no twin |
| d42160589f087581 | b02 | winter | healthy twin | ZA-REHEAT | deviation | 2026-02-04T04:28:00+00:00 | 2026-02-04T04:51:07.800000+00:00 | no twin |
| daf3ab73a81c6dfb | b02 | winter | unobservable | ZA-DAT | deviation | 2026-02-03T06:01:00+00:00 | 2026-02-03T06:24:01.900000+00:00 | yes |
| daf3ab73a81c6dfb | b02 | winter | unobservable | ZA-REHEAT | deviation | 2026-02-03T06:01:00+00:00 | 2026-02-03T06:24:03+00:00 | yes |
| daf3ab73a81c6dfb | b02 | winter | unobservable | ZA-DAT | deviation | 2026-02-03T08:03:00+00:00 | 2026-02-03T08:26:03.300000+00:00 | yes |
| daf3ab73a81c6dfb | b02 | winter | unobservable | ZA-REHEAT | deviation | 2026-02-03T11:51:00+00:00 | 2026-02-03T12:14:02+00:00 | yes |
| daf3ab73a81c6dfb | b02 | winter | unobservable | ZA-REHEAT | deviation | 2026-02-03T19:47:00+00:00 | 2026-02-03T20:15:07.200000+00:00 | yes |
| daf3ab73a81c6dfb | b02 | winter | unobservable | ZA-REHEAT | deviation | 2026-02-03T21:27:00+00:00 | 2026-02-03T21:50:06.900000+00:00 | yes |
| daf3ab73a81c6dfb | b02 | winter | unobservable | ZA-DAT | deviation | 2026-02-04T02:20:00+00:00 | 2026-02-04T02:48:07.700000+00:00 | yes |
| daf3ab73a81c6dfb | b02 | winter | unobservable | ZA-REHEAT | deviation | 2026-02-04T02:43:00+00:00 | 2026-02-04T03:11:05+00:00 | yes |
| daf3ab73a81c6dfb | b02 | winter | unobservable | ZA-REHEAT | deviation | 2026-02-04T04:28:00+00:00 | 2026-02-04T04:51:07.800000+00:00 | yes |

## Online check

36 times cut on 12 days: 34 events said by the cut, compared between the whole recording, the recording cut there, and the recording with every later value replaced by nonsense. **0 differences.**

## Limits learned from the reference days

One set for all seasons; the detector separates them by mode of operation and outdoor temperature. 4 steady modes:

1. `ahu.cooling_supply_setpoint_c=13, zone_a.cooling_setpoint_c=24, zone_a.heating_setpoint_c=21, zone_b.cooling_setpoint_c=23.5, zone_b.heating_setpoint_c=21, zone_b_vav_reheat.min_flow_fraction=0.35`
2. `ahu.cooling_supply_setpoint_c=13, zone_a.cooling_setpoint_c=28, zone_a.heating_setpoint_c=16, zone_b.cooling_setpoint_c=28, zone_b.heating_setpoint_c=16, zone_b_vav_reheat.min_flow_fraction=0.3`
3. `ahu.cooling_supply_setpoint_c=14.5, zone_a.cooling_setpoint_c=24, zone_a.heating_setpoint_c=21, zone_b.cooling_setpoint_c=23.5, zone_b.heating_setpoint_c=21, zone_b_vav_reheat.min_flow_fraction=0.35`
4. `ahu.cooling_supply_setpoint_c=14.5, zone_a.cooling_setpoint_c=28, zone_a.heating_setpoint_c=16, zone_b.cooling_setpoint_c=28, zone_b.heating_setpoint_c=16, zone_b_vav_reheat.min_flow_fraction=0.3`
