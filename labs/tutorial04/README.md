# Lesson 4 — CDL to pybog (Niagara) and Normal Framework

[Course home](../../README.md) | [Previous: Lesson 3](../tutorial03/README.md) | [Next: Lesson 5](../tutorial05/README.md)

## Purpose

Translate the **same** CDL thermostat into operator artifacts: a Niagara wire sheet (`.bog`) and a Normal Framework JavaScript hook. You learn how a `.mo` file becomes CXF JSON-LD, a graph, and deployable logic — still no building physics in CDL.

## Prerequisites

- Lesson 2 `HeatingThermostat.mo`
- **Primary path:** Node.js, [modelica-json](https://github.com/bbartling/modelica-json), Buildings library root, [pybog](https://github.com/bbartling/pybog) in the Python env
- **Fallback:** course runner only — no extra tools (`generate_bog.py` writes an illustrative `.bog`)
- Node on PATH (NF hook smoke test)

## Run

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial04\run_all.py
~~~

~~~bash
python labs/tutorial04/run_all.py
~~~

Optional FMU vs JS check: `python labs/tutorial04/run_all.py --compare-fmu` (needs FMPy).

**Expected:** `PASS: Lesson 4 complete`. If pybog is not installed, the log includes an explicit **fallback** `NOTE` from `generate_bog.py`.

Optional deep export: [graph_pipeline/CXF.md](graph_pipeline/CXF.md) (`verify_cxf.py`).

## Pipeline (plain words)

```mermaid
flowchart LR
  MO["CDL .mo source"]
  MJ["modelica-json"]
  CXF["CXF JSON-LD"]
  PB["pybog"]
  BOG["Niagara .bog"]
  FIX["Course flat JSON / graph JSONL"]
  NF["NF hook .js"]
  MO --> MJ --> CXF
  CXF --> PB --> BOG
  CXF --> FIX
  FIX --> NF
```

| Artifact | What it is |
| --- | --- |
| **CDL `.mo`** | Human-readable source; `connect()` is the wiring diagram |
| **CXF JSON-LD** | Exchange format with `@context`, `@id`, `@graph` — blocks as semantic nodes |
| **pybog flat JSON** | Tooling-oriented CDL document (instances + connections) |
| **Graph JSONL** | One `{"op":"node"}` or `{"op":"edge"}` per line — any target can render it |
| **`.bog`** | Niagara archive; one CDL `Hysteresis` may expand to several kit components |
| **`normal_hook.js`** | Normal Framework hook generated from the **same graph** |

## One wire in four representations

**Modelica:** `connect(errHea.y, hysHea.u);`

**Graph JSONL edge:** `{"op":"edge","from":"errHea.y","to":"hysHea.u"}`

**CXF:** a `S231:Connection` entry between `@id` nodes in `@graph` (see `results/exchange/` after `verify_cxf.py`).

**Niagara:** a `control:Link` in `file.xml` inside the `.bog` (from pybog or fallback mapper).

## Primary vs fallback `.bog`

1. **Primary:** `MODELICA_JSON_APP` + `BUILDINGS_LIBRARY_ROOT` → `verify_cxf.py` → `results/exchange/HeatingThermostat.pybog.bog` copied to `results/HeatingThermostat.bog`.
2. **Fallback:** `generate_bog.py` maps graph nodes to kitControl labels for teaching when pybog is unavailable. The runner prints a **NOTE** so you know which path ran.

`wire_sheet.json` is always built from the course graph JSONL for side-by-side checks in Lesson 6.

## Normal Framework hook

`generate_nf_hook.py` reads `results/HeatingThermostat.graph.jsonl`, finds `Hysteresis` parameters (`uLow`/`uHigh` → band in °C), and fills a small JS template (`stepHvac`, `resetHvac`). Tracked `normal_hook.js` keeps `labs/house.json` defaults; `results/normal_hook.js` may use Lesson 0 setpoints.

## Graph build (Lesson 4 step 0)

The runner calls `graph_pipeline/run_all.py` to validate the fixture against `.mo` and write `results/HeatingThermostat.graph.jsonl`.

## Next

Lesson 5 — optional Unity viewer (`labs/tutorial05/README.md`).