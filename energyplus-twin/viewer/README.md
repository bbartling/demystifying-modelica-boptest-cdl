# House digital twin viewer (React Three Fiber)

One build, two pages. They share the 3D house.

| Page | Opens when | Simulator (where physics runs) | Thermostat (where the algorithm runs) |
| --- | --- | --- | --- |
| **EnergyPlus twin** | Normal Framework (`energyplus-twin` static app), local `npm run dev` with `?twin=<server>`, or any static host of this build | Lesson 0 house in EnergyPlus on the **twin host** (Docker) | **Edge:** CDL in the `eplus-twin` hook or any client posting `/api/runs/{id}/inputs` (see [`examples/edge_client.py`](../examples/edge_client.py)) |
| **BOPTEST twin** | On the Lesson 9 Flask server, or with `?boptest=<server>` | BOPTEST heat pump case on the BOPTEST host | Native case thermostat or CDL through the hook (Lesson 9/10) |


## Two workspaces, one code

| Opened from | Heading | Pages | Can it reach outputs? |
| --- | --- | --- | --- |
| Normal Framework | Edge · Live operations | digital twin, schematic, wiring check | only after a person arms reviewed outputs |
| Twin server, `/viewer/` | Engineering · Simulation only | models, calibration, heat transfer, forecast, operator, 3D preview, schematic | no |

The page asks the twin server which calls it has. A page that the server can not fill is closed and names what is missing. `build.json` holds the build of the package: when it differs from the build of the open page, the page asks for a reload.

## EnergyPlus twin

Blue round letters are the simulator. Amber typewriter letters are a real BACnet device. Callouts are fixed to the house and turn with it; those behind it fade. **Orbit** turns the house slowly.

| Page address | Meaning |
| --- | --- |
| `?twin=http://<server>:5010` | Twin server |
| `?zoneTemp=ai.<n>` | Real zone sensor: point name, BACnet object or UUID (`?bench=` still works) |
| `?heatRelay=bo.<n>&coolRelay=bo.<n>` | Outputs that may follow the call after **Arm relays** |
| `?startAt=01-15` | First simulated day |

A `twin_config.json` beside the page can hold the same names, so that the plain address works. `deploy_nf.py` writes it. The real sensor and the relays need Normal Framework; without it the page leaves them out.

**HVAC schematic** draws `public/schematic.json` with the same run, setpoint and fan switch: simulator values in blue, bound device points in amber. Relay readouts and unit loads are on the drawing itself; **Arm relays** sits on the schematic control strip when relay outputs are configured. Without device points the amber parts are left out. [File format](../bindings/README.md).

The colours of the walls are inside temperatures and the roof is the outside of the roof. EnergyPlus solves a plain box with a flat roof and no window; the drawing is the Lesson 1 house.

**Forecast** replays a recording: what was predicted for each minute, what the sensor showed afterwards, the usual error as a band, gaps, commands and the stored evidence of the chosen minute. The air system is drawn from the model that made the forecast. See [FORECAST.md](../FORECAST.md).

**Operator** follows one forecast through the air system to a zone, minute by minute, with its alarms, their evidence and the shape of the model. **First steps** and **Calibrate** (bills, holdout, fit, candidate) are parts of the same page. The address after `#operator` names forecast, minute and object, so it can be shared. Alarms need at least two days that a person has named healthy. After a lost connection the old values stay with their age until **Load the values of now** is pressed.

# BOPTEST twin

Minimal **offline-capable** 3D building twin for Lessons 9 and 10. The course Unity WebGL viewer lives under `demystifying-modelica-boptest-cdl/labs/tutorial05/UnityViewer/`; this app is the maintained web twin (Unity remains available at `/unity/` in Flask and `static/unity/` in the Normal Framework package).

## Build

```bash
cd energyplus-twin/viewer
npm ci
npm run build   # copies Lesson 5 StreamingAssets into public/streaming, then Vite build → dist/ and dist/embed/house-viewer.js
npm run build:read-only   # dist-read-only/: the page of a device that only watches; it fails when code that commands an output is left in it
```

The Lesson 14 Docker image serves the same build at `http://<host>:5010/viewer/`. The edge static app `energyplus-twin` is the other copy of this build.

## Embed library (agents and host pages)

`createHouseViewer` mounts only the 3D house (no session chrome). Types live in `src/embed/types.ts`.

```ts
import { createHouseViewer, emptySignals } from './dist/embed/house-viewer.js';

const viewer = await createHouseViewer({ container: document.getElementById('house')! });
const model = await (await fetch('/api/model/identity')).json();
viewer.setModel(model);
viewer.setSignals({ ...emptySignals('running'), zoneC: 21.5, outdoorC: -2 }, model);
viewer.setTheme('light');
viewer.destroy();
```

The default drawing shows the bundled house only, and values appear on it only after the page has said which model runs: `setModel` with the answer of `/api/model/identity`, or `model` in the options. Until then, and for another building, the drawing carries no values. Another model (another `version_id` or `revision`, or null) drops the readings. Pass the model as the second argument of `setSignals` when the two can arrive out of order: such readings are shown only while that model is set, and are held if it has not been set yet. With your own `geometryUrl` the page answers for what the drawing shows; readings are still dropped when the model changes. **Changed since 2026-12-27:** a page that calls only `setSignals` used to get values with a note. It now gets none until it calls `setModel`. `node scripts/check-embed.mjs` checks this in the installed Edge, frame by frame.

After `npm run build`, see `examples/embed-basic.html`. Geometry defaults to `streaming/geometry.json` beside the page.

[The NF package build](https://github.com/normalframework/nf-hvac-functional-test) runs this build automatically when `dist/` is missing.

## Runtime

- **No CDN**: fonts, scripts, and geometry are same-origin static files only.
- **Live BOPTEST**: zone / outdoor / power from Flask or NF `bop_*` points. Wall, ground, and outside-face bubbles use EnergyPlus hourly exports when live surface data is absent (see `ATTRIBUTION.md`).
- **Bench comparison** (NF only): optional `?bench=<point>` plus `GET /api/v1/point/data` history for the chart.

- **Bench relays** (NF only, optional): see below.

## Run it

1. **BOPTEST server** (Normal Framework only): the address of the PC that runs BOPTEST, for example `http://192.168.1.50:5000`. `?boptest=<address>` fills it in, and the page remembers the last one that was started. The dot shows whether *this browser* gets an answer. Do not use `localhost`: the hook runs on the Normal Framework box.
2. **Start** loads the house, which takes about 15 to 30 s. The state goes from *Not started* to *Starting BOPTEST…* (with seconds) to *Ready · paused*.
3. **Play** runs it, **Step** moves one step. The clock, the bar and the percentage follow the BOPTEST time.

| Control | Meaning |
| --- | --- |
| **Zone setpoint** | One number. Heat is 1 degree below it and cool 1 degree above, in the unit on screen; the exact values are shown next to it. *Set heat and cool separately* brings back two setpoints |
| **Run** | 1 h, 24 h or Continuous. Play stops at the end; a longer choice lets it go on |
| **Step** | 1, 5 (default) or 15 min between two thermostat decisions, fixed at Start |
| **Fan auto / Fan on** | Overwrites `oveFan_u` of the test case (Normal Framework only). This is the outdoor fan of the heat pump. BOPTEST knows only on and off for it, and it takes effect at the next step |

A changed setpoint goes to an open session after 0.7 s. The message line confirms what was accepted, or says in plain words what failed. The **Heating unit** panel moves only with BOPTEST answers: the fan wheel turns when `oveFan_u` comes back as on, the heating coil glows with the heat pump power, and the cooling coil lights for a CDL cooling call, which this house cannot serve.

### Speed

BOPTEST 0.9.0 answers one `advance` of `bestest_hydronic_heat_pump` in about 17 ms at 60 s, 20 ms at 300 s and 27 ms at 900 s (median of 40 on a desktop PC). It refuses only negative steps; the hook allows 60 to 3600 s. Nearly all waiting is the round trip through Normal Framework, so Play sends 15 simulated minutes per request (5 in a 1 h run), whatever the step.

### BOPTEST is busy

BOPTEST has one worker by default and runs one simulation at a time. If the Lesson 9 page holds it, Start here gives up after 30 s and says so. Press **Stop** in the other page first.

## Bench relays that follow the CDL call

On a **test bench** with a BACnet binary output, the page can energize a relay while the thermostat calls for heating or cooling:

```text
http://<nf-host>:8090/api/v1/apps/static/energyplus-twin/index.html?twin=http://<twin-host>:5010&heatRelay=bo.1&coolRelay=bo.2
```

`heatRelay` and `coolRelay` take a BACnet object (`bo.1`), a point name or a point UUID, and must match exactly one binary output. Without them the page has no relay function at all. Do not point them at equipment that serves a building.

| Situation | What happens |
| --- | --- |
| Page load | Disarmed. The panel only reads |
| **Arm** | Refused if any priority slot of the output is occupied; that command is left alone |
| CDL heating or cooling call | Normal Framework command with a 120 s lease, value 1, then the priority array and present value are read back. The lamp shows what the device reports |
| Call ends, sample older than 120 s, another mode than CDL | The command is deleted, which empties the slot |
| **Stop** or **Release relays** | Released and disarmed |
| No new simulation step for 2 minutes | Released, still armed. **Play** or **Step** brings the call back |
| Page closed or network lost | Released at page close when possible, otherwise by the end of the lease |

Normal Framework writes at its own BACnet priority (`BACNET_PRIORITY`, 12 by default). The house model only heats, so the cooling relay shows a real CDL call that has no effect in the simulation.

## Test

```bash
npm test                                            # setpoints, units, session states, relay logic
ARTIFACTS=/tmp/shots node scripts/headless-screenshots.mjs   # ten checked screenshots against a mock; CHROME_PATH=... to use an installed Chrome
node scripts/check-edge.mjs <package folder> http://127.0.0.1:<test server> - shots   # the packaged edge page against a made platform; fails when a page or a check sends anything but a read
python scripts/make-operator-days.py days          # three healthy days and one with a made fault, needs EnergyPlus
node scripts/check-operator.mjs 5091 shots days -- <command that serves an empty store on 5091>   # walks the Operator page on both sizes and restarts that server; FIT=1 fits the bills too
```

Attribution: [ATTRIBUTION.md](./ATTRIBUTION.md).