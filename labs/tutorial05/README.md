# Lesson 5 — See the house (Unity / WebGL viewer)

[Course home](../../README.md) | [Previous: Lesson 4](../tutorial04/README.md) | [Next: Lesson 6](../tutorial06/README.md)

![Unity viewer with house dashboard](images/unity_dashboard.png)

*EnergyPlus results on the Lesson 1 house. Unity only draws; it does not run a heat balance.*

## Folder note

This lesson lives in `labs/tutorial05` (was `tutorial04` before the CDL→JSON insert). The Unity project folder name remains `UnityViewer/`; only the lesson number changed. Do not rename `Viewer.unity` or `Assets/Materials/*.mat`.

## What you learn

EnergyPlus (through OpenStudio) is still the engine. This lesson exports geometry and hourly results into a Unity 6 viewer, self-tests a live UDP stream, and optionally builds WebGL.

Do **not** edit `Assets/Scenes/Viewer.unity` or `Assets/Materials/*.mat` unless you know why. Drone audio uses a **runtime** AudioListener (`ViewerAudio`); do not bake one into the scene.

## Run on Windows (PowerShell)

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial05\run_all.py
~~~

Expected: `PASS: 2 zones and 13 surfaces each have 8760 hourly values`, `PASS: live stream self-test`, `PASS: Lesson 5 complete`.

If the Lesson 1 house IDF is missing, the runner builds it first.

## Optional Unity / WebGL

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial05\run_all.py --unity
.\.venv\Scripts\python.exe labs\tutorial05\run_all.py --webgl
.\.venv\Scripts\python.exe -m pip install -r labs\tutorial05\requirements.txt
.\.venv\Scripts\python.exe labs\tutorial05\flask_app.py
~~~

Same steps with shorter forms (also used by the audio unit test):

~~~text
pip install -r labs\tutorial05\requirements.txt
python labs\tutorial05\build_webgl.py
python labs\tutorial05\flask_app.py
~~~

Open http://127.0.0.1:5005/. The first click enables sound.

Open `labs\tutorial05\UnityViewer` in Unity Hub, open `Assets\Scenes\Viewer.unity`, press Play.

Live CDL co-sim from Lesson 2:

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial02\run_cosim.py --udp 127.0.0.1:8765
~~~

## Drone fly-around and audio

Press **G** (or **Drone G**) for the procedural quadcopter chase: **WASD** fly, **E/Q** climb/descend, **Shift** speed, drag to look, wheel for chase distance. **K** (Crash) tumbles and plays the dying sound; **R** (Recover) brings the hum back. A gentle touchdown plays a short bonk. **Space** still plays/pauses the year replay — not the drone.

**Hearing it.** Play, then **G**. The saved scene camera has no AudioListener (so Play used to be silent). `ViewerAudio` adds one on that camera at runtime, including during the drone chase. Sources are 2D (`spatialBlend` 0).

Clips are vibe code app 21 waveforms (`DroneHumLoud`, `DroneCrashSilly`, `DroneBonk`) from `DroneAudioSynth` via `AudioClip.Create` + `SetData` (no audio asset files). Pitch/loudness follow throttle load the VCA21 way. WebGL unlocks the browser audio context on the first click or key (`Assets/Plugins/WebGL/EPViewerAudioUnlock.jslib`).

Unit check (no Unity required):

~~~powershell
.\.venv\Scripts\python.exe -m unittest tests.test_tutorial05_drone_audio -v
~~~

## Next

[Lesson 6](../tutorial06/README.md) is BOPTEST over REST. [Lesson 7](../tutorial07/README.md) is the Alfalfa EnergyPlus alternative.
