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

## Primary tool setup (Windows lab)

The runner tries **pybog first** when it finds:

| Variable | Example |
| --- | --- |
| `MODELICA_JSON_APP` | `C:\Users\you\cdl-lab-tools\modelica-json\app.js` |
| `BUILDINGS_LIBRARY_ROOT` | Parent of `Buildings\package.mo` (junction per [CXF.md](graph_pipeline/CXF.md)) |
| `PYBOG_PYTHON` (optional) | Separate venv with pybog if not in the course `.venv` |

Default search also checks `~/cdl-lab-tools/modelica-json/app.js` and `~/cdl-lab-tools/libraries`.

Install steps (PowerShell) are in [graph_pipeline/CXF.md — Run the real export](graph_pipeline/CXF.md#3c-run-the-real-export). Typical flow:

~~~powershell
$env:MODELICA_JSON_APP = "$HOME\cdl-lab-tools\modelica-json\app.js"
$env:BUILDINGS_LIBRARY_ROOT = "$HOME\cdl-lab-tools\libraries"
.\.venv\Scripts\python.exe -m pip install "git+https://github.com/bbartling/pybog.git@bbcf5efa3145aa2d79a28846d642129466628c35"
.\.venv\Scripts\python.exe labs\tutorial04\run_all.py
~~~

If pybog is missing or `verify_cxf.py` fails, you get a **NOTE** and the `generate_bog.py` fallback — no traceback.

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

**Graph JSONL edge:** `{"op":"edge","id":"e2","from":"errHea.y","to":"hysHea.u"}` (ids assigned in export order).

**CXF:** `S231:isConnectedTo` links between `@id` nodes in `@graph` (see `results/exchange/` after `verify_cxf.py`).

**Niagara:** pybog writes `b:Link` elements in `file.xml`; the fallback mapper writes `control:Link` kitControl links.

## Primary vs fallback `.bog`

1. **Primary:** `MODELICA_JSON_APP` + `BUILDINGS_LIBRARY_ROOT` → `verify_cxf.py` → `results/exchange/HeatingThermostat.pybog.bog` copied to `results/HeatingThermostat.bog`.
2. **Fallback:** `generate_bog.py` maps graph nodes to kitControl labels for teaching when pybog is unavailable. The runner prints a **NOTE** so you know which path ran.

`wire_sheet.json` is always built from the course graph JSONL for side-by-side checks in Lesson 6.

## Normal Framework hook

`generate_nf_hook.py` reads `results/HeatingThermostat.graph.jsonl`, finds `Hysteresis` parameters (`uLow`/`uHigh` → band in °C), and fills a small JS template (`stepHvac`, `resetHvac`). Tracked `normal_hook.js` keeps `labs/house.json` defaults; `results/normal_hook.js` may use Lesson 0 setpoints.

## Graph build (Lesson 4 step 0)

The runner calls `graph_pipeline/run_all.py` to validate the fixture against `.mo` and write `results/HeatingThermostat.graph.jsonl`.

## Next

[Lesson 5 — optional Unity viewer](../tutorial05/README.md)