# Lesson 3 — Deploy the CDL sequence (Niagara .bog + Normal Framework)

[Course home](../../README.md) | [Previous: Lesson 2](../tutorial02/README.md) | [Next: Lesson 4](../tutorial04/README.md)

Take the same Guideline 36-style heating sequence from [Lesson 2](../tutorial02/README.md) and emit **runnable** forms:

1. A starter **Niagara Workbench** wire sheet (`.bog`)
2. A **Normal Framework** JavaScript hook

No Modelica physics. No EnergyPlus required for this lesson’s automated checks.

## What you get

| Output | Path |
| --- | --- |
| Wire-sheet graph (JSON) | `results/wire_sheet.json` |
| Readable bog XML | `results/HeatingThermostat.bog.xml` |
| Starter `.bog` (zip) | `results/HeatingThermostat.bog` |
| Normal Framework hook | `normal_hook.js` |

Mapping (starter subset only):

| CDL block | Niagara-style type in the generator |
| --- | --- |
| `CDL.Reals.Subtract` | `kitControl:NumericSubtract` |
| `CDL.Reals.Hysteresis` | `kitControl:Hysteresis` |
| Real inputs | `control:NumericWritable` |
| Boolean output | `control:BooleanWritable` |

**The `.bog` must be checked by hand in Workbench.** Slot names, kit revisions, and link polarity differ across stations. Treat the file as a starting wire sheet, not a drop-in commissionable export.

## Run it

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial03\run_all.py
~~~

Needs Python and Node.js on PATH (`node`). Does not need Niagara or Normal Framework installed for the PASS checks.

Expected: `PASS: Lesson 3 complete`.

Unit tests (from repo root):

~~~powershell
.\.venv\Scripts\python.exe -m unittest tests.test_tutorial03_deploy -v
~~~

## Import the `.bog` into Niagara Workbench

1. Run `run_all.py` (or `generate_bog.py`) so `results/HeatingThermostat.bog` exists.
2. In Workbench, open your station (or a sandbox station).
3. Use **File → Open** (or drag-and-drop, depending on your Workbench version) on `HeatingThermostat.bog`.
4. Confirm you see components for `TSet`, `TRoom`, `err` (subtract), `hys` (hysteresis), and `heating`.
5. **Check by hand:** link direction (setpoint minus room), hysteresis high/low (+0.5 / −0.5 K), and Boolean out. Fix any kit type that your station’s `kitControl` revision does not provide.
6. Do not point this at live equipment until that review is done.

Also open `results/wire_sheet.json` if you prefer a plain list of blocks and links while rebuilding the sheet manually.

## Load the Normal Framework hook

1. Copy `labs/tutorial03/normal_hook.js` into your Normal Framework project (or reference it from a hook that can `require` local files).
2. From a scan/program hook, call:

~~~javascript
const { stepHeating, resetHeating } = require("./normal_hook.js");
resetHeating(false);
const heating = stepHeating(tSetC, tRoomC); // both in C
~~~

3. Write `heating` to your Boolean point / command. Drive `tRoomC` from the BAS or from EnergyPlus/BOPTEST later; the hook does not model the building.

Smoke-check without Normal Framework:

~~~powershell
node labs\tutorial03\normal_hook.js
~~~

## Logic (same as Lesson 2)

- Setpoint default 21 °C (`labs/house.json`)
- `error = TSet - TRoom`
- ON when `error > 0.5`, OFF when `error < -0.5`, else hold

## Next

[Lesson 4](../tutorial04/README.md) is the Unity / WebGL viewer for the EnergyPlus house. [Lesson 5](../tutorial05/README.md) is the BOPTEST REST placeholder that reuses this controller.
