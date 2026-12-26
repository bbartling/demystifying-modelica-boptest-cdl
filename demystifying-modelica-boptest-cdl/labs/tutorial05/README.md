# Lesson 5 — Unity / WebGL viewer

[Course home](../../README.md) | [Previous: Lesson 4](../tutorial04/README.md) | [Next: Lesson 6](../tutorial06/README.md)

![Unity viewer with house dashboard](images/unity_dashboard.png)

More tracked screenshots: [drone chase](images/unity_drone.png) · [comfort trend popup](images/unity_trend.png) · [monthly boxplot](images/unity_boxplot.png) · [cold January interior surfaces](images/cold_january_inside_surfaces.png) · [hot July roof](images/hot_july_roof_surfaces.png).

Unity displays the EnergyPlus results. The dashboard distinguishes saved hourly results, hourly replay, and a live EnergyPlus stream. The analytics popup uses saved hourly data. Its CDL setpoint lines are for reference only. The annual playback uses the original 21/24°C schedules and the Lesson 1 all-electric packaged heat pump. Hourly IDF outputs include zone sensible rates and coil/fan electric power. The default live self-test uses native EnergyPlus controls too.

## Run

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial05\run_all.py
~~~

~~~bash
python labs/tutorial05/run_all.py
~~~

The runner reuses the Lesson 1 house IDF if present. Rerun Lesson 1 after changing the house inputs. Lesson 5 then exports geometry and hourly data, checks them against the viewer geometry, and self-tests the seven-day UDP stream. It reports `PASS` only after those checks succeed.

Open `labs\tutorial05\UnityViewer` in Unity Hub and play `Assets\Scenes\Viewer.unity`. Optional builds:

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial05\run_all.py --unity
.\.venv\Scripts\python.exe labs\tutorial05\run_all.py --webgl
~~~

For WebGL, install dependencies and serve the build:

~~~powershell
.\.venv\Scripts\python.exe -m pip install -r labs\tutorial05\requirements.txt
.\.venv\Scripts\python.exe labs\tutorial05\flask_app.py
~~~

Open http://127.0.0.1:5005/. The first click enables sound. In Unity, press **G** for drone flight (WASD, E/Q, Shift); **K** crashes and **R** recovers. **Space** plays or pauses the annual replay. Audio is synthesized at runtime; the scene has no saved AudioListener. Do not edit `Viewer.unity` or `Assets/Materials/*.mat` for this lesson.

## Follow one heating call

This digital twin exercise uses simulated sensors. The [Lesson 4 graph doc](../tutorial04/graph_pipeline/CXF.md) tells you **what is wired to what**. A live message tells you **what happened at a particular simulation time**. Unity receives a copy. Closing the viewer leaves the EnergyPlus and FMU control loop running.

Build the [Lesson 2 FMU](../tutorial02/FMU.md#2a-build) first. In the Unity Editor or desktop player, turn on **Live UDP 8765** before running the command. You can also do the CSV exercise without Unity.

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial03\run_cosim.py --udp 127.0.0.1:8765
Import-Csv labs\tutorial03\energyplus\cosim\cosim.csv |
    Where-Object heating -eq '1' |
    Select-Object -First 1 time,T_in_C,heating,heat_sample_W,heat_mean_W,zone_C
~~~

**Why might the display show heating ON at 22.89°C?** In our January example, the controller saw 20.00°C at the start of the ten-minute step. It called for heat. At 00:20 the room had reached 22.89°C. The message reports the call held during that step alongside the temperature at its end. The controller uses that new temperature for its next decision.

| [JSON message](../tutorial03/run_cosim.py) | What to check |
| --- | --- |
| `source` and `time` | Look for `cdl-cosim` and the simulation timestamp. A replay can show the same time. |
| `cdlHeating` | `ON` is a request. Check the delivered heat separately. |
| `hvacNames` and `heatW` | Find `ZONE ONE` in `hvacNames` and use that position in `heatW`. The end sample was 4,091.5 W. The interval mean in the CSV was 4,555.4 W. Use the mean for energy. |
| `names` and `temps` | Look up `ZONE ONE` again in `names`. The first temperature in our run belonged to the attic. |

**Try scaling it.** If two buildings both have a `ZONE ONE`, how would you keep their readings separate? Include building and zone identifiers, units, source and simulation time. Flag stale or missing samples. This local stream has no path for Unity to write setpoints or schedules.

## Optional Normal Framework Read/Write Bridge (Lesson 8)

`flask_app.py` includes an optional Normal Framework bridge (`nf_bridge.py` + `nf_bar.js`) configured strictly via environment variables (no hardcoded credentials):

- `NF_URL` — Normal Framework console base URL (for example `http://<nf-host>:8090` on the same LAN, or `http://127.0.0.1:18090` through an optional SSH tunnel). [Lesson 10](../tutorial10/README.md) shows the viewer served by Normal Framework itself.
- `NF_TOKEN` (or `NF_USER` / `NF_PASS`) — optional auth if connecting over LAN.
- `NF_APP_ID` (default `cdl-fpt-demo`) and `NF_HOOK_ID` (default `fpt-blast`).

Routes added to `flask_app.py`:

| Route | Purpose |
| --- | --- |
| `GET /api/nf/status` | Read live `cdl-fpt-demo` virtual points from NF's `automation` layer plus latest hook run |
| `POST /api/nf/write` | Trigger `fpt-blast` (`mode`: `heat`, `cool`, `off`, `release`, `schedule` + optional setpoints) and push the updated reading into `/api/live` |
| `POST /api/live/start?mode=nf` | Poll live NF points and stream them directly to the Unity WebGL canvas |

Launch with `$env:NF_URL = "http://127.0.0.1:18090"; python labs/tutorial05/flask_app.py --live nf` and open `http://127.0.0.1:5005/` to use the top **NF Bridge** control bar above the 3D house. The temperatures in that bar come from the hook's simple preview rule, not from EnergyPlus.
