# Made days for a blind test of fault detection

`generate.py` writes days of the two-zone VAV building, simulated with EnergyPlus 26.1 and measured by made sensors. Some have a
fault. The detector gets the recordings and `index.json`; what was done is under `sealed/`. Everything is synthetic: this shows what a
detector finds in such a building, not what it finds in a real one.

```
python energyplus-twin/examples/benchmark/generate.py OUTPUT --split graded --workers 4
python energyplus-twin/examples/benchmark/generate.py OUTPUT --split development
```

`ENERGYPLUS_DIR` must name the EnergyPlus folder. A stopped run goes on with the days that are missing. The graded split takes its
seed from `secrets` unless `--seed` is given, so nobody can know the days in advance. The seed is only in `sealed/manifest.json`. The
development split uses a fixed public seed and short days (08:00 to 12:00 after one hour of lead-in).

## Output

| File | Content |
| --- | --- |
| `recordings/<hex>.jsonl` | One day in the [telemetry format](../../twin_server/telemetry.py). The title is the file name. |
| `index.json` | `name`, `day` and `split` (`reference`, `graded` or `development`) of every recording, and the sha256 of the sealed files. |
| `sealed/labels.json` | What was done to each recording and what of it can be seen. |
| `sealed/manifest.json` | Hashes of the generator, of what it uses and the git revision; the master seed; all parameters and the drawn design. |

A recording holds 12 hours before the day and the day itself, in local standard time.

## Days

A base day is a date with its own weather, noise and small differences of the made building (air leakage, gains of each zone,
insulation, coil capacity). The graded split has 14: four winter, four summer, four shoulder, one with low load and one with an early
start (occupied from 05:00). Each has a healthy twin and seven variants. The variants are a balanced random design: each kind has a
fixed number of days, sizes of a kind are used about equally often, and no base day has a kind twice. 17 healthy reference days (five
of each season, one low load, one early start) show what is normal. No date is used twice.

A variant has the same weather, noise, late and lost rows as its twin. It also has the same commands, except where the schedule is
shifted.

| Kind | Changes | What is done | Days |
| --- | --- | --- | --- |
| healthy twin | nothing | | 14 |
| other occupancy | plant, healthy | gains of each zone times 0.6 to 1.35 | 4 |
| schedule shifted | commands and plant, healthy | one hour earlier or later | 4 |
| weather station dropout | telemetry, healthy | no weather rows for a part of the day | 4 |
| feedback lag | telemetry, healthy | damper feedback 3 to 10 minutes late | 4 |
| controller deadband | plant, healthy | the controller acts 0.2 to 0.5 K beyond the setpoints | 4 |
| zone sensor bias | telemetry | 0.2, 0.5, 1 or 2 K | 12 |
| zone sensor drift | telemetry | 0.03, 0.08 or 0.2 K an hour | 10 |
| stuck sensor | telemetry | zone temperature holds for 2 h, 6 h or the rest of the day | 8 |
| sensor of the controller | plant and telemetry | the sensor that the controller uses reads 0.3, 0.8 or 1.5 K wrong: the zone moves the other way and the recording shows the wrong reading | 8 |
| supply sensor bias | telemetry | supply air temperature 0.3, 1 or 2 K | 8 |
| airflow restriction | plant | a terminal passes 40, 60 or 80 % of its design flow | 9 |
| coil capacity loss | plant | 45, 65 or 85 % of the cooling capacity is left; not on winter days | 9 |
| two faults | both as listed | two of bias or drift, airflow, supply sensor and coil | 6 |
| ambiguous | plant | coil loss without supply and discharge temperatures, or airflow restriction without flows and damper | 4 |
| unobservable | plant | a coil that is not used loses capacity: the cooling coil in winter, the reheat coil of zone B in summer | 4 |

## Labels

Each fault has `where` (plant or telemetry), `size`, `zone`, `onset` and `cause`. The rest is derived, not written by hand, by
comparing the day with its healthy twin (for two faults, each fault also alone):

- `affected`: points whose true value differs from the twin, or whose recorded value does.
- `first_observable`: for each of them, the first minute from which 5 of 10 recorded values differ from the twin's by more than
  twice the noise of the sensor (at least 1.5 steps of its resolution). `null`: never.
- `observable` and `reason`: whether any point has such a minute.
- `causes_not_told_apart`: the true causes, other causes that give the same recording, and `no fault` where nothing can be seen.
  The other causes are judgement of the design, not computed.

This is an upper limit. A detector has no healthy twin with the same noise, so a fault that is observable here can still be
impossible to find in practice. Labels of `unobservable` days are derived like the others: if such a coil did run, the label says so.
