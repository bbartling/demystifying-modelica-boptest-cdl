# Lesson 6 — BOPTEST REST stub (optional)

[Course home](../../README.md) | [Previous: Lesson 5](../tutorial05/README.md) | [Next: Lesson 7](../tutorial07/README.md)

This is an **unvalidated client stub**, not a working BOPTEST integration. With no server URL it prints `SKIP` and exits successfully. Setting `BOPTEST_URL` sends example advance, measurement, and input requests; point names and payloads need adapting to a real test case. A returned request loop does not prove that the server applied the controls.

~~~powershell
# Skip when no server is available
.\.venv\Scripts\python.exe labs\tutorial06\run_all.py

# Try the stub against a server you have configured
$env:BOPTEST_URL = "http://127.0.0.1:80"
.\.venv\Scripts\python.exe labs\tutorial06\run_all.py
~~~

Edit `KEYS` and the request mapping in [client.py](client.py) for the selected test case. The example assumes kelvin for temperature points and setpoints, with °C inside the Python controller. Verify the units for your server. The client uses the Python example from [Lesson 4](../tutorial04/README.md).

[BOPTEST project](https://ibpsa.github.io/project1-boptest/) | [Lesson 7: Alfalfa REST stub](../tutorial07/README.md)
