# One-minute forecasts and deviations

The server can replay a recording of a building minute by minute. At each minute it predicts what every sensor will show 60 seconds later, stores that, and only then reads the sensor. This page says what such a forecast is, what it is not, and how good it was on made data.

**Nothing here has been compared with a real building.** All recordings in this repository are synthetic. The server only reads recordings. It writes to no building system.

For a building that sends its readings while the server runs, see [Live predictions](LIVE.md). How good the predictions are from one minute to four hours, and where they are not better than the last reading, is in [ACCURACY.md](examples/forecast/ACCURACY.md). The numbers further down on this page were made with the earlier correction (`"correction": "recent"`).

## Try it

```powershell
python energyplus-twin/examples/forecast/synthetic.py trace.jsonl
```

Import and publish [`two_zone.idf`](examples/two_zone/two_zone.idf), open the **Forecast** tab of the viewer, choose the file and press Start. Programs use `POST /api/traces` and `POST /api/forecasts`; `/docs` has the bodies, and the command line has the same calls as `trace-add` and `forecast-start`.

## A recording

The first line describes the recording, every other line is one reading (`twin-telemetry/v1`, [`telemetry.py`](twin_server/telemetry.py)).

```json
{"format": "twin-telemetry/v1", "origin": "synthetic", "tz": "America/Chicago", "points": [{"point": "ZA-T", "kind": "observation", "twin": "zone_a.temp_c", "unit": "degF"}]}
{"point": "ZA-T", "event": "2026-07-15T06:00:00+00:00", "receipt": "2026-07-15T06:00:04+00:00", "value": 71.3}
```

| Field | Meaning |
| --- | --- |
| `kind` | `observation`, `command` (what was asked for), `feedback` (what a device reports about itself) or `forecast` (weather) |
| `twin` | The point of the model it stands for. It is never guessed from the name. A missing, doubtful or unavailable match is reported and not used |
| `event`, `receipt` | When it was true, and when it arrived. Only `receipt` decides whether a forecast may know it |
| `expires_s` | On a command point, in the first line: how long a command holds |
| `quality`, `revision` | A bad reading is not used. A higher revision replaces an earlier one from the moment it arrives |

Units are converted. `occupied` in the first line (`from`, `to`, `days`) only splits the scores into periods. Repeated, late and unordered rows are allowed, and the answer counts what was left out and why. A file and rows in memory give the same result. A connection to a building system belongs outside the server and writes this format.

### A reading without `receipt`

It is taken to have arrived at its event time. That is an assumption: a reading that was filled in hours later looks the same.

- Every input that uses such a reading says `receipt_assumed`.
- The plan and the result give `availability`: `recorded`, or `assumed for N of M readings`, with a count for each point in `assumed_receipts`.
- If `N` is not zero, "causal" holds only if those readings really had arrived by then. `claim_condition` says so.

### Commands

- An accepted command keeps its own point, times, revision and value. It is used while its age, counted from its own event time, is at most `expires_s`. At exactly `expires_s` it still holds.
- A refused command changes nothing, and it does not make the accepted one last longer. A release, a correction or a valid command from before it still counts, also when it arrives later: in force is the newest command by its own time that was not refused.
- A reading that is corrected or withdrawn after it was used is taken out of the correction, which is computed again from that reading on. This changes the next forecasts and none that was issued. If no good reading is left there is no correction, and `no_correction` in the record says why. The band of a minute comes from the versions of the readings that had arrived when it was issued. This is only as true as the arrival times in the recording. A reading that could not be used at first and is corrected only after a newer one was used does not enter the correction. `measured` shows the version that counts now, so it can differ from what was known then.
- A later revision replaces the accepted command and keeps its event time. A revision marked bad withdraws it.
- A release (a command with no value) always counts.
- Only values that depend on each other are refused together: the heating and cooling setpoint of one terminal, or all commands of the bundled house.
- Each stored step keeps `requested`, `accepted`, `used` and `applied` apart.

## One step

1. At time *t*, take the readings that had **arrived** by *t*.
2. Choose weather and commands from them. Each keeps its point, time, age and the rule that chose it.
3. EnergyPlus simulates one minute.
4. Add the usual recent difference between sensor and model, and store the result with the hash of the step before.
5. Go to *t* + 60 s.

| Weather | Answer is called | Why |
| --- | --- | --- |
| `persistence` | Forecast | The last measured weather stays for one minute |
| `forecast` | Forecast | A weather forecast that had arrived by *t* |
| `retrospective` | Hindsight | Weather measured during the predicted minute |
| `weather_file` | Assumed weather | A weather file holds later hours, so this is a simulation |

EnergyPlus has no actuator for air pressure, sky temperature, ground temperature or rain. For a forecast these come from a made weather file that has the same values in every hour, so nothing of the future comes in through them. Temperature, humidity, sun and wind that EnergyPlus really used are read back and stored as `weather_used`.

Tests change later measurements, later weather and later commands, and every earlier step stays identical, with the same hash. A changed command does change what follows. See `CausalTests` and `EngineTests` in [`test_forecast.py`](../tests/test_forecast.py).

**Starting, stopping and continuing.** The forecast, its first attempt and the `Idempotency-Key` are stored together. The same key with the same request always leads to the same forecast, also after a lost answer, a full queue or a restart. The same key with another request is refused with 409. Only one attempt can work on a forecast. `resume` answers 409 while the one before is still stopping. Minutes of an earlier format are not continued.

**Counts.** `lead_in`, `issued` and `withheld` add up to `steps`. `coverage` is issued / (issued + withheld). A withheld minute is not scored.

**After a stop** the stored minutes are simulated again with their stored inputs. A repeated value may differ by 0.1 % or by 0.001 of its unit, whichever is more; this was decided before it was measured. It was exactly the same so far. If it is not, the forecast fails and says so. Stored steps are never changed. Steps stored by an earlier version do not say where each command came from, so such a forecast can not be continued and must be started again.

**Storage.** One day of the two-zone model takes a few megabytes. New recordings and forecasts are refused once they fill 2 GB.

## How good was it?

[RESULTS.md](examples/forecast/RESULTS.md) has four made days with every point. The building that was measured has 40 % more leakage and 25 % more load than the model that forecasts. Root of the mean squared error of the two zone temperatures, in K:

| Hours | Forecast | Last reading | Mean of five readings |
| --- | --- | --- | --- |
| Quiet, unoccupied | 0.052 to 0.061 | 0.071 to 0.078 | 0.058 to 0.062 |
| Half an hour after a change | 0.093 to 0.234 | 0.100 to 0.435 | 0.106 to 0.805 |

- The noise of the sensors alone is 0.05 K. In quiet hours most of the gain comes from averaging noise, and for zone B in summer a plain mean of five readings was slightly better than the forecast.
- The physics helps after a change of setpoint.
- In the minute in which a reheat coil starts, its outlet temperature was wrong by up to 78 K and its power by up to 2.7 kW. The example terminal has no limit for this temperature, and the two coils switch off a minute apart. [REHEAT.md](examples/forecast/REHEAT.md) shows each minute.
- EnergyPlus alone, without the correction, had an error of up to 1.1 K at night, by the same measure as the table. In summer and mild weather it was slightly better alone for the supply air of the air handler and of zone B, and in winter much worse.

The days ran much faster than the clock. How the server behaves over weeks is not known.

## Side by side, zone by zone

**Side by side** in the viewer draws a building four times with one camera and one clock: sensor, EnergyPlus alone, prediction, and sensor minus prediction. The first three share one scale. The fourth has zero in the middle, red for warmer than predicted and blue for colder. A difference of 1 K is 1.8 °F, without the 32. A click on a zone, in a view or in the table, shows its course. The page names its mode: replay, live or simulation only. A saved comparison opens without a server and can only be read.

`GET /api/forecasts/{id}/zones` has the same numbers, `/api/live/zones` those of the live twin and `/api/runs/{id}/zones` those of a plain run, which has no sensors. Every reading has a state:

| State | Meaning | Counts in the score |
| --- | --- | --- |
| `ok` | A reading of this minute | yes |
| `stale` | No good reading in this minute. The last one is shown with its age when it is at most 30 minutes old (`TWIN_OLD_READING_MINUTES` can shorten that). Only for the eye: no score, prediction or command uses it | no |
| `imputed` | The source filled it in | no |
| `bad` | The source refused it | no |
| `out_of_range` | Outside the optional `range: [low, high]` of the point in the header | no |
| `missing` | No reading | no |
| `unmapped` | The zone has no sensor in this recording | no |
| `unavailable` | The model has no value for it | no |

Scores are given for each zone and mode with their coverage, the average difference and the RMSE. Every minute is either scored or counted in `not_scored` under its reason, and `policy` has the rule in words: a reading belongs to the minute in which it was made and is compared with the prediction for its end. Replay, live score, trend and this view use the same rule. The sign is measured minus predicted, which is the reverse of `metrics` above; `sign` says so. A reading that came later never changes the prediction made before it. With `?zone=` the answer also has the commands of that zone and what its equipment did, apart from each other. A difference alone does not say that a device is broken.

To try it with many zones: `examples/buildings/make.py` makes a building and `examples/buildings/record.py` a recording with bad sensors on purpose.

## Finding a deviation, and naming its cause

[`detect.py`](twin_server/detect.py) keeps these apart. It is a library without a route of the server so far.

- **Finding** compares a sensor with EnergyPlus alone, because the corrected forecast follows a faulty sensor. The limits come from at least two days that somebody checked and found healthy, better from five or more in each kind of weather. They are apart for what the model controls at that minute, because it errs by little where a setpoint is held and by much where a temperature floats. A limit is the range in which every healthy day stayed, and room beyond it for the next day. A sudden change of a temperature, the supply air against the air at the terminals, and the air flow for the opening of a damper have limits of their own. A mode of operation or an outdoor temperature that those days did not have is not judged, nor a case that fewer than five of them had (all of them, if there are fewer).
- **Naming** needs a second witness. Warm supply air is a matter of the coil only if the sensors at the terminals see it as well. Without one, the answer lists what is possible and what to measure.
- **An alarm needs 24 minutes without a gap**: ten for the first mean, then 15 in a row outside the limit. A minute without a reading, with a withheld forecast, in an unknown mode or after a jump in time ends the stretch, and counting starts again. A fault in data with many gaps is therefore found late or not at all.
- `alarm_at` is the time at which all readings up to the alarm had arrived, so a late reading makes an alarm later. An event that was reported does not change when later minutes arrive; only its end does.
- Naming (`retrospective_diagnosis`) reads the whole day. It is a review and no alarm. Its delay is counted to the end of the day.
- `usable()` marks the minutes that may be used to fit a model: none from three hours before a deviation until the end of that day.

[The test](examples/diagnosis/RESULTS.md) uses days with made faults. Faults of the plant change the simulated building, faults of a sensor change only the recording. The labels are in a separate file that is opened after the answers are written. The first rules were developed on other days. The days were judged again after two reviews. The first found that late readings had not made the alarms later. The second found that a mean could reach across a gap and that an alarm could be counted for a fault it had nothing to do with. What changed with the second:

| Number | At first | After the reviews | Rewritten rules |
| --- | --- | --- | --- |
| Right cause and no other, large faults | 21 of 21 | 19 of 21 | 16 of 21, no cause for the other five |
| Smaller faults noticed | 13 of 13 | 13 of 13 | 10 of 13 |
| Judged share, large and smaller faults | not said | 75 % and 81 % | 55 % and 60 % |
| Base days that are independent | not said | 3, and 1 for the smaller faults | the same |
| Intervals of confidence | given | withdrawn, because days of one seed share weather and noise | the same |

**With few healthy days the rewritten rules do worse.** These days have only five reference days, all in July, and a case needs five healthy days before it has a limit. The blind test below had 17. Give the detector many healthy days in several kinds of weather, or expect it to stay silent. Three base days are too few for a rate.

**Blind tests.** A generator written apart from the rules, by an AI assistant that had not been given them, makes 112 days from 14 independent base days in winter, summer and the time between. On the [first set](examples/benchmark/RESULTS_FIRST.md) the rules of that time noticed 40 of 69 observable faults, named 7 causes rightly and gave 23 false alarms on 14 healthy days. They were rewritten, and a [second set](examples/benchmark/RESULTS.md) was drawn after they were frozen: 52 of 69 noticed (75 %, 95 % interval 61 to 88 %), 32 causes right and 1 wrong, 1 false alarm on 14 healthy days and 13 on 20 days with something unusual but no fault. Drifts, restrictions of the air flow and winter days are still weak. All of this is one made building; take it as a comparison of two sets of rules and not as a promise.

These limits matter:

- The made faults of the first table are large. With [smaller ones](examples/diagnosis/RESULTS_HARD.md) three of 13 went unnoticed and one got a wrong cause. A coil that had lost 15 % of its capacity can not be noticed, because the measured values stayed as they were.
- A sensor fault there changes only what is recorded. In a real terminal the controller often uses the same sensor. Then it cools or heats the zone wrongly while the reading looks right. No rule names that.
- On hot and cool days outside the weather of the reference days, only a part of the minutes is judged. Quiet does not mean healthy there.

A new fit is always a candidate. It is checked, compared, published and taken back by a person, as in [PHYSICS.md](PHYSICS.md). Nothing in this server fits or publishes by itself.

## Air side

`GET /api/runs/{id}/airside` ([`airside.py`](twin_server/airside.py)) puts the two sides of every coil next to each other for a finished or running simulation:

- Heat given to the air = dry-air mass flow × difference of moist-air enthalpy, per kg of dry air, with the formula of EnergyPlus. Sensible heat is given separately.
- The fan sits after the coils, and its heat is part of the supply temperature.
- Below 0.02 kg/s nothing is judged. A balance closes within 15 W or 3 %.
- States of a terminal: smallest flow, damper fully open, no air, reheat of air that was cooled before, cooling and reheat at the same time, very warm supply air.

A closed balance shows that the numbers of one simulation fit together. It is no evidence about a building.
