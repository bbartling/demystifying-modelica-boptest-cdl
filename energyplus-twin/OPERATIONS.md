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

## Upgrade from 0.2.0 together with the page on an edge device

Version 0.2.0 has no backup command, and keeps model edits **inside its container**. The steps below were rehearsed with the installed image on copies; the rehearsal decides nothing and installs nothing.

~~~bash
# In the prepared nf-hvac-functional-test workspace
cd demystifying-modelica-boptest-cdl/labs/tutorial10
python rehearse_upgrade.py pair --old-image energyplus-twin:0.2 --new-image energyplus-twin:0.3 --old-package <kept package> --new-package <new package> --installed-manifest live.json --out <new folder>
~~~

It refuses when anything below is not proven: the kept package equals the installed one, the backup was restored once with the installed image, the new server read a copy with the same models and runs, the page works with both servers, and a broken install can be rolled back. A person reads the report and decides.

| Step | Command, or what to do | Go on when |
| --- | --- | --- |
| 1. Keep the image | `docker image inspect energyplus-twin:0.2 --format '{{.Id}}'`, and write it down. The new one is `energyplus-twin:0.3`, so building it leaves the old image | both images are listed |
| 2. Stop | `docker compose stop twin` in the old checkout. Do not use `down` or `up --build` | the container is stopped and still there |
| 3. Back up | with `docker cp`: `/data`, `/app/energyplus-twin/data/model_workspace` and `/app/energyplus-twin/model/house.idf`. Copy the folder to another disk | the rehearsal accepted the same kind of backup |
| 4. New server | set `TWIN_CORS` to the origin of the edge page, import the edits ([commands](README.md#upgrade-from-a-version-without-a-model-store)), start | `/health` says 0.3.0; model and runs are there |
| 5. New page | [edge runbook](https://github.com/normalframework/nf-hvac-functional-test/blob/main/app/EDGE_RUNBOOK.md), with `--memory-command` | hashes agree. Outputs can not be armed until a person adds a reviewed `pin` |

Between 4 and 5 the old page works with the new server. The other order works too: the new page closes what the old server lacks and says why.

**Back.** First the page (`--from-package <kept> --replaces <new>`), then the server: stop it, keep `active.idf` as [described](README.md#upgrade-from-a-version-without-a-model-store), create a container of the old image on a **new** volume, copy the backup in with `docker cp`, give `/data` to the user `twin`, and start. The volume of the new server stays untouched. Runs and edits made since step 3 are not in the backup.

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
| `TWIN_ARCHIVE_DIR` | `archives` beside `TWIN_DB` | Folder for exported forecasts, and `live` in it for live predictions |
| `TWIN_ARCHIVE_COPY_DIR` | not set | Folder on another disk for second copies. Without it nothing can be deleted |
| `TWIN_INBOX` | none | Files with readings of live sources, separated like the folders in `PATH`. Storage reports and paired backups include them |
| `TWIN_OLD_READING_MINUTES` | 30 | How long the last good zone temperature is still shown, with its age. 0 to 30. Never for a score |
| `TWIN_LAB_SURFACE_POINTS` | none | For a test only: more than 2,000 surface points in one run, at most 4,000 |
| `TWIN_START_LIMIT_S` | 600 | Longest start of EnergyPlus. A crash is noticed at once and does not wait for this |
| `TWIN_LIVE_DIR` | `live` beside `TWIN_DB` | Readings and predictions of the live service |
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
| Live predictions and their readings | you remove them, see below. At the budget they pause |
| Repeated calibration years | always, at most 500 |
| Traces and forecasts | you remove them, see below. At 2 GB new ones are refused |

Take a paired backup before any repair. `503` with `"error": "model store"` means damaged, missing or exchanged data; see [Model revisions and recovery](README.md#model-revisions-and-recovery).

### Room for live predictions

Live predictions write every minute for as long as they are on. Decide how much they may take before you leave them alone. Measured with `examples/buildings/live_growth.py` over 25 hours with made-up readings once a minute: the house with 5 points takes 9 MB a day, an office of 32 zones with 97 points 128 MB a day, of which 111 MB are the readings. With the first setting of 20 GB that office pauses after about five months. An archive of one day took 2 MB and 24 MB.

| `GET /api/live/storage` | Meaning |
| --- | --- |
| **ok** | room for more |
| **warning** | 80 % of the budget is used, or less than 5 GB of the disk is free |
| **paused** | the budget (20 GB) is used up, or less than 1 GB is free. No prediction is made. Readings are taken for a little longer, to 5 % over the budget or half of the free limit, and then refused with `507` |

After a pause it goes on by itself when 5 % of the budget, or a tenth more than the free limit, is there again. The first hours of stored readings are then the warm-up. The minutes without predictions stay missing. **Nothing is ever deleted by itself.**

1. **Set the budget.** `PUT /api/live/storage/policy` with the `expected_version` that you saw, `budget_mb`, and the free limits. Every change is kept with its time and author.
2. **Export.** `POST /api/live/storage/export` puts finished segments in one file in the folder `live` of `TWIN_ARCHIVE_DIR`. The file is written, read back and compared before it counts.
3. **Second copy.** Set `TWIN_ARCHIVE_COPY_DIR` to a folder that exists on **another disk**. `POST /api/live/storage/archives/{id}/copy` with `{"where": "USB disk in the office"}` copies the archive, reads it there, restores it into a new folder and compares every row and reading. Then it writes a receipt beside the copy.
4. **Plan.** Set `keep` to `recent` with `older_than_days`. `POST /api/live/storage/cleanup/plan` lists what would go and why the rest stays. It reads both files again. A segment stays without an archive that is the same as the store now, without a restored second copy, or while its file still takes readings.
5. **Delete.** `POST /api/live/storage/cleanup/apply` needs the hash of that plan and its sentence, typed by a person with the `reset` permission. Each segment, its archive and its second copy are looked at once more right before, and again before the commit. If a disk goes away in between, the cleanup ends there: it says what was removed, and the rest stays. After any change, make a new plan. A line stays for each deleted segment, with the hash of its archive.

**Which disk is another disk?** A folder on the same volume, or on the same physical disk, is refused. The server can not tell which disk is behind a network drive, a volume of a container, a virtual disk, a RAID or a storage pool. **It makes and restores a copy there, but deletes nothing because of it.** The plan then says that nobody can prove the other disk. Your words in the receipt help people and prove nothing. A cleanup needs a plain disk of its own on the computer of the server, for example a USB disk. Two disks in one computer can still burn together.

**The budget is a pause, not a largest size.** Predictions look at it every five minutes. Readings are taken to 5 % over it. The free disk is what the system reports. Pages that the database can use again are shown as `reusable_bytes` and are not counted as free disk.

**You are told before it is full.** `alerts` in `GET /api/live`, the page and the log of the server name what to do, 14 days ahead when the growth is known.

A segment ends after one day at most. It can be exported 13 hours later. To end one now, use `POST /api/live/segment/close`; the next one begins by itself, and a few minutes have no prediction.

**Changed weather or model file.** Before each segment both stored files are compared with their hashes. When one was changed or is gone, nothing is predicted: `state` is `failed` and `reason` says `weather_changed`, `weather_missing`, `model_changed` or `model_missing`. Put the original back, and it goes on by itself. Or start again with the file you want, which is a new setup. The changed file is kept as `replaced-…`.

To read an archive without a server:

~~~powershell
python -m twin_server.live_storage verify <archive>
python -m twin_server.live_storage read <archive> --into <new folder>
~~~

Live predictions are not part of a paired backup. Use the archives, or stop the service with `POST /api/live/stop` and copy its folder. Old files of readings that no segment needs are counted as `unused_reading_files` and stay until you remove them by hand.

## How large a building may be

Measured with `examples/buildings/measure.py` on 2026-12-30: Windows 11, 8 cores of 3 GHz, 32 GB, Python 3.14, with the usual containers of a workstation running beside it. Each run had 240 simulated minutes, and 480 from 8 floors up, one call for each. The offices have air loops, chilled and hot water; the stress building has none. All buildings are made by `make.py`.

| Building | Zones | Surfaces | Points | Start | Minute p50 / p95 / max | Later than 1 s | Engine memory | Store, a minute |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| workshop | 2 | 12 | 19 to 51 | 0.9 s | 17 / 36 / 49 ms | 0 | 227 MB | 1 to 4 kB |
| office, 2 floors | 32 | 195 | 525 to 979 | 13 s | 31 / 45 / 57 ms | 0 | 561 MB | 25 to 45 kB |
| office, 4 floors | 64 | 387 | 1,017 to 1,919 | 33 s | 31 / 36 / 79 ms | 0 | 895 MB | 49 to 86 kB |
| office, 8 floors | 128 | 771 | 1,981 to 3,779 | 73 s | 31 / 54 / 96 ms | 0 | 1,568 MB | 94 to 169 kB |
| the same, two runs at once | 128 | 771 | 3,779 each | 92 s | 35 / 70 / 138 ms | 0 | 2,740 MB for both | 338 kB |
| office, 16 floors, a test above the limit of points | 256 | 1,539 | 7,500 | 174 s | 47 / 83 / 131 ms | 0 | 2,913 MB | 333 kB |
| the same, two runs at once | 256 | 1,539 | 7,500 each | 226 s | 57 / 96 / 178 ms | 0 | 4,956 MB for both | 668 kB |
| stress | 320 | 1,923 | 643 to 2,153 | 52 s | 31 / 35 / 70 ms | 0 | 1,228 MB | 25 to 88 kB |

- **A minute** is far below its 60 s in real time, and below 1 s for a day that runs sixty times as fast. Values near 16 and 31 ms are the ticks of the Windows clock and not a finer measurement. In a run of more hours the store grows, which this did not cover; see Data and disk.
- **The start** grows with the number of surfaces, because EnergyPlus repeats the first day until it settles. A check before publishing takes 1, 23 and 43 s for the first three buildings, 68 s for the stress building, 119 s for 8 floors and 276 s for 16. Publish between runs.
- **Memory** is the first limit. Give a computer 2 GB for one building of 130 zones with full air and water, 3.5 GB for 260, and for each comparison with several cases as much for every case that runs at the same time.
- **Reading** the stress building for the first time takes 0.6 s for its shape (896 kB), 2.0 s for its physics and 2.7 s for the engineering report. Shape and physics come from memory after that; the report is made anew each time.
- **In the browser** the shape of a building appears after 1.5, 2.0 and 2.1 s for the first three buildings and 2.7 s for the stress building, and after 1.3 to 1.7 s when the page was open before. While somebody turns it a frame takes 17.7 ms (p95 18.6 ms at most); twice a single frame took 0.35 and 0.39 s. The first picture of four linked views of 32 zones came after 2.3 s, and while time runs a frame takes 17.7 ms (p95 18.2 ms) on the graphics of the processor.
- **With 128 zones and full air and water** the shape appears after 2.1 s, and after 1.3 s the second time; a frame takes 16.7 ms while somebody turns it.
- **Not measured:** more than 320 zones, more than two runs at once, the browser with more than 128 zones and full air and water, Linux and a slower computer. A Raspberry Pi 3 is not a place for the server.

## Room for traces and forecasts

Stored predictions are evidence, so nothing removes them by itself. `GET /api/storage`, or `python -m twin_server.retention report`, shows bytes and rows of each kind, the free disk, and the day on which the limit is reached. The growth is measured from the rows of the last 28 days. With less than three days of history the answer is "not known".

To make room:

1. **Allow it.** `PUT /api/storage/policy` with `{"expected_version": 0, "keep": "recent", "older_than_days": 90, "keep_newest": 10}`. The default keeps everything. A policy only says what a plan may list.
2. **Export.** `POST /api/storage/export` with `{"forecast_ids": [...]}`. The archive holds each forecast with its recording, model, weather, minutes, attempts, idempotency keys and the diagnosis references that were learned from it. It is read again before it counts. A paired backup does not contain the archives.
3. **Second copy.** `POST /api/storage/archives/{id}/copy` with `where`, or `python -m twin_server.retention copy <id> --where "…"`. It works as for live predictions above, and without it a plan lists nothing.
4. **Look.** `POST /api/storage/cleanup/plan` lists what would go, the bytes, and what stays and why.
5. **Apply.** `POST /api/storage/cleanup/apply` with the `plan_hash` and the `confirm` text of the plan. It needs the permission `reset`.

A forecast stays when it waits or runs, is a reference for diagnosis, has the model of an open candidate, is named by anything else in the databases, is newer than the policy allows, or is not in a checked archive exactly as it is now. A recording stays while a forecast uses it, and also when none does, because no archive holds it then. Apply is refused when anything differs from the plan. If it stops half way, each forecast is either there or has a tombstone.

After that, links to the forecast answer `410` with the name of the archive. The same `Idempotency-Key` would start a new forecast. The database file does not become smaller; SQLite uses the space again.

~~~bash
python -m twin_server.retention verify /data/archives/forecasts-20260715-1a2b3c4d.zip
python -m twin_server.retention read /data/archives/forecasts-20260715-1a2b3c4d.zip --into /tmp/look/twin.db
~~~

Before a forecast is deleted, every stored byte of it is compared with the archive in the same transaction. `read` builds the database in a new folder beside the target. After a killed `read` that hidden folder (`.twin.db.…`) can be deleted.

An export works in a hidden folder `.export-…` of its own in the archive folder. A killed export leaves it, and `unlisted_archive_files` of `GET /api/storage` names it together with every archive that is not listed. The server deletes none of them; you may, after a look with `verify`.

**New files.** Backups, archives, a database that was read back, a restored inbox and a new model store get their name in one step that fails if the name is taken. A disk without hard links needs a system that can rename without replacing (Linux and macOS can on most local disks). Where neither works the command refuses, and nothing is written under that name: use a folder on another disk. If the disk reports an error right after the name was given, the file is there and complete, but may be lost if the power fails; a file that has its name is not deleted again, also when the export or restore fails after it, and the message names it. The next restore uses such an inbox; such an archive is not listed, so export again. A paired backup is a folder: where the disk can not rename without replacing, it can take the place of an empty folder, never of one with files.

`verify` checks every byte and every chain. `read` makes a new run database; start a second server with `TWIN_DB` on it and `TWIN_MODEL_DB` on a new file to see the same series. On the command line, `apply --yes-delete <plan hash>` needs the server stopped.

**Live predictions** have a budget of their own, see [below](#room-for-live-predictions).

**Backup.** A paired backup (`model-backup --with-runs`) holds traces, forecasts, attempts, minutes, references, policy and tombstones, and the files in `TWIN_INBOX`. After a restore, a forecast that was running is `interrupted` and does not start again by itself. An inbox that is still there is never replaced: it stays when it goes on from the one in the backup, and otherwise the restore is refused. A program that collects readings holds `<inbox>.lock` while it runs, and a restore that puts an inbox in place needs it alone: stop the collector first. **Programs of an older version know no lock, so stop all of them before a restore.** If a restore of the databases fails, an inbox that was already put in place stays, with every reading that came in since, and the message says so. The next restore goes on from it. On Windows at most 64 programs can have one inbox open for writing.
