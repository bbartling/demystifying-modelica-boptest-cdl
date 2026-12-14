# Lesson 3 — CDL to JSON

[Course home](../../README.md) | [Previous: Lesson 2](../tutorial02/README.md) | [Next: Lesson 4](../tutorial04/README.md)

**Why go back to the source?** The [FMU in Lesson 2](../tutorial02/FMU.md#one-design-two-paths) lets us ask what the thermostat does. To draw a wire sheet, we also need to know how the designer connected the blocks. This lesson reads the source description. You can run it without an FMU.

Open [HeatingThermostat.mo](../tutorial02/models/HeatingThermostat.mo) beside the [hand-written JSON fixture](fixtures/HeatingThermostat.cdl.json). Follow the heating error from `errHea.y` to `hysHea.u`. Each block or port becomes a node. Each connection becomes an edge.

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial03\run_all.py
~~~

`check_fixture.py` checks names, types, connections, hysteresis thresholds and initial states. The temperature setpoints are **inputs**. Their values come from the caller. `json_to_graph.py` writes `results/HeatingThermostat.graph.jsonl` for Lesson 4. See `results/side_by_side.md` for the source used.

By default, translation is skipped. This is a course-specific graph format. A pass establishes consistency with this example, without testing a CXF importer or a vendor tool.

Optional `MODELICA_JSON_CMD` runs a [modelica-json](https://github.com/lbl-srg/modelica-json) command or wrapper with the `.mo` path. It must print JSON. Only compatible `instances` and `connections` data can supply the graph. For other JSON formats the runner announces use of the fixture. A configured command that fails or returns invalid JSON fails the lesson.
