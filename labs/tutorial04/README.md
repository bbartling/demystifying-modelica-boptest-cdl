# Lesson 4 — See the house (Unity / WebGL viewer)

[Course home](../../README.md) | [Previous: Lesson 3](../tutorial03/README.md) | [Next: Lesson 5](../tutorial05/README.md)

![Unity viewer with house dashboard](images/unity_dashboard.png)

*EnergyPlus results on the Lesson 1 house. Unity only draws; it does not run a heat balance.*

## What you learn

EnergyPlus (through OpenStudio) is still the engine. This lesson exports geometry and hourly results into a Unity 6 viewer, self-tests a live UDP stream, and optionally builds WebGL.

Do **not** edit `Assets/Scenes/Viewer.unity` or `Assets/Materials/*.mat` unless you know why.

## Run on Windows (PowerShell)

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial04\run_all.py
~~~

Expected: `PASS: 2 zones and 13 surfaces each have 8760 hourly values`, `PASS: live stream self-test`, `PASS: Lesson 4 complete`.

If the Lesson 1 house IDF is missing, the runner builds it first.

## Optional Unity / WebGL

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial04\run_all.py --unity
.\.venv\Scripts\python.exe labs\tutorial04\run_all.py --webgl
.\.venv\Scripts\python.exe -m pip install -r labs\tutorial04\requirements.txt
.\.venv\Scripts\python.exe labs\tutorial04\flask_app.py
~~~

Open `labs\tutorial04\UnityViewer` in Unity Hub, open `Assets\Scenes\Viewer.unity`, press Play.

Live CDL co-sim from Lesson 2:

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial02\run_cosim.py --udp 127.0.0.1:8765
~~~

## Next

[Lesson 5](../tutorial05/README.md) is BOPTEST over REST. [Lesson 6](../tutorial06/README.md) is the Alfalfa EnergyPlus alternative.
