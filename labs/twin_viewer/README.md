# BOPTEST twin viewer (React Three Fiber)

Minimal **offline-capable** 3D building twin for Lessons 9 and 10. The course started with the Unity WebGL viewer in `labs/tutorial05/UnityViewer/`; this app is the maintained web twin (Unity remains available at `/unity/` in Flask and `static/unity/` in the Normal Framework package).

## Build

```bash
cd labs/twin_viewer
npm ci
npm run build   # copies Lesson 5 StreamingAssets into public/streaming, then Vite build → dist/
```

`labs/tutorial10/deploy_nf.py --package-only` runs this build automatically when `dist/` is missing.

## Runtime

- **No CDN**: fonts, scripts, and geometry are same-origin static files only.
- **Live BOPTEST**: zone / outdoor / power from Flask or NF `bop_*` points. Wall, ground, and outside-face bubbles use EnergyPlus hourly exports when live surface data is absent (see `ATTRIBUTION.md`).
- **Bench comparison** (NF only): optional `?bench=<point>` plus `GET /api/v1/point/data` history for the chart.

- **Setpoints**: − / + or type a value, in the bar or on the wall thermostat, in °C or °F. A running session gets the change after 0.7 s; the label turns to *active* when the session uses it. The Normal Framework version also has a cooling setpoint for the CDL cooling call.
- **Bench relays** (NF only, optional): see below.

## Bench relays that follow the CDL call

On a **test bench** with a BACnet binary output, the page can energize a relay while the thermostat calls for heating or cooling:

```text
http://<nf-host>:8090/api/v1/apps/static/boptest-twin/index.html?boptest=http://<desktop-ip>:5000&heatRelay=bo.1&coolRelay=bo.2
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
npm test                                            # setpoints, units, relay logic
ARTIFACTS=/tmp/shots node scripts/headless-screenshots.mjs   # four checked screenshots against a mock; CHROME_PATH=... to use an installed Chrome
```

Attribution: [ATTRIBUTION.md](./ATTRIBUTION.md).