# Lesson 4 — Niagara and Normal Framework examples

[Course home](../../README.md) | [Previous: Lesson 3](../tutorial03/README.md) | [Next: Lesson 5](../tutorial05/README.md)

This is an **integration exercise**. The lesson refreshes the graph from Lesson 3 and runs local checks with Node.js.

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial04\run_all.py
~~~

- **Niagara** — Compare `results/wire_sheet.json` with `results/HeatingThermostat.bog`. The latter is a starter ZIP with illustrative XML. The runner checks the XML links. Workbench import, component types, slots and behavior remain unverified. Open it in Workbench and check each block and connection before relying on it.
- **Normal Framework** — `generate_nf_hook.py` fills a hand-written JavaScript template. It does not compile CDL. `results/normal_hook.js` uses the graph's hysteresis settings and Lesson 0 setpoints if available. The tracked example keeps 21/24°C. Both run scripted temperatures in Node. No Normal Framework host is involved.

`stepHvac` takes current heating setpoint, cooling setpoint and room temperature in °C. The example stores one zone's previous calls. Each additional zone needs independent memory. Lessons 6 and 7 reuse a Python example of these rules.

## Compare the two paths

Build the [Lesson 2 FMU](../tutorial02/FMU.md#2a-build) and install FMPy first. Then run this optional check from the repository root.

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial04\run_all.py --compare-fmu
~~~

The [comparison](compare_fmu.py) sends the same 15 samples to the FMU and the freshly generated JavaScript. It compares both calls at each step, including equality at the switching thresholds. Python converts °C to kelvin for the FMU. JavaScript takes °C directly. Both start with their previous calls off.

**What does a match prove?** The implementations agree for these inputs in this order. The FMU serves as a reference. No FMU code is converted into JavaScript or Niagara components.

## Where pybog fits

[Lesson 3C](../tutorial03/CXF.md#3c-run-the-real-export) runs [pybog](https://github.com/bbartling/pybog) on actual CXF. Compare `tutorial03/results/exchange/HeatingThermostat.pybog.bog` with this lesson's illustrative `tutorial04/results/HeatingThermostat.bog`. Only the first comes from pybog. The example in Lesson 4 uses its own ZIP/XML writer and simplified component labels.

For a Workbench exercise, start from a supported source description, review the block mappings and check the links in an isolated test station. Replay the same temperatures in the same order. Compare the outputs at each step and check startup state, units and scan timing. A block with a similar name may switch differently at equality.

Before repeating the sequence across a building, try [two controllers with different histories](../tutorial02/FMU.md#2d-scale). The current JavaScript module has one shared pair of calls. It needs separate state per zone to serve multiple rooms.
