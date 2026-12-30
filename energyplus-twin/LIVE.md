# Live predictions

The twin server follows a building and says every minute what its sensors will show one minute later. Code: [`live.py`](twin_server/live.py). The method is that of a [replayed forecast](FORECAST.md); here the readings arrive while it runs. Nothing is sent to the building.

~~~bash
curl -X POST http://127.0.0.1:5010/api/live/start -H 'Content-Type: application/json' -d '{"by": "your name"}'
curl -X POST http://127.0.0.1:5010/api/live/readings -H 'Content-Type: application/json' \
  -d '{"readings": [{"point": "zone_temp", "value": 20.4, "event": "2026-01-12T15:00:05Z"}, {"point": "outdoor_temp", "value": -3.1, "event": "2026-01-12T15:00:05Z"}]}'
curl http://127.0.0.1:5010/api/live
~~~

Without a `header`, the points are `zone_temp`, `outdoor_temp` and the commands of the little house. Another building sends its own list, as in the [first line of a trace](FORECAST.md). The [edge service](edge/README.md) sends these readings by itself once `twin_url` is set.

## Which time is which

| In `GET /api/live` | Meaning |
| --- | --- |
| `last_measurement` | when the sensor had this value, by its own clock |
| `last_reading_arrived` | when it reached the server. Only what had arrived may be used |
| `decision` | the full minute *t* at which the inputs were fixed |
| `stored_at` | when the prediction was on disk |
| `predicted_for` | *t* + 60 s. EnergyPlus simulated exactly this minute |
| `compared_at` | when a reading within 30 s of the target was laid beside it |

Differences are **measured minus predicted**. A corrected reading adds a comparison; the prediction stays as it was issued. `GET /api/live/trend` lists both.

## What the numbers say

`score` covers the last day, per point: how many could be judged, the mean difference (`bias`) and its size (`rmse`). **Compare `rmse` with `rmse_of_no_change`**, which simply repeats the last reading. A room changes little in a minute, so that is hard to beat. If the model is worse, it does not fit this building yet.

- `withheld`: the outdoor temperature was too old, or the minute was reached more than 60 s late. Such a minute is not made up for.
- `not_predicted`: the server was off, or a new day began.
- `warming`: EnergyPlus needs the recorded weather and commands of 12 hours before walls and floor are right. Predictions of that time are shown and not scored.

A command holds for 5 minutes. After that nobody knows what the equipment does, and the schedules of the model take over until a new one arrives.

## Restart, new day, new year

EnergyPlus ends after a bounded time, so once a day, and after a restart of the server, it starts again and is warmed with the stored readings of the last 12 hours. This costs one or two minutes. At the end of the year it starts in the new one. 29 February is not in the weather year: no predictions on that day.

The model that was active at the start stays in use until somebody starts the service again. If the sender's clock is more than 2 s ahead of the server, its readings are refused and `sender_ahead_s` shows it: correct the clock, not the data.
