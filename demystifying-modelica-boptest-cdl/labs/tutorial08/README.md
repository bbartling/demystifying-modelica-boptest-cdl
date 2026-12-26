# Lesson 8 — Functional performance testing: CDL, EnergyPlus actuators & Normal Framework hook (optional)

[Course home](../../README.md) | [Previous: Lesson 7](../tutorial07/README.md) | [Next: Lesson 9](../tutorial09/README.md)

**Sources to open in GitHub:** CDL schedule [`models/BlastTest.mo`](models/BlastTest.mo) · EnergyPlus co-simulation runner [`blast.py`](blast.py) · deployable Normal Framework hook + offline test [`normal_hook.js`](normal_hook.js) · NF app package [`nf_app/app.json`](nf_app/app.json) & [`nf_app/deploy_nf.py`](nf_app/deploy_nf.py).

## Run locally (PowerShell)

From the repository root, after the course setup and Buildings 13.0.1 installation:

```powershell
.\.venv\Scripts\python.exe labs/tutorial08/blast.py
node labs/tutorial08/normal_hook.js
```

Lesson 8 is optional. `run_all.py` runs both commands and skips cleanly when OpenModelica, FMPy, Node.js, OpenStudio or EnergyPlus is missing. No field hardware is contacted.

## What this test proves

`blast.py` runs the same FMU schedule three times and prints a verdict for each request.

| Request | Evidence | Verdict |
| --- | --- | --- |
| January heating | 3,452 W of heat reached the room. The compressor used 0 W and the backup electric coil 3,500 W, at −11.9 °C outdoors | **Proven** for heat delivery. It says nothing about the compressor |
| January cooling | The room was at most 15.4 °C, below the 20 °C cooling setpoint. The fan ran, the compressor did not | **Inconclusive**: there was no load |
| July cooling | Compressor 1,599 W against 0 W, room cooling 3,610 W against 0 W, room 25.1 °C against 35.0 °C at the end of the hour | **Proven** against a matched run |

The July run starts the schedule at noon on Jul 18 (33 °C outdoors). Its matched run is identical except that the cooling call is withheld, so both rooms are the same until the call starts. A setpoint readback, a running fan or a change in room temperature alone would not be proof.

![July blast test: the cooling call against the same day with the call withheld](images/blast_july.png)

**Limits.** This is a simulated heat pump with one compressor stage. The test does not show capacity at rated conditions, efficiency, stage order or how a real unit behaves. The model locks the heating compressor out below 2 °C outdoors, so the January case can never test heat-pump heating.

## The January chart in detail

Validated on Windows with OpenModelica 1.26.3 and on Linux with OpenModelica 1.24.4, with Buildings 13.0.1 and EnergyPlus **25.2** (bundled with OpenStudio) against the all-electric `Little House PTHP` (`ZoneHVAC:PackagedTerminalHeatPump`, 5.5 kW DX heat + 3.5 kW supplemental electric heat, 5.0 kW DX cool, 0.28 m³/s design fan). The FMU schedule matched all 144 ten-minute steps, measured supply flow and temperature followed the setpoint-forced heat-pump overrides, and the native thermostat resumed after hour five.

![Blast test — zone air temperature vs heating/cooling actuator overrides (packaged heat pump)](images/blast.png)

*Ten-minute samples for Jan 1 (Chicago). Actuator overrides are active only during hours 0–5; hour 5+ releases control (`reset_actuator`) to the native 21.0 °C / 24.0 °C thermostat.*

| Simulation hours | CDL state (`active / heat / cool`) | Actuator targets (`Heat SP / Cool SP / Avail`) | Observed `Little House PTHP` response (`results/blast.csv`) |
| --- | --- | --- | --- |
| 0–1 | `1 / 0 / 0` (Commanded OFF) | `10 °C / 32 °C / 0.0` | Heat pump OFF; supply flow **0.000 kg/s**; zone drifts **19.9 → 15.7 °C** |
| 1–2 | `1 / 1 / 0` (**Forced Heating**) | `35 °C / 45 °C / 1.0` | Supply air **29.6–33.6 °C** at **0.329 kg/s** (~3.45 kW, all from the backup electric coil); zone rises **17.9 → 23.1 °C** |
| 2–3 | `1 / 0 / 0` (Commanded OFF) | `10 °C / 32 °C / 0.0` | Heat pump OFF; supply flow **0.000 kg/s**; zone coasts **20.8 → 15.5 °C** |
| 3–4 | `1 / 0 / 1` (**Cooling requested**) | `12 °C / 20 °C / 1.0` | Fan runs at **0.329 kg/s**; on Jan 1 Chicago cold air the zone is already **14.5–15.2 °C** (below 20 °C cool SP), so DX cooling stays unloaded and supply tracks **14.8–15.3 °C** (~89 W fan heat) |
| 4–5 | `1 / 0 / 0` (Commanded OFF) | `10 °C / 32 °C / 0.0` | Heat pump OFF; supply flow **0.000 kg/s**; zone coasts **14.4 → 13.8 °C** |
| 5–24 | `0 / 0 / 0` (Relinquished) | `reset_actuator()` on all 3 | Native **21.0 °C / 24.0 °C** thermostat resumes; supply cycles up to **31.3 °C** at **0.329 kg/s** and holds zone at **21.0 °C** |

Compare commanded setpoints and availability against measured supply temperature, mass flow, sensible heating/cooling rates, and outdoor dry-bulb temperature in `results/blast.csv`. Plot points are labeled by interval **start**; add 600 seconds to align with interval-end readings.

---

## EnergyPlus `set_actuator` / `get_actuator` & Sensor Inventory (`Little House PTHP`)

### 1. Actuators driven in `blast.py` (`set_actuator_value` / `get_actuator_value` / `reset_actuator`)

| Component Type | Control Type | Actuator Key | Units | Written in Lesson 8 |
| --- | --- | --- | --- | --- |
| `Zone Temperature Control` | `Heating Setpoint` | `ZONE ONE` | °C | `35.0` (heat), `12.0` (cool), `10.0` (off), released after hour 5 |
| `Zone Temperature Control` | `Cooling Setpoint` | `ZONE ONE` | °C | `45.0` (heat), `20.0` (cool), `32.0` (off), released after hour 5 |
| `Schedule:Constant` | `Schedule Value` | `CDLHeatPumpAvail` | 0–1 | `1.0` (heat/cool), `0.0` (off), released after hour 5 |

Use `ex.get_actuator_value(state, handle)` at any callback to read back the active actuator value EnergyPlus is currently applying (and `ex.reset_actuator(state, handle)` to relinquish control back to the IDF's native schedules/thermostat).

### 2. Sensors read in `blast.py` (`get_variable_value`)

| Output Variable | Key | Units | CSV column |
| --- | --- | --- | --- |
| `Zone Mean Air Temperature` | `ZONE ONE` | °C | `zone_C` |
| `Site Outdoor Air Drybulb Temperature` | `Environment` | °C | `outdoor_C` |
| `System Node Temperature` | `LittleHousePTHPSupplyOutletNode` | °C | `supply_C` |
| `System Node Mass Flow Rate` | `LittleHousePTHPSupplyOutletNode` | kg/s | `flow_kg_s` |
| `Zone Air System Sensible Heating Rate` | `ZONE ONE` | W | `heat_W` |
| `Zone Air System Sensible Cooling Rate` | `ZONE ONE` | W | `cool_W` |
| `Zone Packaged Terminal Heat Pump Electricity Rate` | `Little House PTHP` | W | `unit_electric_W` |
| `Heating Coil Electricity Rate` | `LittleHousePTHPDXHeatCoil`, `LittleHousePTHPSuppHeatCoil` | W | `heat_compressor_W`, `backup_heat_W` |
| `Cooling Coil Electricity Rate`, `Cooling Coil Runtime Fraction` | `LittleHousePTHPCoolCoil` | W, fraction | `cool_compressor_W`, `cool_runtime` |

### 3. Complete discoverable `Little House PTHP` actuator catalog (`list_available_api_data_csv`)

EnergyPlus exposes **253 actuators** on the little-house PTHP model (146 non-surface HVAC/zone/schedule/node actuators plus 107 envelope surface actuators). The HVAC-relevant groups for `Little House PTHP` are:

| Subsystem | Component Type | Available Control Types | Key(s) | Units |
| --- | --- | --- | --- | --- |
| **Zone Thermostat** | `Zone Temperature Control` | `Heating Setpoint`, `Cooling Setpoint` | `ZONE ONE` | °C |
| **Schedules** | `Schedule:Constant` / `Schedule:Compact` | `Schedule Value` | `CDLHEATPUMPAVAIL`, `HEATING SETPOINT`, `COOLING SETPOINT`, `COILALWAYSON`, `ZONE ONE THERMOSTAT SCHEDULE` | — |
| **Supply Fan** | `Fan` | `Fan Air Mass Flow Rate`, `Fan Pressure Rise`, `Fan Total Efficiency`, `Fan Autosized Air Flow Rate` | `LITTLEHOUSEPTHPSUPPLYFAN` | kg/s, Pa, fraction, m³/s |
| **DX Heating Coil** | `Coil:Heating:DX:SingleSpeed` | `Frost Heating Capacity Multiplier`, `Frost Heating Input Power Multiplier` | `LITTLEHOUSEPTHPDXHEATCOIL` | multiplier |
| **DX Cooling Coil** | `Coil:Cooling:DX:SingleSpeed` | `Autosized Rated Air Flow Rate`, `Autosized Rated Sensible Heat Ratio`, `Autosized Rated Total Cooling Capacity` | `LITTLEHOUSEPTHPCOOLCOIL` | m³/s, W/W, W |
| **PTHP Air Nodes** | `System Node Setpoint` | `Temperature Setpoint` (min/max), `Humidity Ratio Setpoint` (min/max), `Mass Flow Rate Setpoint` (min/max) | `LITTLEHOUSEPTHPSUPPLYOUTLETNODE`, `LITTLEHOUSEPTHPAIRINLETNODE`, `LITTLEHOUSEPTHPFANOUTLETNODE`, `LITTLEHOUSEPTHPCOOLOUTLETNODE`, `LITTLEHOUSEPTHPDXHEATOUTLETNODE`, `LITTLEHOUSEPTHPOAMIXEDNODE`, `LITTLEHOUSEPTHPOAINNODE`, `LITTLEHOUSEPTHPEXHAUSTNODE`, `NODE 1` | °C, kg/kg, kg/s |
| **Performance Curves** | `Curve` | `Curve Result` | `LH_HEATCAPFT`, `LH_HEATEIRFT`, `LH_COOLCAPFT`, `LH_COOLEIRFT`, `LH_PLFHEAT`, `LH_PLFCOOL` (and `*FFF`) | — |
| **Internal Loads & Weather** | `Lights`, `ElectricEquipment`, `Zone Infiltration`, `Weather Data` | `Electricity Rate`, `Air Exchange Flow Rate`, `Outdoor Dry Bulb`, `Outdoor Relative Humidity`, etc. | `LIGHTS 1`, `ELECTRIC EQUIPMENT 1`, `SPACE INFILTRATION DESIGN FLOW RATE 1`, `ATTIC VENTING`, `Environment` | W, m³/s, °C, % |

Re-dump the live CSV from EnergyPlus at any time:

```python
raw = api.exchange.list_available_api_data_csv(state).decode("utf-8")
print("\n".join(ln for ln in raw.splitlines() if ln.startswith("Actuator,")))
```

---

## Step 1 — Read the CDL (`models/BlastTest.mo`)

Open [`models/BlastTest.mo`](models/BlastTest.mo). Elapsed seconds enter five threshold blocks (`3599.5`, `7199.5`, `10799.5`, `14399.5`, `17999.5`); two `And` blocks define mutually exclusive heating and cooling windows. The half-second offsets make integer-second boundaries unambiguous on the 600-second grid. The `active` output distinguishes commanded OFF from relinquished control.

## Step 2 — Boiled-down JS → Real Normal Framework Hook (`normal_hook.js`)

Open [`normal_hook.js`](normal_hook.js) (identical to [`nf_app/hooks/fpt_blast.js`](nf_app/hooks/fpt_blast.js)). It shows the complete path from CDL to a real deployable Normal Framework 3.10.x hook:

1. **CDL → JS (`stepBlast(elapsed)`):** Five threshold comparisons and two logical `&&` expressions matching `BlastTest.mo` bit-for-bit across all 144 ten-minute steps.
2. **CDL → Heat-Pump Targets (`cdlOperatingSetpoints(heating, cooling, active)`):** Same forcing setpoints as `labs/heat_pump_idf.py` (`35/45 °C` heat, `12/20 °C` cool, `10/32 °C` off, `21/24 °C` native release).
3. **Normal Framework Hook Entrypoint:**
   ```js
   module.exports = async ({ points, sdk, groupVariables, globalVariables, config, args }) => { ... }
   ```
   Triggered on demand (`MODE_ON_REQUEST`, `minInstances: 0`, 64 MiB limit — zero idle RAM and no cron loop). Writes **only** to its 9 declared virtual `globalVariables` points in NF's `automation` layer (`fpt_active`, `fpt_heating`, `fpt_cooling`, `fpt_heat_setpoint_c`, `fpt_cool_setpoint_c`, `fpt_hp_avail`, `fpt_zone_temp_c`, `fpt_supply_temp_c`, `fpt_elapsed_s`) — never touching real BACnet field equipment.
4. **Offline Self-Test Harness:** Running `node labs/tutorial08/normal_hook.js` verifies all 144 schedule steps, setpoint mutual exclusion, and executes the real NF hook entrypoint against an in-memory mock `{ sdk, globalVariables, args }` context.

## Step 3 — Deploy to Normal Framework & Connect the Unity Viewer

Deploy the self-contained `cdl-fpt-demo` package from your workstation (never run builds on a Pi) using environment variables (no hardcoded credentials):

```powershell
# On the same LAN no tunnel is needed: set NF_URL to http://<nf-host>:8090 and skip this command.
# From elsewhere, over an SSH tunnel:
ssh -N -L 18090:127.0.0.1:8090 <pi-user>@<pi-ip>

# In another terminal on your PC:
$env:NF_URL = "http://127.0.0.1:18090"
.\.venv\Scripts\python.exe labs\tutorial08\nf_app\deploy_nf.py --test
```

**What the hook's temperatures are.** The hook cannot run EnergyPlus. `fpt_zone_temp_c` and `fpt_supply_temp_c` come from a simple preview rule: each heating call raises the room by up to 1.2 °C, and the supply air is fixed at 32.0 °C for heating and 14.5 °C for cooling. Use them to check commands and wiring. For EnergyPlus results, run `blast.py`.

Once deployed, open the Normal Framework console (`http://<nf-host>:8090/apps/cdl-fpt-demo`) to inspect `/hooks/fpt_blast.js` and its live virtual points directly inside Normal Framework.

To tie the [Lesson 5 Unity WebGL viewer](../tutorial05/README.md) to the live Normal Framework hook (read & write):

```powershell
$env:NF_URL = "http://127.0.0.1:18090"
.\.venv\Scripts\python.exe labs\tutorial05\flask_app.py --live nf
# Open http://127.0.0.1:5005/ and use the top NF Bridge bar (Heat Blast / Cool Blast / Off / Release / Write SP)
```

## Digital-twin cadence note

| Mode | Cadence | What runs |
| --- | --- | --- |
| **Overnight replay** | Once per day | Batch EnergyPlus over yesterday's weather and meter logs; compare against measured kWh and zone temperatures. |
| **Rolling replay** | Hourly or 15-minute | Re-initialize or step a short horizon with recent measurements; compare predicted vs actual drift. |

Lesson 8's timed blast is a *commissioning* harness exercising the same coupling you reuse for either cadence: measured or scheduled inputs in, actuators and interval energy out, then parity checks in Normal Framework before trusting live equipment.

## Next

[Lesson 9 — BOPTEST Docker + Flask + Unity digital twin](../tutorial09/README.md) · [Lesson 14 — EnergyPlus twin container](../tutorial14/README.md) (same actuators over HTTP)
