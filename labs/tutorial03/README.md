# Lesson 3 — From a CDL wire to a graph

[Course home](../../README.md) | [Previous: Lesson 2](../tutorial02/README.md) | [Next: Lesson 4](../tutorial04/README.md)

**Why go back to the source?** The [FMU in Lesson 2](../tutorial02/FMU.md#one-design-two-paths) lets us ask what the thermostat does. To draw a wire sheet, we also need to know how the designer connected the blocks. You can run this lesson without an FMU.

### 3A · Follow a signal

Open [HeatingThermostat.mo](../tutorial02/models/HeatingThermostat.mo) beside the [hand-written JSON fixture](fixtures/HeatingThermostat.cdl.json). Follow the heating error from `errHea.y` to `hysHea.u`. Each block or port becomes a node. Each connection becomes an edge.

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial03\run_all.py
~~~

Open `results/side_by_side.md`. Find `connect(errHea.y, hysHea.u)` in the Modelica source, then find this line in `results/HeatingThermostat.graph.jsonl`.

~~~json
{"op":"edge","id":"e2","from":"errHea.y","to":"hysHea.u"}
~~~

Read it as “send the heating error to the hysteresis input.” The wire carries a temperature **difference**. The next wire carries a Boolean heating call. The threshold belongs to the `hysHea` block. The setpoint comes from the caller.

**Try this.** Find the two wires leaving `TRoom`. Why does one go to `u2` and the other to `u1`? Heating uses setpoint minus room temperature. Cooling uses room temperature minus setpoint. Reversing one subtraction would keep the wire count unchanged and reverse the error.

### 3B · Understand the file formats

The default exercise checks a hand-written JSON example against the source and creates a **course graph** with nine nodes and eight directed wires. `JSONL` means one JSON value per line. `JSON-LD` means JSON for linked data. [CXF](CXF.md) is the ASHRAE exchange format used in the next exercise.

### 3C · Verify a real export (optional)

[Run modelica-json and pybog on this thermostat](CXF.md#3c-run-the-real-export). Compare the graph recovered from CXF with the classroom graph, then inspect the actual pybog block mapping. The default run above requires neither tool.

Advanced users can supply a wrapper through `MODELICA_JSON_CMD`. That older hook expects JSON on stdout using the lesson's `instances` and `connections` schema. Other JSON produces an announced fallback to the fixture. Use 3C for the file-based CXF workflow.
