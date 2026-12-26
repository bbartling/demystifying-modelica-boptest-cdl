# Lesson 9 — BOPTEST Docker + Flask + Unity digital twin (optional)

[Course home](../../README.md) | [Previous: Lesson 8](../tutorial08/README.md) | [Next: Lesson 10](../tutorial10/README.md)

**Files:** BOPTEST REST client [`boptest_client.py`](boptest_client.py) · Lesson 2 CDL thermostat in Python [`cdl_thermostat.py`](cdl_thermostat.py) · heat-pump point map and supervisor [`heat_pump_case.py`](heat_pump_case.py) · baseline vs CDL runs [`simulate.py`](simulate.py) · Flask bridge [`flask_app.py`](flask_app.py) · viewer control bar [`boptest_bar.js`](boptest_bar.js) · BOPTEST stack [`docker-compose.yml`](docker-compose.yml).

## Purpose

Run the course thermostat the way [IBPSA BOPTEST](https://github.com/ibpsa/project1-boptest) is meant to be used: a published test case served by the upstream BOPTEST Docker service, controlled only through its REST API, and scored with BOPTEST KPIs. The [Lesson 5 Flask app and Unity WebGL viewer](../tutorial05/README.md) become the digital-twin front end. Nothing here replaces BOPTEST or imitates it.

## Which building?

BOPTEST ships fixed benchmark buildings; you cannot upload the course EnergyPlus house without building a custom test case (Modelica/Spawn model, signal exchange blocks, FMU compile, KPI files). The closest published match to the little heat-pump house is **`bestest_hydronic_heat_pump`**: a single-zone BESTEST 900 dwelling (12 x 16 m) with an air-source heat pump and radiant floor heating, written in Modelica (IDEAS library) and compiled to an FMU. It heats only, uses Brussels weather, and has its own PI baseline controller on the zone operative temperature setpoint.

| | Course little house (Lessons 0–8) | BOPTEST `bestest_hydronic_heat_pump` |
| --- | --- | --- |
| Physics | EnergyPlus 26.1, PTHP air-to-air heat pump | IDEAS Modelica FMU, air-source heat pump + floor heating |
| Weather | Chicago TMY3 | Brussels |
| Control interface | EnergyPlus `set_actuator` / `get_actuator` | REST `POST /advance/{testid}` with overwrite inputs |
| Writable controls | heating/cooling setpoints, heat pump availability | `oveTSet_u` (zone operative setpoint, 278.15–308.15 K), `oveHeaPumY_u`, `ovePum_u`, `oveFan_u`, each with `_activate` |
| Scoring | Lesson checks | `GET /kpi/{testid}`: `ener_tot`, `tdis_tot`, `cost_tot`, `emis_tot`, `pele_tot` |

So the comparison is *same controller logic, different building and interface*, not a byte-identical replay of the EnergyPlus house.

## What comes from earlier lessons, what BOPTEST owns

| From earlier lessons | Owned by BOPTEST |
| --- | --- |
| Lesson 2 CDL thermostat logic: two hysteresis blocks, ±0.5 K band ([`HeatingThermostat.mo`](../tutorial02/models/HeatingThermostat.mo)), ported line for line to [`cdl_thermostat.py`](cdl_thermostat.py) and tested step by step against a trace of the compiled FMU | Test case selection, FMU simulation, weather, baseline controller |
| `labs/house.json` setpoints 21 °C heating / 24 °C cooling | Scenario days (`peak_heat_day`, `typical_heat_day`), initialization |
| Lesson 5 house geometry; default [`energyplus-twin/viewer`](../../../energyplus-twin/viewer/) React Three Fiber twin; legacy Unity at `/unity/` | KPI calculation and result storage |
| Lesson 8 idea of forcing and releasing supervisory points | Overwrite semantics (`_activate` 1 = override, 0 = release) |

The supervisor maps the CDL heating call onto BOPTEST's setpoint overwrite: heating ON writes 21 °C, heating OFF writes a 16 °C setback, both with `oveTSet_activate = 1`. `baseline` mode releases the overwrite (`oveTSet_activate = 0`). The CDL cooling call is computed and shown, but this test case has no cooling equipment, so the bridge reports cooling as `unsupported`. A missing BOPTEST value stays missing in the CSV and the viewer; it is never replaced by 0.

## 1. Start BOPTEST in Docker (Windows + Docker Desktop / WSL2, or Linux)

~~~powershell
cd labs\tutorial09
git clone --depth 1 --branch v0.9.0 https://github.com/ibpsa/project1-boptest.git boptest
docker compose up -d --build
docker compose --profile provision run --rm provision
curl.exe http://127.0.0.1:5000/version
~~~

~~~bash
cd labs/tutorial09
git clone --depth 1 --branch v0.9.0 https://github.com/ibpsa/project1-boptest.git boptest
docker compose up -d --build
docker compose --profile provision run --rm provision
curl http://127.0.0.1:5000/version
~~~

Expected: `{"status":200,...,"payload":{"version":"0.9.0"}}`. The first build downloads several GB (the worker image is about 3.5 GB), which is why this runs on the desktop or WSL2 host and not on a 1 GB Raspberry Pi such as BOSSPI. The compose file builds the unmodified upstream images; it only swaps the MinIO images for the public NREL/NLR Alfalfa mirror, because the `minio/minio` images named by upstream v0.9.0 are no longer publicly pullable. `boptest/` is gitignored.

No Docker? The public service `https://api.boptest.net` speaks the same API; pass `--url https://api.boptest.net`. It can leave a session queued for a long time when busy.

## 2. Baseline vs CDL thermostat

~~~powershell
python -m pip install flask
.\.venv\Scripts\python.exe labs\tutorial09\simulate.py --plot
~~~

Measured on the local Docker service (BOPTEST 0.9.0, `peak_heat_day`, 1 day, 900 s step):

| Mode | Zone min °C | Zone max °C | `ener_tot` kWh/m² | `tdis_tot` Kh/zone |
| --- | --- | --- | --- | --- |
| BOPTEST baseline | 20.34 | 21.42 | 0.322 | 0.770 |
| Lesson 2 CDL supervisor | 20.41 | 21.59 | 0.285 | 1.457 |

![BOPTEST heat-pump house: baseline controller vs Lesson 2 CDL thermostat](images/boptest_cdl_vs_baseline.png)

*Zone operative temperature and heat-pump electrical power for the peak heating day. The baseline PI controller modulates the heat pump and uses its own night setback (baseline setpoint 15 °C during the day hours shown in the CSV). The CDL supervisor switches the setpoint between 21 °C and 16 °C with a ±0.5 K hysteresis, so the heat pump cycles fully on and off. CSV files go to the gitignored `results/` folder.*

## 3. Digital twin through Flask (React Three Fiber default, Unity legacy)

Build the viewer once (`cd energyplus-twin/viewer && npm ci && npm run build`), then:

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial09\flask_app.py
# open http://127.0.0.1:5009/ — Start / Step / Play control BOPTEST directly
# legacy Unity + original overlay: http://127.0.0.1:5009/unity/
~~~

Flask keeps one BOPTEST session, advances it once per wall second (15 simulated minutes per step), applies the CDL supervisor, and maps each sample to zone temperature, outdoor air, heat-pump power and CDL calls. The default page is the minimal R3F twin ([`energyplus-twin/viewer/README.md`](../../../energyplus-twin/viewer/README.md)); the Lesson 5 Unity WebGL build is unchanged and still available at `/unity/` for readers following the original Unity lesson. `--boptest https://api.boptest.net` uses the public service.

REST calls used, all upstream BOPTEST 0.9: `GET /version`, `POST /testcases/{tc}/select-async`, `GET /status/{testid}`, `PUT /scenario/{testid}`, `PUT|GET /step/{testid}`, `GET /inputs/{testid}`, `GET /measurements/{testid}`, `POST /advance/{testid}`, `GET /kpi/{testid}`, `PUT /results/{testid}`, `PUT /stop/{testid}`.

The viewer page uses the shared overlay [`twin_ui.js`](twin_ui.js), the same header, controls and telemetry cards as the
Lesson 10 Normal Framework app. It shows the BOPTEST twin zone temperature, heating setpoint, outdoor temperature and
heat-pump power. Lesson 9 has no Normal Framework or bench controller, so the bench sensor card says
"No live bench sensor configured".

## Course runner

`python labs/tutorial09/run_all.py` runs the baseline and CDL simulations when BOPTEST answers at `BOPTEST_URL` (default `http://127.0.0.1:5000`). Without BOPTEST it checks the lesson files and prints `SKIP`.

## Next

[Lesson 10 — Normal Framework serves the Unity twin, `boptest-sdk` audit, FPT and the split-host bench](../tutorial10/README.md)
