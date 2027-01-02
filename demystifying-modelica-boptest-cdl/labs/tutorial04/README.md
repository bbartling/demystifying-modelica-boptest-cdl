# Lesson 4 — CDL to pybog (Niagara) and Normal Framework

[Course home](../../README.md) | [Previous: Lesson 3](../tutorial03/README.md) | [Next: Lesson 6](../tutorial06/README.md)

**Open in GitHub:** CDL [`../tutorial02/models/HeatingThermostat.mo`](../tutorial02/models/HeatingThermostat.mo) · tracked Normal Framework hook [`normal_hook.js`](normal_hook.js) (run `node labs/tutorial04/normal_hook.js` for the deadband bench self-test).

## Purpose

Follow one wire from the thermostat to a Niagara example and a Normal Framework JavaScript template. The real CXF export is optional. The course graph comes from a checked fixture by default. You can test the JavaScript in Node without a building automation system.

## Prerequisites

- Lesson 2 `HeatingThermostat.mo`
- **Primary path:** Node.js, [modelica-json](https://github.com/lbl-srg/modelica-json), Buildings library root, [pybog](https://github.com/bbartling/pybog) in the Python env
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

Install steps (PowerShell) are in [graph_pipeline/CXF.md — Run the real export](graph_pipeline/CXF.md#run-the-real-export). Typical flow:

~~~powershell
$env:MODELICA_JSON_APP = "$HOME\cdl-lab-tools\modelica-json\app.js"
$env:BUILDINGS_LIBRARY_ROOT = "$HOME\cdl-lab-tools\libraries"
.\.venv\Scripts\python.exe -m pip install "pybog>=0.3.1"   # latest pybog from PyPI
.\.venv\Scripts\python.exe labs\tutorial04\run_all.py
~~~

If the optional modelica-json/Buildings setup or pybog package is absent, the runner prints a **NOTE** and uses the labelled `generate_bog.py` teaching fallback. Once those tools are available, a failed `verify_cxf.py` export stops Lesson 4 with **FAIL**; it cannot be reported as a successful real export or silently replaced by the fallback.

## Pipeline (plain words)

```mermaid
flowchart LR
  MO["CDL .mo source"]
  MJ["modelica-json"]
  CXF["CXF JSON-LD"]
  PB["pybog"]
  BOG["Niagara .bog"]
  FIX["Checked fixture to course graph JSONL"]
  NF["NF hook .js"]
  MO --> MJ --> CXF
  CXF --> PB --> BOG
  MO -. check against source .-> FIX
  PB -. compare wiring .-> FIX
  FIX --> NF
```

| Artifact | What it is |
| --- | --- |
| **CDL `.mo`** | Human-readable source; `connect()` is the wiring diagram |
| **CXF JSON-LD** | Exchange format with `@context`, `@id`, `@graph` — blocks as semantic nodes |
| **pybog flat JSON** | Inputs, outputs, blocks and connections recovered from CXF |
| **Graph JSONL** | One `{"op":"node"}` or `{"op":"edge"}` per line — any target can render it |
| **`.bog`** | Niagara archive; one CDL `Hysteresis` may expand to several kit components |
| **`normal_hook.js`** | JavaScript template filled from the course graph and setpoints, tested in Node only |

## One wire in four representations

**Modelica:** `connect(errHea.y, hysHea.u);`

**Graph JSONL edge:** `{"op":"edge","id":"e2","from":"errHea.y","to":"hysHea.u"}` (ids assigned in export order).

**CXF:** `S231:isConnectedTo` links between `@id` nodes in `@graph` (see `results/exchange/` after `verify_cxf.py`).

**Niagara:** pybog writes `b:Link` elements in `file.xml`; the fallback mapper writes `control:Link` kitControl links.

## Primary vs fallback `.bog`

1. **Primary:** `MODELICA_JSON_APP` + `BUILDINGS_LIBRARY_ROOT` → `verify_cxf.py` → `results/exchange/HeatingThermostat.pybog.bog` copied to `results/HeatingThermostat.bog`.
2. **Fallback:** `generate_bog.py` maps graph nodes to kitControl labels for teaching when pybog is unavailable. The runner prints a **NOTE** so you know which path ran.

`wire_sheet.json` is always built from the course graph JSONL for side-by-side checks in Lesson 6.

## Normal Framework hook — CDL blocks beside JavaScript

[`normal_hook.js`](normal_hook.js) is the file to read in the browser: `stepHvac` / `resetHvac` mirror the CDL hysteresis without heat-balance math.

```mermaid
flowchart LR
  subgraph cdl["HeatingThermostat.mo"]
    S1[Subtract errHea]
    H1[Hysteresis hysHea]
    S2[Subtract errCoo]
    H2[Hysteresis hysCoo]
    S1 --> H1 --> BO1[heating]
    S2 --> H2 --> BO2[cooling]
  end
  subgraph nf["normal_hook.js"]
    SH[heatErrorK]
    LH[heating latch]
    SC[coolErrorK]
    LC[cooling latch]
    SH --> LH
    SC --> LC
  end
  S1 -.-> SH
  H1 -.-> LH
  S2 -.-> SC
  H2 -.-> LC
```

| CDL (`HeatingThermostat.mo`) | Generated / tracked JS |
| --- | --- |
| `errHea = TSetHeat - TRoom` | `heatErrorK = tSetHeatC - tRoomC` |
| `hysHea` (`uLow`/`uHigh` → ±0.5 K) | `if (!heating && heatErrorK > bandK) …` |
| `errCoo = TRoom - TSetCool` | `coolErrorK = tRoomC - tSetCoolC` |
| `hysCoo` | `cooling` latch with the same `bandK` |
| `ThermostatTest.mo` time series | `runDeadbandBenchTest()` / `runCoolDeadbandBenchTest()` |

Commands:

```bash
python labs/tutorial04/graph_pipeline/run_all.py    # fixture → graph JSONL
python labs/tutorial04/generate_nf_hook.py          # optional: refresh results/normal_hook.js
node labs/tutorial04/normal_hook.js               # self-test: 9 heat + 9 cool bench steps
```

For more than one zone, call `createThermostat()` once per zone. Each one keeps its own heating and cooling memory; a shared latch would let one room switch another.

`generate_nf_hook.py` reads `results/HeatingThermostat.graph.jsonl`, finds `Hysteresis` parameters (`uLow`/`uHigh` → band in °C), and fills the template. **Tracked** [`normal_hook.js`](normal_hook.js) keeps [`labs/house.json`](../house.json) defaults (21.0 / 24.0 °C) so unit tests stay stable; `results/normal_hook.js` may embed Lesson 0 setpoints after a local tune.

## Graph build (Lesson 4 step 0)

The runner calls `graph_pipeline/run_all.py` to validate the fixture against `.mo` and write `results/HeatingThermostat.graph.jsonl`.

Verify Niagara wiring and startup in Workbench, including a first reading inside the hysteresis band. The offline checks do not test a Niagara station or Normal Framework host.

## Next

[Lesson 6 — walk the generated code](../tutorial06/README.md)
