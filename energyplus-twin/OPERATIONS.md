# Operating the twin service

[Service README](README.md) | [Physics](PHYSICS.md) | [Agent guide](AGENTS.md)

## Upgrade from the version before

> **Breaking for pages that another host serves.** The server used to accept changes from any web page. It now accepts them only from its own pages, from pages on the same computer, and from origins in `TWIN_CORS`. If the viewer is served by a gateway or an edge platform, add that origin first, or its buttons answer 403:
> `TWIN_CORS=http://edge-gateway.example:8080`

In Docker, run the commands in the container, and write only to the volume `/data`:

1. Make a paired backup with the old version: `docker compose exec twin python -m twin_server.cli model-backup /data/before-upgrade --with-runs`. Copy the folder to another disk.
2. Set `TWIN_CORS`, and tokens if others can reach the port.
3. Start the new version. It keeps a copy of the model store beside it, then moves the store from format 2 to 3. Runs from before have no manifest: they can be read, and not repeated exactly.
4. Check `model-status`, `/health` and one short run.

**Going back.** The older version does not read format 3. Stop the server and choose one:

- Restore the backup of step 1 with the old version. Everything since then is lost.
- Keep the later models. With the new version: `model-downgrade /data/models-v2.db`. Then with the old version: `model-restore /data/models-v2.db --replace`. The copy leaves out imports, reports, weather files and manifests. It is refused while the active model has its own weather file. After another upgrade, the runs between can be read, and not repeated.

## Who may do what

Without a token the server is open, and the default port binding (127.0.0.1) keeps it on one computer. Use tokens as soon as `TWIN_BIND` is anything else, and put TLS in front of it: a token on plain HTTP can be read on the network.

| Role | May |
| --- | --- |
| `viewer` | read |
| `operator` | also start, advance and stop runs, and write simulated points |
| `engineer` | also check, import and stage models, and run experiments. A fitting role for an AI agent |
| `publisher`, `admin` | also publish, revert and stop all runs at once |

~~~bash
python -m twin_server.cli make-token desk-agent --role engineer
~~~

It prints the token once, and an entry with its hash for the tokens file. `X-Control-Owner` only keeps two honest clients apart. It is no protection. In the viewer, a token goes under ⚙ and stays in that browser tab.

**Normal Framework.** The hook of Lesson 10 and its controls in the viewer do not send a token yet. With tokens on, that page can read and not start or steer a run. Keep such a server without tokens on a separate network, or leave the control to a client that sends one.

**Names.** Without a token, a page is trusted when it comes from this server by address, by a name without a dot, or by a `.local` or `.internal` name. A public name could be pointed at your computer by somebody else, so it needs an entry in `TWIN_CORS`. Reading has no such check: use `TWIN_PROTECT_READS` when models or data are confidential.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `TWIN_API_KEY` | none | One key with every permission |
| `TWIN_TOKENS_FILE` | none | JSON file with names, roles and hashes |
| `TWIN_PROTECT_READS` | off | Reading needs a token as well |
| `TWIN_CORS` | none | Other origins whose pages may use the API, separated by commas |
| `TWIN_MAX_RUNS` | 3 | Live runs at the same time |
| `TWIN_KEEP_RUNS` | 20 | Stored runs. A new run removes the oldest finished ones. The original of a stored repetition stays |
| `TWIN_STUDY_WORKERS` | 2 | EnergyPlus processes of one experiment. Experiments run one after another |
| `TWIN_MAX_BODY_MB` | 16 | Largest request |
| `TWIN_IDLE_STOP_S` | 1800 | An external run without a client ends after this time |
| `TWIN_INPUT_STALE_S` | 3 steps | A client that stops writing loses control after this time |
| `TWIN_STEP_SECONDS` | 60 | Default communication interval |
| `TWIN_DB`, `TWIN_MODEL_DB` | `/data` in the container | Run database and model store. Only one server may own them |

## Time

- A sample stands for the end of its interval, `(start, end]`. The first sample is the initial state, so a day at one minute has 1,441.
- Model time is the local standard time of the weather file, with no daylight saving. February 29 is refused.
- `duration_s` must be a multiple of 60. The last step is shorter when a longer one does not fit.
- Six clocks are not the same: zone timestep, HVAC step, communication interval, sensor sampling, controller interval, wall clock. The viewer lists them under HVAC solver.

## Weather of a model

An imported model can bring its own EPW. Later edits keep it. `"weather": "bundled"`, or `apply-idf --bundled-weather`, goes back to the file of the bundled house. Runs stop when the weather file changes, just as with another model. Reverting to a text that was published with two weather files takes the later one. `baseline` and `reset-model` mean the scored house with its own weather file.

## Repeat a run

`GET /api/runs/{id}/manifest` holds the hashes of the model, the live copy, weather, points and controller, and the EnergyPlus build. `POST /api/runs/{id}/reproduce` runs those bytes with the recorded commands, whatever model is active now. Compare with `GET /api/runs/{id}/compare/{other}`. Another EnergyPlus build is refused unless you allow it, and the answer may then differ.

## Data and disk

| Data | Kept until |
| --- | --- |
| Runs and samples | a new run pushes them out, see `TWIN_KEEP_RUNS` |
| Published models | `model-prune --keep n --yes`. Models of stored runs stay |
| Candidates | published or discarded |
| Imports with evidence | `DELETE /api/model/imports/{id}`. There is no limit on their number yet |
| Experiments | the server ends, at most twenty |

**New files.** Backups and a new model store get their name in one step that fails if the name is taken. A disk without hard links needs a system that can rename without replacing (Linux and macOS can on most local disks). Where neither works the command refuses, and nothing is written under that name: use a folder on another disk. If the disk reports an error right after the name was given, the file is there and complete, but may be lost if the power fails. A paired backup is a folder: where the disk can not rename without replacing, it can take the place of an empty folder, never of one with files.

Take a paired backup before any repair. `503` with `"error": "model store"` means damaged, missing or exchanged data; see [Model revisions and recovery](README.md#model-revisions-and-recovery).
