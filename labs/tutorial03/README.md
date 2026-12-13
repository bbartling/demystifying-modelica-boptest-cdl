# Lesson 3 — CDL to JSON

[Course home](../../README.md) | [Previous: Lesson 2](../tutorial02/README.md) | [Next: Lesson 4](../tutorial04/README.md)

How a CDL Modelica model becomes JSON, then a **graph** that deploy tools can read.

## Plain story

1. **Modelica CDL** — Lesson 2's [HeatingThermostat.mo](../tutorial02/models/HeatingThermostat.mo): blocks and connections only (no heat balance).
2. **JSON** — LBNL [modelica-json](https://github.com/lbl-srg/modelica-json) can emit raw JSON and CDL/CXF JSON-LD from `.mo`. This lesson ships a small checked-in stand-in at [fixtures/HeatingThermostat.cdl.json](fixtures/HeatingThermostat.cdl.json) so Windows labs without Node still pass.
3. **Graph JSONL** — [json_to_graph.py](json_to_graph.py) turns that JSON into one line per node/edge (`op: node` / `op: edge`). That graph shape is what **pybog** and **Normal Framework** OBC/CDL tooling consume. Lesson 4 reads the same file.

Nodes = blocks (Subtract, Hysteresis, inputs, outputs). Edges = connections.

## Run on Windows (PowerShell)

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial03\run_all.py
~~~

Optional: if you have modelica-json on PATH (or set `MODELICA_JSON_CMD`), Step 1 tries it and may write `results/HeatingThermostat.modelica-json.json`. Otherwise you see `SKIP` and the fixture is used — that is expected.

Expected: `PASS: graph JSONL has … nodes and … edges`, then `PASS: Lesson 3 complete`.

## Side by side

After the run, open `results/side_by_side.md` for the `.mo`, the JSON, and the graph JSONL together. Short sketch:

| Layer | What you see |
| --- | --- |
| `.mo` | `errHea`/`errCoo` (Subtract), `hysHea`/`hysCoo` (Hysteresis), ports `TSetHeat` / `TSetCool` / `TRoom` / `heating` / `cooling` |
| JSON fixture | `instances` + `connections` |
| Graph JSONL | `{"op":"node","id":"hys","cdl":"CDL.Reals.Hysteresis",…}` and `{"op":"edge","from":"err.y","to":"hys.u"}` |

## Files

| File | Role |
| --- | --- |
| `fixtures/HeatingThermostat.cdl.json` | Checked-in CDL/CXF-style JSON |
| `json_to_graph.py` | JSON → `results/HeatingThermostat.graph.jsonl` |
| `try_modelica_json.py` | Optional live translation; SKIP if missing |
| `run_all.py` | Fixture (or live) → graph JSONL + handoff copy |

## Next

[Lesson 4](../tutorial04/README.md) builds a Niagara starter `.bog` and a Normal Framework JS hook **from that same graph JSONL**.
