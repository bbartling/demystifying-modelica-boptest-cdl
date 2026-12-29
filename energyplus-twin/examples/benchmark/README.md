# A blind benchmark of the fault detector

Everything here is synthetic. One program makes the days, another lets [`detect.py`](../../twin_server/detect.py) read them without knowing what was done, and a third compares the answers with the labels.

```
python energyplus-twin/examples/benchmark/generate.py --help
python energyplus-twin/examples/benchmark/run_detector.py FOLDER --out RUN
python energyplus-twin/examples/benchmark/grade.py FOLDER --out RUN --write REPORT.md
```

The first two need EnergyPlus 26.1 (`ENERGYPLUS_DIR`). A folder holds one split and its reference days. For the days that may be looked at, make it with `generate.py FOLDER --split development` and give both other programs `--split development`.

## The folder

| Path | Read by |
| --- | --- |
| `recordings/<name>.jsonl`, `index.json` | the detector and the grader |
| `sealed/labels.json`, `sealed/manifest.json` | the grader only, after the hashes in `index.json` fit |

## What is fixed before a graded day is looked at

`run_detector.py` learns the limits from the reference days and writes `frozen.json` with them and with the hashes of `detect.py`, `forecast.py`, `telemetry.py`, `airside.py`, itself, the made-sensor program, the model, the EnergyPlus build, the git revision and the time. One set of limits serves all seasons; the detector separates them by what the model controls at that minute (a room or the supply air held at a setpoint, or floating), and does not judge a case that fewer than five of the healthy days had, or not in such weather. The supply air that the coil holds at its setpoint is judged in any weather that the mode of operation had. With other hashes it runs nothing. Each forecast is stored, so an interrupted run goes on where it stopped.

`answers.json` holds for each day an event ledger (point, estimated onset, cutoff of the forecast, alarm minute, when every needed reading had arrived, and the other points that had an alarm by then) and, apart from it, the diagnosis made at the end of the day with its `decided_at`.

## Online check

For 12 days and three times t on each, the recording is cut by arrival at t, and written again with every later value replaced by nonsense. Every event with `alarm_at` up to t must be the same in the whole, the cut and the nonsense recording (id, point, kind, direction, limit, onset, alarm and arrival; `end` and `largest` follow an open event). Differences are listed in the report.

## How an answer is judged

The matching is that of [the diagnosis test](../diagnosis/README.md): an event fits a fault if all its points are affected and it is not before the onset; events and faults are matched one to one; there is no deadline for a late event.

| Case | Counted as |
| --- | --- |
| Event before the onset, or a deviation that was outside its limit before it, or of a point the fault can not move | False alarm |
| Unobservable fault | Listed by itself; any event is a false alarm. Recall is also given with these counted as missed. A cause counts as named for it if it is its own cause or is drawn from a point that it moves, and days that have an observable fault as well are given apart |
| Cause named that no matched event of its fault supports | Unsupported; lowers the precision of named causes |
| No cause named where several look the same (`alike`) or none is known | Right abstention |
| No cause named where one could be known | Abstained |
| Matched event that the healthy twin of the day raises too (same point, kind and direction, overlapping periods) | Recall is given with and without it |

A healthy day is eligible for false alarms if at least one of its minutes was judged. Nuisance days (no fault, but something that could look like one) are counted apart. The delay runs from the first observable minute, or the first minute of the day if the fault showed before it, to the arrival of the alarm. Labels as `generate.py` writes them are read ([GENERATOR.md](GENERATOR.md)); of `causes_not_told_apart`, the other true causes of the day and `no fault` do not make a fault unknowable. Every share has its numerator, denominator and number of base days; the variants of one base day share weather and noise, so the 95 % intervals are drawn over whole base days (2000 draws, fixed seed) and only given with at least 12 of them.

## The two sets

[The first set](RESULTS_FIRST.md) was judged by the rules of that time. They were rewritten after it was opened, so it says nothing about the present ones.

[The second set](RESULTS.md) was **drawn from a new secret seed after the rules were frozen, and graded once.** Its days were never seen, but they come from the same generator: the same building, and the same kinds of fault as the [first set](RESULTS_FIRST.md), from which the rules were improved. It is no test of another building or of another kind of fault. Compared with the first set: 52 of 69 observable faults noticed instead of 40, 32 of the 69 with the right cause instead of 7 (33 causes were named in all), 1 false alarm on 14 healthy days instead of 23. Of 160 events 52 were the first one of a fault, 89 were further events of the same faults and 19 were false alarms, so the 73 % precision of events is not the share of messages that tell something new. Afterwards the judge was made stricter: a deviation that began before the fault no longer counts for it. The same answers were scored again and every number stayed the same. The report was then made plainer about further events and unobservable faults, again with the same answers. The price is that 73 % of the point-hours are judged instead of 94 %, and in winter only 8 of 19 faults are noticed.

The code changed after the test, so the numbers belong to the revision that `RESULTS.md` names. In `detect.py` one rule changed: a sensor counts as standing still only without 15 or more missing readings in between. In `forecast.py` it is decided differently which command is in force after a refused one. The changed `detect.py` was run on the stored days of the second set and gave the same events and causes on all 112. The forecasts were not made again, also not after a later change of what a corrected reading does to the next forecasts. So the numbers say nothing about forecasts of the present code.
