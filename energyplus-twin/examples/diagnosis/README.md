# Testing fault detection on made days

Everything here is synthetic. [`scenarios.py`](scenarios.py) makes the days, [`evaluate.py`](evaluate.py) lets [`detect.py`](../../twin_server/detect.py) read them and compares its answers with the labels. Results: [made faults](RESULTS.md), [smaller and unknown faults](RESULTS_HARD.md).

```
python energyplus-twin/examples/diagnosis/evaluate.py --write energyplus-twin/examples/diagnosis/RESULTS.md
python energyplus-twin/examples/diagnosis/evaluate.py --hard --write energyplus-twin/examples/diagnosis/RESULTS_HARD.md
```

Both need EnergyPlus 26.1 (`ENERGYPLUS_DIR`).

## What is said when

- **Events are online.** An event at a minute uses nothing later. `alarm_at` is when the last reading it needed had arrived. `end`, `largest` and `closed` follow an event until it is closed.
- **A stretch ends** at a minute without a reading or a simulated value, with a mode or weather that the reference days did not have, in a case that too few of them had, or with a withheld forecast, and at a jump in the time. The mean of 15 minutes, the count of minutes outside, the onset and an open event never reach across it. An open event is closed with `not judged from ...`. A mean needs 10 readings of its stretch and an alarm 15 minutes of such means outside the limit, so it takes at least 24 minutes without a break.
- **A correction counts as a new reading.** Events never change because of later minutes, but if a reading of an earlier minute is corrected and the day is judged again, an event can appear, move or go away.
- The check for a sensor that stands still tolerates fewer than 15 missing readings in a row and starts again after more, or after a jump in the time. The check for a slow clock tolerates missing readings and does not reach across a jump in the time. It compares the difference with and without a shift on the same readings, so a shift cannot win by leaving out the worst ones. Both checks use only minutes that are judged.
- **`receipt_assumed: true`** marks an event for which the arrival of at least one reading was assumed and not recorded. Its `alarm_at` is then no recorded time.
- **The diagnosis is retrospective.** `retrospective_diagnosis` reads the whole day. Each entry names `event_ids`, `points`, `evidence` and `decided_at`.

## How an answer is judged

A label names the affected points, the onset and what is observable. An event *fits* a fault if all its points are affected the minute it shows is not before the onset, and a deviation was not outside its limit before the onset. Events and faults are matched one to one.

| Case | Counted as |
| --- | --- |
| Early: an event before the onset | False alarm, also if the point is the right one |
| Unrelated: an event of a point that the fault can not move | False alarm |
| Late: an event long after the onset | Detection; the delay shows how late. There is no deadline |
| Several events that fit one fault | One detection, by the first to arrive. The others are neither detections nor false alarms |
| Overlapping faults | Each needs an event of its own; one event is never counted for two |
| Unobservable: no recorded value shows the fault | Not counted as missed or noticed. Any event is a false alarm |
| Right cause | A diagnosis that names the event matched to the fault, and its point, gives that cause, and no other cause is named that day |
| Cause named without such a link | A false diagnosis, whatever the cause is called |

Two kinds of delay are reported. The online detection delay runs to `alarm_at` of the matched event. It is given twice: from the start of the fault, which is what an operator waits, and from the minute in which the true values had visibly moved. The diagnosis time runs to `decided_at`, the end of the day.

## What the detector is given

`look()` in `evaluate.py` gets the path of one recording and its date. The name of a recording is drawn at random. Labels are written to another folder and opened after all answers are written. This is a rule of the code and not a wall: both folders belong to the same process.

The variants of one date and seed share weather and noise. An interval is given only with at least 12 independent base days.
