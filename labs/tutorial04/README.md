# Lesson 4 — Deploy: Niagara .bog and Normal Framework hook

[Course home](../../README.md) | [Previous: Lesson 3](../tutorial03/README.md) | [Next: Lesson 5](../tutorial05/README.md)

One CDL sequence → one graph JSONL (Lesson 3) → **both** a Niagara Workbench starter and a Normal Framework JS hook.

## What you get

1. `results/HeatingThermostat.bog` — starter zip (kitControl-style mapping). **Open it in Workbench and check the wire sheet by hand.**
2. `normal_hook.js` — tracked hook with `labs/house.json` defaults (21/24 C). Live G36-aware copies go under gitignored `results/normal_hook.js`.
3. `results/wire_sheet.json` — readable dump of nodes and edges from the graph.

No heat-balance inputs. Same sensor/setpoint in, Boolean heating and cooling out.

## Run on Windows (PowerShell)

~~~powershell
# Lesson 3 first if you have not already
.\.venv\Scripts\python.exe labs\tutorial03\run_all.py
.\.venv\Scripts\python.exe labs\tutorial04\run_all.py
~~~

`run_all.py` will call Lesson 3 if `HeatingThermostat.graph.jsonl` is missing. Needs `node` on PATH for the JS smoke check.

Expected: `PASS: mapped … nodes and … edges from graph JSONL`, staircase `PASS` lines from `normal_hook.js`, then `PASS: Lesson 4 complete`.

## Files

| File | Role |
| --- | --- |
| `generate_bog.py` | Graph JSONL → `.bog` + `wire_sheet.json` |
| `generate_nf_hook.py` | Graph JSONL → `normal_hook.js` |
| `reference.py` | Shared Python thermostat (Lessons 6–7 reuse it) |
| `run_all.py` | Generate both artifacts and smoke-check the hook |

## Next

[Lesson 5](../tutorial05/README.md) is the Unity viewer (unchanged assets). Then BOPTEST and Alfalfa run the same controller over REST.
