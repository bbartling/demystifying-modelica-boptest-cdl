# Lesson 7 — Alfalfa REST stub (optional)

[Course home](../../README.md) | [Previous: Lesson 6](../tutorial06/README.md)

This is an **unvalidated client stub**, not a working Alfalfa integration. With no server URL it prints `SKIP` and exits successfully. Setting `ALFALFA_URL` sends example advance, point-read, and point-write requests. Routes, point names, and payloads need adapting to your Alfalfa version. A returned request loop does not prove that a simulation ran or applied the controls.

~~~powershell
# Skip when no server is available
.\.venv\Scripts\python.exe labs\tutorial07\run_all.py

# Try the stub against an Alfalfa server you have configured
$env:ALFALFA_URL = "http://127.0.0.1:8000"
$env:ALFALFA_SIM_ID = "demo"
.\.venv\Scripts\python.exe labs\tutorial07\run_all.py
~~~

Edit `ENDPOINTS` and `KEYS` in [client.py](client.py). The example assumes °C for temperatures and setpoints. Verify the units for your server. The client uses the Python example from [Lesson 4](../tutorial04/README.md). Compare this placeholder mapping with [Lesson 6: BOPTEST REST stub](../tutorial06/README.md).
