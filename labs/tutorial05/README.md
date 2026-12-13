# Lesson 05 — Unity as a front end for EnergyPlus and OpenStudio (concept lesson, optional)

[Course home](../../README.md) | [Previous: Lesson 04](../tutorial04/README.md)

## Learning objectives

Lessons 00 to 04 read EnergyPlus results as numbers and plots. This optional lesson puts the same Lesson 01 house into a game engine so you can walk around it and watch it heat and cool over a year. It is a concept lesson: the point is the architecture, not the graphics. By the end you should be able to:

- explain which layer does what: **EnergyPlus does the physics, the OpenStudio SDK edits and validates the model and writes the IDF, and Unity is only the viewer and front end**;
- explain why OpenStudio is still needed in the middle even when a nicer 3D tool sits on top;
- export EnergyPlus geometry (zones, surfaces, windows) from an IDF to JSON in world coordinates;
- export hourly zone air and inside surface temperatures from `eplusout.sql` to a compact binary file;
- run EnergyPlus through its Python API and stream values to another program while it simulates;
- call the OpenStudio SDK from C#, the language Unity scripts are written in.

There is no Modelica here. You need Lesson 01's house; `run_all.py` runs Lesson 01 first if it is missing.

![Inside surface temperatures at the coldest January hour](images/cold_january_inside_surfaces.png)

*The Lesson 01 house in Unity with the attic and ceiling hidden, coloured by inside surface temperature at the coldest January hour in the weather file (Jan 7, 06:00-07:00, -22.6 °C outdoors): window 4.6 °C, door 9.5 °C, walls about 15.2 °C, floor 17.1 °C, while the room air is held at 21.0 °C.*

| House dashboard | Drone fly-around |
|---|---|
| ![Orbit view of the house with the house dashboard at the coldest January hour](images/unity_dashboard.png) | ![The procedural quadcopter over the house roof, with the dashboard](images/unity_drone.png) |
| **Zone temperature trend (T)** | **Box plot (B)** |
| ![BAS-style zone air temperature trend with setpoint, deadband, heating shading and the playback cursor](images/unity_trend.png) | ![Box-and-whisker summary of zone air, outdoor air and delivered heat for the whole year](images/unity_boxplot.png) |

*Real captures from a Windows build of this viewer (1920 x 1080), all at the coldest January hour. Section 4.4 explains the analytics popups and how these four images are regenerated.*

## Directory checklist — before and after running

~~~text
tutorial05/
  README.md
  run_all.py           runs the steps below and prints PASS lines
  lesson05_paths.py    finds the OpenStudio CLI, its bundled EnergyPlus, the weather file and Unity
  make_viewer_idf.py   copies the Lesson 01 house IDF and adds hourly outputs (full year + a Jan 1-7 copy)
  export_geometry.py   IDF -> geometry.json (zones, surfaces, windows, world coordinates)
  export_results.py    eplusout.sql -> results_meta.json + float32 .bin files
  live_stream.py       EnergyPlus Python API -> JSON over UDP to Unity, with --selftest
  build_viewer.py      optional: Unity batch mode build of the scene + screenshots
  build_webgl.py       optional: headless Unity WebGL build into webgl/ (section 4.2)
  flask_app.py         optional: serves the WebGL build and the /api/live feed (section 4.2)
  requirements.txt     Flask, for flask_app.py
  csharp_probe/        optional: OpenStudio SDK from C# (loads house.osm, lists zones, translates to IDF)
  images/              two screenshots used in this README
  UnityViewer/         Unity 6 project (URP): Assets, Packages and ProjectSettings only
    Assets/Scripts/          BuildingLoader, Triangulator, ResultsPlayer, CameraRig, LiveClient, SimDotsHud, ProceduralDrone, DroneAudioSynth, ViewerAudio, AnalyticsPopup, ScreenshotDirector, ...
    Assets/Plugins/WebGL/    EPViewerAudioUnlock.jslib (browser audio resumes on the first click or key)
    Assets/Scripts/Editor/   ViewerSceneBuilder (Tools > EnergyPlus > Build Viewer Scene), WebGLBuilder (Tools > EnergyPlus > Build WebGL)
    Assets/Scenes/Viewer.unity
~~~

After `run_all.py` (and `build_viewer.py`), these generated files also exist. Git ignores them.

~~~text
tutorial05/
  energyplus/house_viewer.idf  house_live.idf  output/eplusout.sql ...  live_output/ ...
  results/screenshots/*.png  unity_build.log  unity_webgl.log  flask_live_stream.log
  webgl/index.html  Build/  TemplateData/  StreamingAssets/   (build_webgl.py)
  UnityViewer/Assets/StreamingAssets/geometry.json  results_meta.json  results_*.bin
  UnityViewer/Library/  Temp/  Logs/  UserSettings/   (Unity's caches)
  csharp_probe/bin/  obj/
~~~

## 1. Why three layers? The architecture

~~~text
 Unity (C#)                    OpenStudio SDK (C++, with C#, Python, Ruby bindings)      EnergyPlus
 ----------                    ----------------------------------------------------      ----------
 3D view, walk-through,  --->  model editing, validity checks, measures,          --->  heat balance,
 clicking, sliders,            standards libraries, translation OSM -> IDF               HVAC, weather,
 colouring by results    <---  results (SQL) back through the same SDK            <---  eplusout.sql
~~~

**EnergyPlus** does the physics: the surface heat balances, the zone air heat balance, the HVAC and the weather. It reads an IDF and writes results. It has no idea what the building looks like on screen.

**Unity** is a game engine. It is very good at the parts EnergyPlus and OpenStudio are not: real-time 3D, lighting, cameras, walking through a space, clicking on things, sliders and animation. In this lesson Unity knows nothing about building physics. It draws polygons and colours them with numbers that EnergyPlus computed. Lesson 4 can feed those numbers live: its co-simulation sends the same UDP JSON this viewer already reads (`--udp 127.0.0.1:8765`), with the CDL thermostat in the loop. Replaying the stored year does not need that stream.

**OpenStudio** sits in the middle, and it is the part that is easy to underestimate. Why not let Unity write the IDF directly?

- EnergyPlus has thousands of input object types, and each one has its own fields, units, limits, defaults and rules about which other objects it must reference. Writing valid IDF by hand for anything bigger than the Lesson 00 box is slow and fragile.
- OpenStudio checks that a model makes sense before EnergyPlus ever sees it: spaces and zones that are enclosed, surfaces that match their neighbours, HVAC loops whose components are connected, schedules and constructions that exist.
- It translates the model (`.osm`) into a working IDF, filling in the many objects EnergyPlus needs that a user never thinks about (Lesson 01's house translates to 77 IDF objects).
- It brings measures (scripted model changes such as "add a window" or "swap the HVAC system") and libraries of standard constructions, schedules and code baselines.

That is years and thousands of hours of building-science software work. A Unity front end should reuse it, not rewrite it.

The useful fact that makes this practical: **the OpenStudio SDK has C# bindings, and Unity scripts are C#.** A Unity app can load an `.osm` with the SDK, let you drag a wall or resize a window in 3D, call the SDK to apply and validate the change, ask it to write the IDF, run EnergyPlus, and colour the results. Unity does the screens and the 3D interaction; the SDK does the editing and validation; EnergyPlus does the physics. Section 6 shows the SDK running from C# on this house.

What this lesson builds is the read-only half of that loop (IDF and SQL into Unity), plus a live stream from a running simulation and the C# SDK probe. Editing the model from Unity is left as the next step.

## 2. Requirements

Everything from Lesson 01 (Python, EnergyPlus 26.1 for the Chicago weather file, OpenStudio SDK 3.11.0). The house IDF is written by OpenStudio 3.11.0 for EnergyPlus 25.2, so this lesson runs it with the EnergyPlus that ships inside OpenStudio (`C:\openstudio-3.11.0\EnergyPlus`), which also contains the `pyenergyplus` Python API used for the live stream.

Optional:

| Tool | Used for | Tested with |
| --- | --- | --- |
| [Unity Hub](https://unity.com/download) and Unity 6 with the Universal Render Pipeline | the viewer | Unity 6000.4.6f1, URP 17.4.0, Input System 1.19.0 |
| [.NET SDK](https://dotnet.microsoft.com/download) | the C# OpenStudio probe | .NET SDK 10.0.300 |

Set `UNITY_EXE` if Unity is not under `C:\Program Files\Unity\Hub\Editor`, and `LESSON05_ENERGYPLUS_DIR` to use a different EnergyPlus 25.2 install.

## 3. Run it

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial05\run_all.py              # EnergyPlus, exports, live self-test
.\.venv\Scripts\python.exe labs\tutorial05\build_viewer.py         # optional: Unity batch build + screenshots
git status --short                                                 # should print nothing
~~~

What passing looks like on the reference machine (Python 3.14, OpenStudio 3.11.0 with EnergyPlus 25.2, Unity 6000.4.6f1):

~~~text
EnergyPlus finished in 3.5 s; ... Completed Successfully-- 5 Warning; 0 Severe Errors
Geometry: 2 zones, 13 surfaces {'Ceiling': 1, 'Door': 1, 'Floor': 2, 'Roof': 2, 'Wall': 6, 'Window': 1}, 0 shading, north axis 0 deg
Results: 2 zones, 13 surfaces, 8760 hours
  Coldest January hour: index 150, Jan 07 06:00-07:00, outdoor -22.6 C; ATTIC -23.4 C, ZONE ONE 21.0 C; ...
  Hottest July 15:00-16:00 hour: index 4791, Jul 19 15:00-16:00, outdoor 34.3 C; ATTIC 43.0 C, ZONE ONE 24.0 C; ...
  Coldest zone air in January: ATTIC -23.55 C at Jan 08 06:00-07:00
  Warmest zone air in summer: ATTIC 59.56 C at Aug 21 11:00-12:00
  Coldest inside surface in January: ROOFSOUTH -25.34 C at Jan 08 06:00-07:00
PASS: 2 zones and 13 surfaces each have 8760 hourly values
EnergyPlus exit code 0; sent 672 messages in 0.5 s; ...
Self-test listener received 672 of 672 messages; last Jan 07 24:00
PASS: live stream self-test
PASS: Lesson 5 complete.
~~~

`run_all.py` took about 11 s. `build_viewer.py` took 20 s once Unity had imported the project; the very first open imports the packages and takes several minutes. On that first import Unity 6000.4.6f1 logged two `error CS0246` lines from inside the Shader Graph package cache, not from the lesson scripts; the next run compiled with 0 errors and 0 warnings. If `build_viewer.py` fails on a first import, run it again.

## 4. Open the viewer

1. In Unity Hub choose **Add > Add project from disk** and pick `labs\tutorial05\UnityViewer`. Open it with Unity 6 (6000.4.6f1 was used; a newer 6000.x should work).
2. Open `Assets/Scenes/Viewer.unity` and press **Play**. The house is built at Play from `StreamingAssets/geometry.json`, so run `run_all.py` first. If the scene is missing, use **Tools > EnergyPlus > Build Viewer Scene**.
3. Controls: left-drag orbits, right-drag pans, the wheel zooms, a click selects a surface. **F** toggles a walk mode (WASD, Q/E down and up, Shift to run, drag to look). **Space** plays the year, the arrow keys step an hour (Shift: a day), **H** hides roofs and ceilings, **U** hides the attic, **C** switches between zone air and inside-face temperature colouring, **G** toggles the drone fly-around camera (section 4.3), **T** and **B** open the trend and box plot popups (section 4.4, **Esc** closes them), **Tab** hides the panels. The left panel and the thermostat card scale up with the window and with monitor DPI.

The panel shows the date and hour, the outdoor temperature, a slider over all 8,760 hours, play/pause and speed buttons, **Cold** and **Hot** buttons that jump to the two hours above, and a legend: purple below 0 °C, blue cold, green for 20-24 °C, yellow to red hot. Selecting a surface shows its zone's air temperature, the surface's inside-face temperature, the ideal-loads heating and cooling rate and a sparkline of the past seven days. In inside-face mode, both visible sides of a mesh use the EnergyPlus inside-face result; the exterior view does not display an outside-face temperature.

![The house from the south on the hottest July afternoon](images/hot_july_roof_surfaces.png)

*Jul 19, 15:00-16:00, 34.3 °C outdoors, coloured by inside-face temperature (including on the visible exterior side): roof planes 43.7-44.5 °C, attic air 43.0 °C, room walls about 27.4 °C, the south window 31.0 °C, room air held at 24.0 °C.*

### Live mode

1. In Play mode tick **Live UDP 8765** in the panel (it listens on 127.0.0.1 only).
2. In PowerShell: `.\.venv\Scripts\python.exe labs\tutorial05\live_stream.py`

EnergyPlus runs January 1-7 through its Python API. After every 15-minute zone timestep the script reads the zone air and inside surface temperatures and sends them as one JSON datagram; the viewer recolours the house as they arrive. The default 0.05 s pause per timestep stretches the 672 timesteps to roughly 34 s (672 x 0.05 s), so you can watch the attic cool to about -24 °C (lowest streamed value -24.02 °C) while the room stays at 21 °C. `--delay 0` runs as fast as EnergyPlus can (0.5 s here).

The Python side is tested by `run_all.py` (`--selftest` listens on the port itself). Unity's receiving side was compiled in batch mode but not exercised in Play mode on the reference machine; try it and report what you see.

The live clock uses EnergyPlus `hour()` (0-23) and the 1-based zone timestep index; for this 15-minute run, the first message is Jan 01 00:15 and the final message is Jan 07 24:00. The SQL export requires one finite hourly outdoor, zone-air and inside-surface temperature for each result index; the lesson runner checks both the exported indices and values before reporting a pass. HVAC rates are equipment sensible heating/cooling rates in watts. The offline export uses the first available variable family in `export_results.py` and converts watts to kW; live mode reads `Zone Air System Sensible Heating/Cooling Rate`. In the current house SQL data both zones have 8,760 samples: the attic's rates are zero throughout, while ZONE ONE reaches about 3.74 kW heating and 3.02 kW cooling. If a zone has no matching heat/cool pair, offline arrays contain NaN and replay omits that zone from its HVAC fields (so the viewer displays `--`); live messages likewise include only zones with both handles and finite values. These rates are not whole-building energy consumption.

### 4.1 The thermostat card and its time-step dots

The card at the top right is a dark dashboard. A mode pill reads **SAVED ANNUAL REPLAY** while the stored year is on screen, and **LIVE CDL + ENERGYPLUS CO-SIM** when Lesson 04's `run_cosim.py --udp` stream is the one arriving (`source` is `cdl-cosim`). A plain Lesson 05 live stream reads **LIVE ENERGYPLUS**. Four KPI cards show zone temperature, outdoor temperature, delivered sensible heating in watts, and the CDL command. The watts are the measured rate (an API sample while live, an hourly mean in the replay). The command card is ON or OFF only when the datagram includes `cdlHeating`. The annual replay leaves that card blank. A °F/°C toggle is display only. Time-step dots sit under the cards.

- **Zone temperature** is the zone you clicked, or else the zone with the largest annual ideal-loads energy, picked from the results (not by name). In this house that is ZONE ONE.
- **Delivered sensible heat** is the zone heating rate in watts. Cooling, when it is the active stream, is a separate note on the time line. The attic has no loads and shows `--`.
- **Dots.** Replaying the year, there are 24 dots, one per hour of the simulated day, and the teal one is the hour on screen. In live mode there is one dot per EnergyPlus zone timestep of the day (96 for 15-minute steps): teal is the newest timestep that actually arrived, and amber is the next one while the stream is still running. The dots show progress only. Nothing is interpolated between timesteps, and missing values show as dashes instead of a plausible number.

### 4.2 Run the web build

The same scene runs in a browser. `build_webgl.py` drives Unity from the command line with no editor window, then checks the output. From the repository root:

~~~text
pip install -r labs\tutorial05\requirements.txt
python labs\tutorial05\build_webgl.py
python labs\tutorial05\flask_app.py
~~~

Open http://127.0.0.1:5005/. The first click enables sound. Browsers block WebGL audio until that click or a key press, so the motor hum, the **K** dying sound and the touchdown bonk stay quiet until then. Press **G** to fly; if that **G** is the first key, it is enough.

On the reference Windows machine the same three steps use the course virtualenv: `.\.venv\Scripts\python.exe -m pip install -r labs\tutorial05\requirements.txt`, then `.\.venv\Scripts\python.exe labs\tutorial05\build_webgl.py` and `.\.venv\Scripts\python.exe labs\tutorial05\flask_app.py` (or `run_all.py --webgl` for the build alone).

The Unity command it runs (the editor must have the **Web Build Support** module; `lesson05_paths.find_unity_webgl()` picks one that does, preferring the version in `ProjectVersion.txt`):

~~~text
Unity.exe -batchmode -quit -projectPath labs\tutorial05\UnityViewer -buildTarget WebGL
          -executeMethod EPViewer.EditorTools.WebGLBuilder.BuildWebGL
          -outDir labs\tutorial05\webgl -logFile labs\tutorial05\results\unity_webgl.log
~~~

`WebGLBuilder.BuildWebGL` rebuilds the Viewer scene, sets **Compression Format: Gzip**, **Decompression Fallback: Off** and **Data Caching: On**, calls `BuildPipeline.BuildPlayer` for WebGL and exits with code 1 on any failure. The output is `webgl/index.html`, `Build/` (`.wasm.gz`, `.data.gz`, `.framework.js.gz`, `.loader.js`), `TemplateData/` and `StreamingAssets/` with the exported geometry and results. `-nographics` is left off on purpose: a URP WebGL build made without a graphics device can strip shader variants and load as an empty sky. Pass `--nographics` only on a machine with no GPU.

On the reference machine (Unity 6000.4.6f1 with Web Build Support) the first WebGL build took about 17 minutes (IL2CPP and Emscripten compile everything once) and a rebuild about 1 minute, with 0 C# errors and 0 warnings. The output was 16.5 MiB in 23 files: `webgl.wasm.gz` 11.1 MB, `webgl.data.gz` 5.4 MB, `webgl.framework.js.gz` 86 kB, `webgl.loader.js` 27 kB. The Flask smoke test returned 200 for `/`, all build files (`application/wasm` + `Content-Encoding: gzip` for the wasm) and `/api/live`. An `energyplus` stream relayed 672 timesteps (Jan 1-7, 4 per hour; ZONE ONE heating 3,275 W at Jan 07 24:00, attic -21.7 °C), and a `replay` stream relayed 168 hours.

**Why Flask and not any file server.** With decompression fallback off, the browser itself must unzip the build, which it only does when the server sends `Content-Encoding: gzip` with the right `Content-Type` (`application/wasm` for the WebAssembly). `flask_app.py` sets those headers, the same pattern as a small Unity game hosted on PythonAnywhere (it also exposes `application` for a WSGI host).

**Live data in the browser.** A web page cannot open UDP sockets, so in the WebGL player `LiveClient` polls `GET /api/live` on the page's own origin every 0.25 s instead. The card's buttons call the server:

| Route | What it does |
| --- | --- |
| `GET /api/live` | newest message, its sequence number and the stream status (`idle`, `running`, `finished`, `failed`) |
| `POST /api/live/start?mode=energyplus` | runs `live_stream.py --port 8766` (EnergyPlus Python API, Jan 1-7) and relays its datagrams |
| `POST /api/live/start?mode=replay` | steps through the stored hourly results for Jan 1-7 |
| `POST /api/live/stop` | stops either one |
| `GET /api/health` | whether the build and the exported results exist |

`live_stream.py` now also sends the month, day, hour and minute of each timestep, the timesteps per hour, and `Zone Air System Sensible Heating/Cooling Rate` for the zones that report it, which is what the card needs for its dots and HVAC state. In the Editor, live mode still uses UDP 8765 as before (`#if UNITY_WEBGL && !UNITY_EDITOR` switches between the two). Data loading works the same way: `StreamingAssets` is a URL in a web build, so `BuildingLoader` and `ResultsData` fetch it with `UnityWebRequest` there and read the files directly everywhere else.

### 4.3 Drone fly-around (optional)

Press **G**, or **Drone G** on the bottom bar, to swap the orbit camera for a procedural quadcopter that the camera chases: **WASD** to fly, **E/Q** (or Page Up/Down) to climb and descend, **Shift** for speed, drag to look around, wheel for the chase distance. The craft banks into the motion. **G** or **F** returns to the orbit camera.

The mesh is built in `ProceduralDrone.cs` from primitives: a canopy and battery pack, a nose camera, carbon-style diagonal arms, motor bells, shrouds, three-blade props with a translucent blur disc, navigation LEDs, and landing skids. Prop speed, blade pitch and the blur disc follow the throttle. **K** (or **Crash K**) tumbles it to the ground, spins the props down, turns the nose lamp amber and then red, and plays the dying sound for that tumble. **R** (or **Recover R**) lifts it back to where it fell and brings the hum back. A gentle touchdown while you are still flying plays a short bonk. The motor hum loops. Its pitch and loudness follow the sticks the way the original maps throttle onto motor load: idle when you are hovering, higher when you push. **Space is not used for the drone.** Space still plays and pauses the year replay. The bottom bar also holds Play/Pause and the replay speeds.

**Hearing it in the editor.** Open `Viewer.unity`, press Play, then **G** (or **Drone G**). The hum starts with the drone. Fly with WASD, press **K**, then **R**. The saved scene camera has no AudioListener, so play mode was silent. `ViewerAudio` adds one on that camera at play. The drone chase moves the same camera, so the chase view has the listener too. Sources are 2D (`spatialBlend` 0), unmuted, and `playOnAwake` is off; playback starts when the drone does.

The clips are the vibe code app 21 flyable-twin sounds (`DroneController`: DroneHumLoud, DroneCrashSilly, DroneBonk), generated with `AudioClip.Create` and `SetData`. There are no audio files. `DroneAudioSynth` holds the waveforms, envelopes and the pitch rule. The body has no collider, so clicking still selects surfaces.

Lesson 4's co-simulation can drive this same view. Start Play, enable **Live UDP 8765**, then in another terminal run `python labs/tutorial04/run_cosim.py --udp 127.0.0.1:8765` after the FMU exists. The year-replay slider still works when live mode is off.

### 4.4 Analytics popups: zone trend and box plot

The dashboard borrows two views from building-automation trend tools and Open-FDD. Click the **ZONE TEMP** card or **Trend chart (T)** for the trend, or **Box plot (B)** for the distribution. Both live in one dark window with tabs, a close button, and **Esc** to hide it.

- **Trend.** The selected zone's air temperature over the loaded hourly results, with **Week**, **Month** and **Year** ranges (week and month follow the playback hour). The amber dashed line and band are the Lesson 04 CDL setpoint, 21.0 °C with its 20.5-21.5 °C deadband. They are a reference, because the annual run used OpenStudio's own thermostat. Red shading and the red strip mark hours with delivered sensible heating above 1 W. The white cursor is the playback hour, with its time, zone temperature and heat in a tag. Clicking in the chart moves playback to that hour.
- **Box plot.** Box-and-whisker summaries of the whole loaded year: zone air, zone air in heating hours, outdoor dry-bulb (all in °C), and delivered heat in heating hours (W, on its own axis). The box runs from Q1 to Q3, the white line is the median, whiskers reach 1.5 IQR, dots are outliers and the diamond is the mean. The table underneath gives n, min, Q1, median, Q3, max, mean, IQR and the outlier count. For ZONE ONE the zone air median is 23.6 °C and the IQR is 3.0 K. In the 3,417 heating hours the air sits at 21.0 °C and the median delivered heat is 988 W.

Everything is drawn at runtime with IMGUI and one procedural `Texture2D` (`AnalyticsPopup.cs`), so the scene and the material assets are unchanged. The same code runs in the Editor, the Windows player and WebGL. On desktop the HUD uses Segoe UI when Windows has it; WebGL has no OS fonts and keeps Unity's built-in font.

To regenerate the four screenshots above, build the committed scene as a Windows player (**Tools > EnergyPlus > Build Windows player**, or the batch call in `Editor/DesktopBuilder.cs`), then start it with `-epShots`:

~~~powershell
& "C:\Program Files\Unity\Hub\Editor\6000.4.6f1\Editor\Unity.exe" -batchmode -quit -projectPath labs\tutorial05\UnityViewer -buildTarget Win64 -executeMethod EPViewer.EditorTools.DesktopBuilder.BuildWindows -outDir $env:TEMP\epviewer_win -logFile $env:TEMP\epviewer_build.log
& "$env:TEMP\epviewer_win\EPViewer.exe" -screen-width 1920 -screen-height 1080 -screen-fullscreen 0 -epShots labs\tutorial05\images
~~~

`ScreenshotDirector.cs` waits for the house and results, picks the coldest January hour, writes `unity_dashboard.png`, `unity_drone.png`, `unity_trend.png` and `unity_boxplot.png` with audio muted, and quits. It sets `AudioListener.volume` to 0 only when the player was started with `-epShots`, and restores the previous volume when it is destroyed, so a later Play in the editor is not left silent. Without `-epShots` it does nothing.

## 5. How the pieces work

**Geometry export (`export_geometry.py`).** A plain-Python IDF reader splits objects on `;` and fields on `,` after removing `!` comments. For each `BuildingSurface:Detailed` it reads the vertices after the *Number of Vertices* field, adds the zone origin and zone rotation when `GlobalGeometryRules` says *Relative*, then rotates by the *Building* north axis. Windows and doors (`FenestrationSurface:Detailed`) inherit the zone of their host wall. The output is world coordinates: x east, y north, z up, metres.

**Meshes (`BuildingLoader.cs`, `Triangulator.cs`).** Unity is Y-up, so (x, y, z) in EnergyPlus becomes (x, z, y) in Unity. Each surface becomes one double-sided mesh, triangulated by ear clipping in the surface's own plane, with windows and doors cut out of their host walls. Opaque surfaces are nudged 2 cm into their own zone so the room ceiling and the attic floor, which share a plane, do not flicker.

**Results (`export_results.py`).** Hourly `Zone Mean Air Temperature`, `Surface Inside Face Temperature` and the zone sensible heating and cooling rates (`Zone Air System Sensible Heating/Cooling Rate`, keyed by zone name; the `Zone Ideal Loads` rates are keyed by the ideal-loads system name, so they did not line up with the zones and `results_heat.bin` was all zeros before this was fixed) are read from the run-period environment in `eplusout.sql` and written zone by zone as little-endian float32 (2 zones x 8,760 hours x 4 bytes = 70,080 bytes for zone air). Names are matched case-insensitively because EnergyPlus upper-cases key values in SQL.

**Why colour surfaces as well as zones.** The house has one conditioned zone, and the ideal-loads system holds it at the setpoint, so zone air alone is a green box all year (21.0 °C on the coldest hour, 24.0 °C on the hottest). The inside surface temperatures show how the envelope temperatures differ from zone air: the window is 16.4 K colder than room air on the coldest hour, and attic air ranges from -23.55 °C in January to 59.56 °C in August. The green 20-24 °C band is just the viewer's temperature palette, not a comfort criterion. Air and surface temperatures alone do not establish comfort or condensation risk; those require other inputs, including humidity, air speed and radiant conditions. A cold surface can prompt further investigation, but its colour alone does not diagnose the cause or risk. In a many-zone model, zone and surface colours can help locate values that merit that investigation.

## 6. The OpenStudio SDK from C#

The OpenStudio SDK's C# bindings are published on NuGet as [`OpenStudio`](https://www.nuget.org/packages/OpenStudio) (Windows x64, with `NREL.OpenStudio.linux-x64` and macOS variants). The reference machine's OpenStudio 3.11.0 install has only the C# binding headers (`include\openstudio\utilities\core\csharp`), not the compiled assemblies; the NuGet package has them. `csharp_probe/` is a short console program:

~~~powershell
cd labs\tutorial05\csharp_probe
dotnet run -c Release -p:Platform=x64
~~~

~~~text
OpenStudio 3.11.0+241b8abb4d
Thermal zones: 2
  ZONE ONE  floor area 80.0 m2, 6 surfaces
  ATTIC  floor area 80.0 m2, 5 surfaces
Translated to IDF: 77 objects, 0 errors, 0 warnings
~~~

The package must be built for x64 (it refuses *AnyCPU*), and the first restore downloaded about 680 MB into the NuGet cache. The package's `build\netstandard2.0\x64` folder holds the managed `OpenStudio.dll` and the native `openstudiolib.dll` and `openstudio_*_csharp.dll` files (about 125 MB). Using the SDK inside Unity means copying those into the project as plugins (for example `Assets/Plugins/x86_64`); that step is not done or tested in this lesson.

## Exercises

1. Turn on **Live UDP**, run `live_stream.py`, and compare the lowest streamed attic temperature (15-minute values) with the hourly minimum in `export_results.py`'s output. Why is the hourly mean warmer?
2. Change `window.u_w_m2k` in `labs/house.json` from 2.8 to 1.4, rerun Lessons 01 and 05, and read the window's inside face temperature at the coldest hour from the panel. (Work on a scratch copy of the repository, as the Lesson 01 exercises suggest.)
3. Add a `Zone Ideal Loads Zone Sensible Heating Rate` colour mode to `ResultsPlayer.cs` (the data is already in `results_heat.bin`).
4. Extend `csharp_probe` to move the south window sill by 0.3 m with the SDK, translate to IDF, and run EnergyPlus on the result. That is the editing half of the loop in section 1.

## What's next

- Edit the model from Unity through the OpenStudio C# SDK (section 6) instead of only viewing it.
- Overlay fault detection results on zones and equipment, for example zones that miss setpoint or equipment flagged by a rule-based FDD tool, next to the simulated temperatures.
- Load a larger multi-zone model: the exporter and viewer are generic, and the U key hides upper floors to look inside.
