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
  csharp_probe/        optional: OpenStudio SDK from C# (loads house.osm, lists zones, translates to IDF)
  images/              two screenshots used in this README
  UnityViewer/         Unity 6 project (URP): Assets, Packages and ProjectSettings only
    Assets/Scripts/          BuildingLoader, Triangulator, ResultsPlayer, CameraRig, LiveClient, ...
    Assets/Scripts/Editor/   ViewerSceneBuilder (menu Tools > EnergyPlus > Build Viewer Scene)
    Assets/Scenes/Viewer.unity
~~~

After `run_all.py` (and `build_viewer.py`), these generated files also exist. Git ignores them.

~~~text
tutorial05/
  energyplus/house_viewer.idf  house_live.idf  output/eplusout.sql ...  live_output/ ...
  results/screenshots/*.png  unity_build.log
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

**Unity** is a game engine. It is very good at the parts EnergyPlus and OpenStudio are not: real-time 3D, lighting, cameras, walking through a space, clicking on things, sliders and animation. In this lesson Unity knows nothing about building physics. It draws polygons and colours them with numbers that EnergyPlus computed.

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
3. Controls: left-drag orbits, right-drag pans, the wheel zooms, a click selects a surface. **F** toggles a walk mode (WASD, Q/E down and up, Shift to run, drag to look). **Space** plays the year, the arrow keys step an hour (Shift: a day), **H** hides roofs and ceilings, **U** hides the attic, **C** switches between zone air and inside surface colouring, **Tab** hides the panel.

The panel shows the date and hour, the outdoor temperature, a slider over all 8,760 hours, play/pause and speed buttons, **Cold** and **Hot** buttons that jump to the two hours above, and a legend: purple below 0 °C, blue cold, green for 20-24 °C, yellow to red hot. Selecting a surface shows its zone's air temperature, the surface's inside face temperature, the ideal-loads heating and cooling rate and a sparkline of the past seven days.

![The house from the south on the hottest July afternoon](images/hot_july_roof_surfaces.png)

*Jul 19, 15:00-16:00, 34.3 °C outdoors, coloured by inside surface temperature: roof planes 43.7-44.5 °C, attic air 43.0 °C, room walls about 27.4 °C, the south window 31.0 °C, room air held at 24.0 °C.*

### Live mode

1. In Play mode tick **Live UDP 8765** in the panel (it listens on 127.0.0.1 only).
2. In PowerShell: `.\.venv\Scripts\python.exe labs\tutorial05\live_stream.py`

EnergyPlus runs January 1-7 through its Python API. After every 15-minute zone timestep the script reads the zone air and inside surface temperatures and sends them as one JSON datagram; the viewer recolours the house as they arrive. The default 0.05 s pause per timestep stretches the 672 timesteps to roughly 34 s (672 x 0.05 s), so you can watch the attic cool to about -24 °C (lowest streamed value -24.02 °C) while the room stays at 21 °C. `--delay 0` runs as fast as EnergyPlus can (0.5 s here).

The Python side is tested by `run_all.py` (`--selftest` listens on the port itself). Unity's receiving side was compiled in batch mode but not exercised in Play mode on the reference machine; try it and report what you see.

## 5. How the pieces work

**Geometry export (`export_geometry.py`).** A plain-Python IDF reader splits objects on `;` and fields on `,` after removing `!` comments. For each `BuildingSurface:Detailed` it reads the vertices after the *Number of Vertices* field, adds the zone origin and zone rotation when `GlobalGeometryRules` says *Relative*, then rotates by the *Building* north axis. Windows and doors (`FenestrationSurface:Detailed`) inherit the zone of their host wall. The output is world coordinates: x east, y north, z up, metres.

**Meshes (`BuildingLoader.cs`, `Triangulator.cs`).** Unity is Y-up, so (x, y, z) in EnergyPlus becomes (x, z, y) in Unity. Each surface becomes one double-sided mesh, triangulated by ear clipping in the surface's own plane, with windows and doors cut out of their host walls. Opaque surfaces are nudged 2 cm into their own zone so the room ceiling and the attic floor, which share a plane, do not flicker.

**Results (`export_results.py`).** Hourly `Zone Mean Air Temperature`, `Surface Inside Face Temperature` and the ideal-loads sensible heating and cooling rates are read from the run-period environment in `eplusout.sql` and written zone by zone as little-endian float32 (2 zones x 8,760 hours x 4 bytes = 70,080 bytes for zone air). Names are matched case-insensitively because EnergyPlus upper-cases key values in SQL.

**Why colour surfaces as well as zones.** The house has one conditioned zone, and the ideal-loads system holds it at the setpoint, so zone air alone is a green box all year (21.0 °C on the coldest hour, 24.0 °C on the hottest). The inside surface temperatures are where the envelope shows up: the window is 16.4 K colder than the room air on the coldest hour, and the attic air runs from -23.55 °C in January to 59.56 °C in August. The same idea scales to a many-zone building: colour zones to find the ones that cannot hold setpoint, colour surfaces to see why.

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
