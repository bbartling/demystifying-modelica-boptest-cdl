# Operating the twin service

[Service README](README.md) | [Physics](PHYSICS.md) | [Agent guide](AGENTS.md)

## Upgrade from the version before

> **Breaking for pages that another host serves.** The server used to accept changes from any web page. It now accepts them only from its own pages, from pages on the same computer, and from origins in `TWIN_CORS`. If the viewer is served by a gateway or an edge platform, add that origin first, or its buttons answer 403:
> `TWIN_CORS=http://edge-gateway.example:8080`

1. Make a paired backup with the old version: `python -m twin_server.cli model-backup before-upgrade --with-runs`.
2. Set `TWIN_CORS`, and tokens if others can reach the port.
3. Start the new version. It keeps a copy of the model store, then moves the store from format 2 to 3. Runs from before have no manifest: they can be read, and not repeated exactly.
4. Check `model-status`, `/health` and one short run.

**Going back.** The older version does not read format 3. Either restore the backup of step 1, or write a copy for it: `python -m twin_server.cli model-downgrade models-v2.db`. The copy leaves out imports, reports and manifests.

## Who may do what

Without a token the server is open, and the default port binding (127.0.0.1) keeps it on one computer. Use tokens as soon as `TWIN_BIND` is anything else, and put TLS in front of it: a token on plain HTTP can be read on the network.

| Role | May |
| --- | --- |
| `viewer` | read |
| `operator` | also start, advance and stop runs, and write simulated points |
| `engineer` | also check, import and stage models, and run experiments. A fitting role for an AI agent |
| `publisher`, `admin` | also publish, revert and stop the runs of others |

~~~bash
python -m twin_server.cli make-token desk-agent --role engineer
~~~

It prints the token once, and an entry with its hash for the tokens file. `X-Control-Owner` only keeps two honest clients apart. It is no protection. In the viewer, a token goes under ⚙ and stays in that browser tab.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `TWIN_API_KEY` | none | One key with every permission |
| `TWIN_TOKENS_FILE` | none | JSON file with names, roles and hashes |
| `TWIN_PROTECT_READS` | off | Reading needs a token as well |
| `TWIN_CORS` | none | Other origins whose pages may use the API, separated by commas |
| `TWIN_MAX_RUNS` | 3 | Live runs at the same time |
| `TWIN_STUDY_WORKERS` | 2 | EnergyPlus processes of one experiment. Experiments run one after another |
| `TWIN_MAX_BODY_MB` | 16 | Largest request |
| `TWIN_IDLE_STOP_S` | 1800 | An external run without a client ends after this time |
| `TWIN_INPUT_STALE_S` | 3 steps | A client that stops writing loses control after this time |
| `TWIN_STEP_SECONDS` | 60 | Default communication interval |
| `TWIN_DB`, `TWIN_MODEL_DB` | `/data` in the container | Run database and model store. Only one server may own them |

## Time

- A sample stands for the end of its interval, `(start, end]`. The first sample is the initial state, so a day at one minute has 1,441.
- Model time is the local standard time of the weather file, with no daylight saving. February 29 is refused.
- `duration_s` must be a whole number of steps.
- Six clocks are not the same: zone timestep, HVAC step, communication interval, sensor sampling, controller interval, wall clock. The viewer lists them under HVAC solver.

## Repeat a run

`GET /api/runs/{id}/manifest` holds the hashes of the model, the live copy, weather, points and controller, and the EnergyPlus build. `POST /api/runs/{id}/reproduce` runs those bytes with the recorded commands, whatever model is active now. Compare with `GET /api/runs/{id}/compare/{other}`. Another EnergyPlus build is refused unless you allow it, and the answer may then differ.

## Data and disk

| Data | Kept until |
| --- | --- |
| Runs and samples | you remove the run database. There is no automatic limit yet |
| Published models | `model-prune --keep n --yes`. Models of stored runs stay |
| Candidates | published or discarded |
| Imports with evidence | `DELETE /api/model/imports/{id}` |
| Experiments | the server ends, at most twenty |

Take a paired backup before any repair. `503` with `"error": "model store"` means damaged, missing or exchanged data; see [Model revisions and recovery](README.md#model-revisions-and-recovery).
