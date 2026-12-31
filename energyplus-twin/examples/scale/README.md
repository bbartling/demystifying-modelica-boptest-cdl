# Large models and long runs

Two tools that measure. They change nothing in the service and need EnergyPlus 26.1 (`ENERGYPLUS_DIR`). Everything they feed to the
service is synthetic. Numbers of one computer are in [RESULTS.md](RESULTS.md). Run the commands in the `energyplus-twin` folder.

## Large buildings

    python examples/scale/large_models.py --work DIR --write examples/scale/RESULTS.md

Takes the large office and the hospital from `ENERGYPLUS_DIR/ExampleFiles` (they are not copied into the repository) through a real
server on a loopback port above 5120: import, check, publish, geometry, graph, a one-day recording at one minute, forecasts, series,
events and drill-down, a live run, and cold reads after restarts. `DIR` must be new or empty; it gets the disposable stores, the server
log and one JSON file per building. `--n` is the number of warm requests per route, `--simulate-checks` the number of checks that
simulate. `--only-live` measures only the run routes. `--write` replaces the file it names, also the notes that were added to it by hand.

The recording is one day of the model itself, run under made weather, with small noise on every value. It shows times and sizes, not
forecast errors.

## Soak

A run of 2 hours in real time:

    python examples/scale/soak.py paced --minutes 120 --out DIR

It takes a little over 2 hours. To leave it in the background in PowerShell, from `energyplus-twin`:

    Start-Process -WindowStyle Hidden python -ArgumentList 'examples/scale/soak.py','paced','--minutes','120','--out','DIR' -RedirectStandardOutput soak.log -RedirectStandardError soak.err

`DIR` must be new or empty. While it runs, `DIR/status.json` has the newest state and `DIR/progress.jsonl` one line per minute, sample
and injected event. Each line says `elapsed_s` (the clock of the computer since the first decision) and `simulated_s` (building time
covered). At the end `DIR/report.md` and `report.json` are written; the exit code is 1 when the run failed, a minute was never stored,
or a hash chain does not verify.

Simulated days with an injected clock:

    python examples/scale/soak.py accelerated --days 3 --out DIR

This is **not real time** and shows nothing about delay, sleeping or a clock that drifts.

What is injected, at minutes that depend on the length (none under 10 minutes):

| Event | Paced | Accelerated |
| --- | --- | --- |
| Source down, 5 minutes | the double closes its port | it answers 503 |
| Restart | the deciding process is ended and started again after 150 s | the objects are dropped and made again 150 simulated seconds later |
| Source clock 90 s ahead, 2 minutes | its stamps and server time | the same |

The soak drives `inbox.Follower` and `inbox.LiveForecaster` as library calls, with the two-zone model and made readings (one of each
point a minute). The HTTP service has no route for live sources.

The test of these tools is `tests/test_scale_tools.py`.

## Hours ahead for a hospital

`hospital_ahead.py --out FILE` measures looks 4 hours ahead for the EnergyPlus hospital: time, cost of the correction, and errors beside the last reading. About 3 minutes. Results are in [RESULTS.md](RESULTS.md#looks-4-hours-ahead-for-the-hospital).
