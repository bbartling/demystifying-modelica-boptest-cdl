# Lesson 5 — Unity / WebGL viewer

[Course home](../../README.md) | [Previous: Lesson 4](../tutorial04/README.md) | [Next: Lesson 6](../tutorial06/README.md)

![Unity viewer with house dashboard](images/unity_dashboard.png)

Unity displays the EnergyPlus results. The dashboard distinguishes saved hourly results, hourly replay, and a live EnergyPlus stream. The analytics popup uses saved hourly data. Its CDL setpoint lines are for reference only. The annual playback uses the original 21/24°C schedules. The default live self-test uses native EnergyPlus controls too.

## Run

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial05\run_all.py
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

To stream the Lesson 2 co-simulation in Unity, run:

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial02\run_cosim.py --udp 127.0.0.1:8765
~~~
