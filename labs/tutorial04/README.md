# Lesson 4 — Niagara and Normal Framework examples

[Course home](../../README.md) | [Previous: Lesson 3](../tutorial03/README.md) | [Next: Lesson 5](../tutorial05/README.md)

This is an **integration exercise**. The lesson refreshes the graph from Lesson 3 and runs local checks with Node.js.

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial04\run_all.py
~~~

- **Niagara** — Compare `results/wire_sheet.json` with `results/HeatingThermostat.bog`. The latter is a starter ZIP with illustrative XML. The runner checks the XML links. Workbench import, component types, slots and behavior remain unverified. Open it in Workbench and check each block and connection before relying on it.
- **Normal Framework** — `generate_nf_hook.py` fills a hand-written JavaScript template. It does not compile CDL. `results/normal_hook.js` uses the graph's hysteresis settings and Lesson 0 setpoints if available. The tracked example keeps 21/24°C. Both run scripted temperatures in Node. No Normal Framework host is involved.

`stepHvac` takes current heating setpoint, cooling setpoint and room temperature in °C. The example stores one zone's previous calls. Each additional zone needs independent memory. Lessons 6 and 7 reuse a Python example of these rules.
