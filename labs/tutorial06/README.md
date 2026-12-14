# Lesson 6 — Walk the generated deployment code

[Course home](../../README.md) | [Previous: Lesson 5](../tutorial05/README.md) | [Next: Lesson 7](../tutorial07/README.md)

## Purpose

Line up the CDL source with what Lesson 4 produced: graph JSONL, Niagara wire sheet / `.bog` XML, and the Normal Framework hook — port by port.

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

## CDL source → graph edge

**Modelica** (`labs/tutorial02/models/HeatingThermostat.mo`):

```modelica
  connect(errHea.y, hysHea.u);
```

**Graph JSONL** (`results/HeatingThermostat.graph.jsonl`):

```json
{"op": "edge", "from": "errHea.y", "to": "hysHea.u"}
```

**Wire sheet** (`results/wire_sheet.json`): same `from`/`to` pair inside the `edges` array for Workbench cross-check.

## CDL port → NF hook

**CDL input port:** `TRoom` (kelvin at the FMU; °C at the BAS boundary).

**Hook** (`labs/tutorial04/normal_hook.js`): `stepHvac(tSetHeatC, tSetCoolC, tRoomC, bandK)` — the third argument is the room sensor in °C. Heating logic mirrors `errHea`/`hysHea`:

```javascript
  const heatErrorK = Number(tSetHeatC) - Number(tRoomC);
  if (!heating && heatErrorK > bandK) {
    heating = true;
  } else if (heating && heatErrorK < -bandK) {
    heating = false;
  }
```

`bandK` comes from graph `Hysteresis` parameters (`uLow`/`uHigh` magnitude).

## CDL output → Niagara / BAS

**CDL:** `BooleanOutput heating`.

**Wire sheet node:** `kind: "output"` with `cdl` metadata pointing at the call.

**`.bog`:** open `results/HeatingThermostat.bog` → `file.xml` and search `control:Link` entries ending at the heating writable. pybog builds richer component trees than the fallback mapper; always verify in Workbench.

## Next

Lesson 7 — scale-out (`labs/tutorial07/README.md`).