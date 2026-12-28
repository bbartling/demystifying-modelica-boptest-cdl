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
| Unobservable fault | Listed by itself; any event is a false alarm. Recall is also given with these counted as missed |
| Cause named that no matched event of its fault supports | Unsupported; lowers the precision of named causes |
| No cause named where several look the same (`alike`) or none is known | Right abstention |
| No cause named where one could be known | Abstained |
| Matched event that the healthy twin of the day raises too (same point, kind and direction, overlapping periods) | Recall is given with and without it |

A healthy day is eligible for false alarms if at least one of its minutes was judged. Nuisance days (no fault, but something that could look like one) are counted apart. The delay runs from the first observable minute, or the first minute of the day if the fault showed before it, to the arrival of the alarm. Labels as `generate.py` writes them are read ([GENERATOR.md](GENERATOR.md)); of `causes_not_told_apart`, the other true causes of the day and `no fault` do not make a fault unknowable. Every share has its numerator, denominator and number of base days; the variants of one base day share weather and noise, so the 95 % intervals are drawn over whole base days (2000 draws, fixed seed) and only given with at least 12 of them.
