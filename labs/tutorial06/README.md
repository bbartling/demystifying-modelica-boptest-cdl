# Lesson 6 — Walk the generated deployment code

[Course home](../../README.md) | [Previous: Lesson 5](../tutorial05/README.md) | [Next: Lesson 7](../tutorial07/README.md)

## Purpose

Line up the CDL source with what Lesson 4 produced: graph JSONL, Niagara wire sheet / `.bog` XML, and the Normal Framework hook — port by port.

| Layer | File to click |
| --- | --- |
| CDL | [`../tutorial02/models/HeatingThermostat.mo`](../tutorial02/models/HeatingThermostat.mo) |
| NF hook (tracked) | [`../tutorial04/normal_hook.js`](../tutorial04/normal_hook.js) |
| Graph JSONL | `../tutorial04/results/HeatingThermostat.graph.jsonl` (after Lesson 4 runs) |

## Prerequisites

Lesson 4 passed (`labs/tutorial04/results/`).

## Run

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial06\run_all.py
~~~

~~~bash
python labs/tutorial06/run_all.py
~~~

**Expected:** edge listing, link count, `PASS: Lesson 6 complete`.

This walkthrough reads the artifacts Lesson 4 actually produced. The graph JSONL may come from the checked-in fixture or a compatible stdout wrapper; it is not proof that the optional CXF export ran. The `.bog` link type identifies its source: `b:Link` is pybog, while `control:Link` is the labelled teaching fallback.

## CDL source → graph edge

**Modelica** (`labs/tutorial02/models/HeatingThermostat.mo`):

```modelica
  connect(errHea.y, hysHea.u);
```

**Graph JSONL** (`results/HeatingThermostat.graph.jsonl`) — one line:

```json
{"op":"edge","id":"e2","from":"errHea.y","to":"hysHea.u"}
```

**Wire sheet** (`results/wire_sheet.json`): same `from`/`to` in the `edges` array.

## `.bog` XML link shapes

**pybog primary** (`results/bog_source.txt` says `pybog`):

```xml
<p n="link" t="b:Link" from="…" to="…"/>
```

(Exact `from`/`to` strings are pybog kit paths — many links per CDL hysteresis.)

**Fallback** (`bog_source.txt` says `fallback`):

```xml
<p n="link" t="control:Link" from="errHea.y" to="hysHea.u"/>
```

## CDL port → NF hook

**CDL input port:** `TRoom` (kelvin at the FMU; °C at the BAS boundary).

**Hook** (`labs/tutorial04/normal_hook.js`): `stepHvac(tSetHeatC, tSetCoolC, tRoomC, bandK)` — heating branch:

```javascript
  const heatErrorK = Number(tSetHeatC) - Number(tRoomC);
  if (!heating && heatErrorK > bandK) {
    heating = true;
  } else if (heating && heatErrorK < -bandK) {
    heating = false;
  }
```

## Next

[Lesson 7 — scale-out](../tutorial07/README.md)
