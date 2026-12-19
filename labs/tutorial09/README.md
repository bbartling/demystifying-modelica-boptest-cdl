# Lesson 9 — Virtual commissioning with CDL and EnergyPlus (optional)

[Course home](../../README.md) | Prerequisites: [Lesson 3](../tutorial03/README.md), [Lesson 4](../tutorial04/README.md).

**Sources to open in GitHub:** CDL schedule [`models/BlastTest.mo`](models/BlastTest.mo) · co-simulation runner [`blast.py`](blast.py) · offline Normal Framework reference [`normal_hook.js`](normal_hook.js). The tracked NF hook generated from the thermostat graph lives in [Lesson 4 `normal_hook.js`](../tutorial04/normal_hook.js); Lesson 9’s hook is a handwritten parity check for the blast schedule, not pybog/OBC output.

## Run locally (PowerShell)

From the repository root, after the course setup and Buildings 13.0.1 installation:

```powershell
.\.venv\Scripts\python.exe labs/tutorial09/blast.py
node labs/tutorial09/normal_hook.js
```

Lesson 9 is optional. `run_all.py` runs both commands and skips cleanly when OpenModelica, FMPy or Node.js is missing. No hardware is contacted.

## What the blast chart proves

Validated on Windows with OpenModelica 1.26.3, Buildings 13.0.1, and EnergyPlus **25.2** (bundled with OpenStudio). The FMU schedule matched all 144 ten-minute steps; measured supply flow and temperature followed both overrides; the native thermostat resumed after hour five.

![Blast test — zone air temperature vs heating/cooling actuator overrides (packaged heat pump)](images/blast.png)

*Ten-minute samples for the first day. Actuator overrides are active only during the windows below; hour 5+ releases control to the native heating setpoint (21.0 °C).*

| Simulation hours | Actuator override | What you should see on the chart |
| --- | --- | --- |
| 0–1 | None (native thermostat) | Zone drifts toward the heating setpoint from the cold start |
| 1–2 | **Heating** — 0.263 kg/s supply at **40 °C** | Zone rises from about **15.6 °C** toward **~25.0 °C** under forced warm air |
| 2–3 | None | Short coast while overrides are off |
| 3–4 | **Cooling** — same flow at **12 °C** | Zone drops to about **~13.5 °C** under forced cool air |
| 4–5 | None | Recovery begins as overrides end |
| 5–24 | Relinquished — native thermostat | Zone settles back toward **21.0 °C** without FMU-driven supply |

Compare commanded vs measured mass flow and supply temperature, interval sensible heating/cooling rate, and outdoor air temperature in `results/blast.csv`. Plot points are labeled by interval **start**; add 600 seconds to align with interval-end readings.

## Step 1 — Read the CDL

Open [`models/BlastTest.mo`](models/BlastTest.mo). Elapsed seconds enter five threshold blocks; two AND blocks define mutually exclusive heating and cooling windows. The half-second offsets make the integer-second boundary unambiguous on the 600-second grid. The active output distinguishes commanded OFF from relinquished control.

| Hours | Active | Heat | Cool |
|---|---|---|---|
| 0–1 | true | false | false |
| 1–2 | true | true | false |
| 2–3 | true | false | false |
| 3–4 | true | false | true |
| 4–5 | true | false | false |
| 5–24 | false | false | false |

## Step 2 — FMU and virtual plant

[`blast.py`](blast.py) compiles the CDL with OpenModelica into an FMI 2 co-simulation FMU. It reuses Lesson 3's house preparation and EnergyPlus discovery. After warmup, the begin-zone-timestep callback sets elapsed time, advances the FMU once per 600 seconds, checks its Boolean outputs against an independent schedule, and writes the same thermostat setpoint and `CDLHeatPumpAvail` actuators as Lesson 3. The end-zone-timestep callback records sensor values. After hour five all overrides are released to the native thermostat, not the Lesson 3 FMU.

Read the [runtime API](https://energyplus.readthedocs.io/en/stable/runtime.html) and [data exchange API](https://energyplus.readthedocs.io/en/stable/datatransfer.html).

## Step 3 — Inspect results

Expected files in `results/`: `BlastTest.fmu`, `blast.csv`, `blast.png`, EnergyPlus diagnostics. Expect 144 rows, six heat commands, six cool commands, no overlap. The runner checks command counts, not physical delivery. Inspect the error file. Verify heat/cool delivery and explain any clipping or unexpected response.

Full output here means the heat pump runs with Lesson 3 forcing setpoints and availability while the CDL schedule is active. Supply temperature comes from DX coils and fan physics, not a prescribed IdealLoads outlet. Callback rate samples are not interval-integrated energy; use SQL timestep energy outputs for energy calculations.

A copy of the chart for the README lives at [`images/blast.png`](images/blast.png); regenerating the run overwrites `results/blast.png`.

## Step 4 — Study deployment representations

[`normal_hook.js`](normal_hook.js) is a handwritten offline reference, not generated OBC output. Run its Node assertions. Compare the five thresholds and two AND blocks with the CDL. For actual NF OBC and pybog translation follow Lesson 4's modelica-json/CXF setup, substituting `BlastTest.mo` in the exporter and inspecting the exported graph before translation. Verify that the threshold and AND blocks are supported; do not substitute the thermostat fixture or claim an unsupported block works. Compare each translated output against the 144-point schedule, including exact transitions and release. Real NF hook and Niagara BOG generation/import are follow-up validation tasks, not completed by this runner.

## Digital-Twin Replay Cadence: Nightly Batch vs. Rolling Shadow Twin

Operators usually pick one of two patterns (often both on the same campus):

**Nightly 24-hour fast replay.** At midnight, pull yesterday’s weather file and BAS trend exports (zone temps, flows, setpoints, metered kWh). Run one full-day EnergyPlus replay in seconds—not a process that stays open all week. Compare measured vs. simulated zone curves and daily electricity; roll up **RMSE** and **MBE** for drift detection, fault screening, and M&V. This is the low-ops default: no long-lived simulation to babysit, and easy to automate from the same `blast.csv`-style tables this lesson writes.

**Rolling 10–15 minute shadow twin.** Every 10–15 minutes, re-seed a short warm-up window (for example the last 6–24 hours of real BAS data so thermal mass is right), then step the twin forward one control interval. Worth the extra moving parts when you need **live MPC**, **TOU pre-cooling**, or **virtual sensors** on equipment you cannot instrument. Still archive a **daily RMSE/MBE** at midnight so batch and rolling views stay aligned.

Lesson 9’s timed blast is a *commissioning* harness, not either cadence by itself—but it exercises the same coupling you would reuse: measured or scheduled inputs in, actuators and interval energy out, then parity checks before you trust overnight or rolling replay.

## Step 5 — Digital twin versus real building

For a larger AHU/VAV building, map each zone, supply/return sensor, airflow and actuator to stable semantic identifiers. Run the twin with measured outdoor weather, initial conditions, occupancy/internal gains and the same authorized test commands. Align timestamps, units, sensor locations and sample windows. Compare measured and predicted zone/SAT/airflow curves, temperature rise and recovery slope, bias and RMSE. Keep a separate validation test if fitting UA or thermal capacitance with SciPy. A residual is evidence to investigate, not proof of a fault.

Never deploy this timed blast directly to an occupied building. A real commissioning harness requires explicit authorization, equipment/occupancy limits, interlocks, abort conditions, command leases, override priority and guaranteed relinquishment. Test heating and cooling separately when appropriate. The offline schedule has no live safety supervisor.

## Local acceptance checklist

- Compile the FMU and confirm the schedule at every 600-second boundary.
- Confirm actual supply airflow and temperature during both blasts, and no forced airflow during OFF windows.
- Confirm native thermostat resumes after hour five (see chart above).
- Inspect plots and EnergyPlus diagnostics; repeat with summer weather as a follow-up.
- Verify JS parity and actual OBC/pybog export before claiming cross-platform equivalence.

Not validated against real equipment.