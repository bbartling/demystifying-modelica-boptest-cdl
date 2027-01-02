# Live predictions

The twin server follows a building and says every step what its sensors will show one step later. A step is one minute here unless it says otherwise, and [ten minutes](#how-the-model-warms-up-and-its-time-step) from a building file. Code: [`live.py`](twin_server/live.py). The method is that of a [replayed forecast](FORECAST.md); here the readings arrive while it runs. Nothing is sent to the building.

~~~bash
curl -X POST http://127.0.0.1:5010/api/live/start -H 'Content-Type: application/json' -d '{"by": "your name"}'
curl -X POST http://127.0.0.1:5010/api/live/readings -H 'Content-Type: application/json' \
  -d '{"readings": [{"point": "zone_temp", "value": 20.4, "event": "2026-01-12T15:00:05Z"}, {"point": "outdoor_temp", "value": -3.1, "event": "2026-01-12T15:00:05Z"}]}'
curl http://127.0.0.1:5010/api/live
~~~

Without a `header`, the points are `zone_temp`, `outdoor_temp` and the commands of the little house. Another building sends its own list, as in the [first line of a trace](FORECAST.md). The [edge service](edge/README.md) sends these readings by itself once `twin_url` is set. The outdoor temperature always comes from that side: this server asks no weather service.

**Weather beside the temperature.** A list of points can also name `weather.relative_humidity_pct`, `weather.direct_w_m2`, `weather.diffuse_w_m2`, `weather.wind_speed_m_s` and `weather.wind_direction_deg`. Where nobody sends one, EnergyPlus gets a **constant, not the weather file**: 50 % humidity, no sun, 3 m/s from north. `last.weather` in `GET /api/live` says so: an entry with a `point` was sent, one without is assumed. `"optional": true` lets predictions go on with that constant when such a point is silent. The outdoor temperature is never optional.

**What came from a weather service** says `"source": "web"` in the reading. It counts for an hour, because such a service has a new value only every 15 minutes. A sensor has `weather_max_age_s`, 15 minutes by default, and never more because of the web.

**Delivered is not taken.** The answer to `readings` counts `new`, `duplicates`, `refused`, `marked` and `unknown`, and names the `session` and the `taken_points`. A `202` alone proves none of them.

**One session at a time.** Each start answers with its own `session`, also when somebody else starts right after it, and `GET /api/live` names it with its `origin`. `"replaces": ""` starts only when nothing runs, and `"replaces": "<session>"` only in place of that one. A stop or readings that name a `session` count for that one alone. With `"exclusive": true` readings without the right session are refused. Otherwise the answer is `409` and nothing changes. Made readings use all of this and `"origin": "synthetic"`, so they never mix with those of a building. Without these fields everything works as before.

## How the model warms up, and its time step

A building has history: heat in walls and floors, and equipment that ran before. The model learns it from the readings, not from a yearly run.

1. **Before the first prediction** EnergyPlus starts up to 48 hours back in time and repeats the stored readings as fast as it can: the real outdoor temperature, and what the thermostat asked for. This takes seconds for a small house and a minute or two for a larger building.
2. **Until 12 hours are simulated** the state is `warming`. Values are shown and are in no score.
3. **From then on** it takes one step at a time beside the building. Once a day it starts again and repeats the last 48 hours, so nothing drifts and no year is ever simulated here.
4. **All the time** the correction learns from the newest readings how far the model is off, and how much of a simulated change to believe. It changes no physics and no calibration.

| | Time step | Why |
| --- | --- | --- |
| Thermostat and relays on the edge | 1 minute, and at once after an order | They never wait for EnergyPlus |
| Readings that are sent | 1 minute | |
| EnergyPlus beside a building | **10 minutes** from a building file, 1 to 30 | One step has to be computed before it is over |
| A year on the server | **hourly** on the page, 15 minutes for a calibration | A year has 35,040 steps of 15 minutes; see [CALIBRATION.md](CALIBRATION.md) |

`step_minutes` comes from the start, or else from the header of the link, which the building file writes (`GET /api/pages/building-file?step_minutes=10`), or else it is 1. Predictions with another step have a `setup` and a score of their own, and the stored readings stay. A model with walls in finite differences or with moisture gets 3 minutes at most, because EnergyPlus needs that.

Within ten minutes a relay goes on and off. The edge service therefore sends the **setpoints** with a longer step, and EnergyPlus works out the mean by its own thermostat. With one minute it sends the calls. In both cases `unit_enable` is 0 when the equipment does not follow a call.

A prediction with a longer step is stored at least one minute before its time. It is compared with the minute that ends then, by the same rule as below.

## Which time is which

| In `GET /api/live` | Meaning |
| --- | --- |
| `last_measurement` | when the sensor had this value, by its own clock |
| `last_reading_arrived` | when it reached the server. Only what had arrived may be used |
| `decision` | the full step *t* at which the inputs were fixed |
| `stored_at` | when the prediction was on disk |
| `predicted_for` | *t* + one step. EnergyPlus simulated exactly this time |
| `compared_at` | when the newest usable reading of that minute was laid beside it |

`GET /api/live/latest` gives the newest reading of every point: sensors, commands, and what a relay or a valve reports (kind `feedback`, which may have no point in the model). Nothing is filled in. `source` is `web` for weather that was not measured at the building. `comparable` is true when the reading and EnergyPlus are of the same time, give or take three minutes or one step, and the newest prediction was not withheld: only then their difference says something.

The answers of EnergyPlus are for `simulated_for`, and `simulated_age_s` says how long ago that was. A page takes the age from there and never from the moment of its question: a server can answer while its simulation stands still.

A link that was started with the header of a building file knows its `building`. Readings that do not name the same one are refused with 409, because two houses have the same names of points. A link for another building begins with no readings of the one before, and has a `setup` and a score of its own. The name is made of the building, its rooms and a mark of this server (`site_id.txt` beside its data), so two shops with the same model differ. Another calibration keeps the name. Other rooms, or a server with a new data folder, give a new one: download the building file again.

A sender may name itself with `sender`. `GET /api/live` then lists by point, as `sent_by`, who sent a usable reading of it in the last 15 minutes (`""` for somebody without a name). The name is not checked; it tells sources apart, and who may send at all is a matter of the tokens. The answer to readings has `usable`: how many of them count. A refused or marked reading that comes again is refused or marked again, and never a duplicate.

Differences are **measured minus predicted**. `GET /api/live/trend` lists every prediction with the reading that counts for it, and names the `session` that runs: a page that shows another link leaves the answer out.

## Which reading counts

- **The minute in which it was made.** A reading of 15:50:05 is compared with the prediction for 15:51:00, the end of that minute. Of several usable ones the newest counts. A sensor that is read once a minute is therefore up to a minute older than the predicted value; the correction of the forecast is learned with the same rule. If its clock wanders over the full minute, some minutes have two readings and others none.
- **The highest revision.** `quality: bad` with a higher revision withdraws a reading. The minute then falls back to another good reading of the same minute, or has none. Both rows stay in the book, and the prediction never changes.
- **Provisional for 5 minutes** after the target. Corrections and withdrawals of readings up to 12 hours old still count afterwards, also across a restart, and the scores follow. Older ones are stored with the readings, counted in `corrected_too_late`, and change no score.
- **One configuration at a time.** Another model, weather file, list of points, unit, option or engine begins a new `setup` with a history of its own. `other_setups` lists the earlier ones and `?setup=` shows them. Predictions from before this rule existed have none and are not scored.

## What the numbers say

`score` covers the last day, or `?score_minutes=`, per point: how many could be judged (`compared`), why the others were not (`not_scored`), the mean difference (`bias`) and its size (`rmse`). **Compare `rmse` with `rmse_of_no_change`**, which simply repeats the last reading. A room changes little in a minute, so that is hard to beat. If the model is worse, it does not fit this building yet, or commands arrive late. [ACCURACY.md](examples/forecast/ACCURACY.md) says in which made buildings and how far ahead the twin was better.

- `withheld`: the outdoor temperature was too old (`weather_max_age_s` of the start, 15 minutes by default, or an hour for a value of a weather service), or the minute was reached more than 60 s late. Such a minute is not made up for.
- `not_predicted`: the server was off, or a new day began.
- `warming`: EnergyPlus needs the recorded weather and commands of at least 12 hours before walls and floor are right. Predictions of that time are shown and not scored.

A command holds for 5 minutes. After that nobody knows what the equipment does, and the schedules of the model take over until a new one arrives.

## Hours ahead

`POST /api/live/ahead` predicts each sensor 1, 5, 15, 30, 60, 120 and 240 minutes ahead from what has arrived. It is a run of its own beside the live one and says what it assumed: the weather of the coming hours as the day before (or as now), and the commands as held, as a plan of setpoints, or as a thermostat with a dead band. `GET /api/live/ahead` shows the last looks and, once the readings are there, their errors by distance beside persistence. Each score row identifies the point, unit and horizon. Compatible temperatures are converted to Celsius and their RMSE is reported in K. Other units use the corresponding unit for RMSE. Repeated requests at the same issue time count once per point and horizon. `coverage` is the fraction of distinct issue times with paired prediction, persistence, EnergyPlus and measured values. At least 20 paired issue times are required for a verdict. These times can be correlated and the verdict is descriptive.

The live verdict compares the twin RMSE with persistence using 0.95 and 1.05 thresholds. It is separate from the [synthetic holdout screening rule](examples/forecast/PROTOCOL.md). Comparisons are provisional after the five-minute settling period and can change with revisions for 12 hours after the target. Only the current setup is judged or displayed. Unmatched setups are deferred until they are current again. Issued predictions remain unchanged. It controls nothing.

## When room runs out

`GET /api/live` has `storage` with `level`. **warning**: the budget is 80 % used or less than 5 GB are free. **paused**: the budget is used up or less than 1 GB is free. Then no prediction is made, the page says why, and the stored readings begin the warm-up again as soon as there is room. Readings are still taken for a while; when the disk is really short they are refused with `507`. Nothing is deleted by itself. See [Room for live predictions](OPERATIONS.md#room-for-live-predictions).

## Restart, new day, new year

EnergyPlus ends after a bounded time, so once a day, and after a restart of the server, it starts again and is warmed with the stored readings of the last 48 hours, or of fewer when there are fewer or the building is too large for that ([why](examples/forecast/ACCURACY.md#heat-in-walls-and-floors)). This costs one or two minutes. At the end of the year it starts in the new one. 29 February is not in the weather year: no predictions on that day.

The model that was active at the start stays in use until somebody starts the service again. If the sender's clock is more than 2 s ahead of the server, its readings are refused and `sender_ahead_s` shows it: correct the clock, not the data.
