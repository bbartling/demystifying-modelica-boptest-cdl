# How CDL, CXF, JSON-LD and graph JSONL fit together

[Lesson 4](../README.md) · [Run the real export](#run-the-real-export) · [Course home](../../../README.md)

**Suppose you are handed a thermostat and need to recreate its wire sheet.** You can run the [FMU](../../tutorial02/FMU.md) and observe the calls. To see which signal feeds which block, start with the design. The same design can be described several ways.

~~~text
HeatingThermostat.mo  (Modelica source using CDL blocks)
  |
  +-- OpenModelica --> FMU --> Python + EnergyPlus --> temperatures and calls
  |
  +-- modelica-json --> CXF (.jsonld) --> pybog --> Niagara archive
  |                        |
  |                        +--> pybog flat CDL-JSON --> course graph B
  |
  +-- checked by comparison with the hand-written fixture --> course graph A
                                                               |
                                Lesson 4 JavaScript template and starter XML

               Lesson 4 optional CXF lab compares graph A with graph B.
               Lesson 4 can compare JavaScript calls with FMU calls.
~~~

The thermostat that runs on the edge takes the same export and the translator of Normal Framework: see [From CDL to the JavaScript on the edge](../../../../energyplus-twin/controller/CDL.md).

## Why so many names?

| Name | Question it answers | What to look for |
| --- | --- | --- |
| CDL | What is the control sequence? | The subtract and hysteresis blocks in [the Modelica source](../../tutorial02/models/HeatingThermostat.mo). |
| JSON | How are the data written? | Objects, arrays and values. The file extension alone tells you little about the expected fields. |
| CXF | How does [ASHRAE Standard 231](https://data.ashrae.org/standard231/) exchange a control design? | **Control eXchange Format** describes blocks, ports, parameters and connections. |
| [JSON-LD](https://www.w3.org/TR/json-ld11/) | How does this CXF export identify things and their relationships? | `@context` gives names their meaning, `@id` identifies a resource, and `@graph` groups descriptions in this export. |
| pybog CDL-JSON | What does pybog see after resolving the design? | A flat document with `inputs`, `outputs`, `blocks` and `connections`. This differs from the [course fixture](fixtures/HeatingThermostat.cdl.json), which groups ports and blocks under `instances`. |
| [JSONL](https://jsonlines.org/) | How can we read one record at a time? | Our `.graph.jsonl` files use one line per node or edge. The course defines the record fields. JSON Lines only defines how records are separated. |

**There is no required JSON-LD → JSONL step in the standard.** The CXF export already describes a graph. We reorganize it to make the wiring easy to trace and compare. pybog can also read CXF directly.

## One wire in four representations

At 23°C heating setpoint and 22°C room temperature, `errHea` outputs +1 K. Follow that signal to `hysHea`.

**1. Modelica CDL** connects two ports.

~~~modelica
connect(errHea.y, hysHea.u);
~~~

**2. CXF JSON-LD** identifies the source port and points to the destination. This is one entry from the translator's `@graph`, with the surrounding context omitted.

~~~json
{
  "@id": "ex:HeatingThermostat.errHea.y",
  "S231:isConnectedTo": {"@id": "ex:HeatingThermostat.hysHea.u"}
}
~~~

**3. The flattened document** uses short names within this thermostat.

~~~json
{"from":"errHea.y","to":"hysHea.u"}
~~~

**4. The course JSONL** stores that connection as a separate edge record.

~~~json
{"op":"edge","id":"e2","from":"errHea.y","to":"hysHea.u"}
~~~

The default example calls it `e2`. A translator can list wires in another order. Compare the two endpoints and their direction. A wire number is just a label. The graph also keeps the three input units, the block types, the thresholds and the initial state. It omits details such as the Modelica comments and drawing layout.

## Run the real export

This optional Windows exercise uses [Berkeley Lab's modelica-json](https://github.com/lbl-srg/modelica-json) and [pybog](https://github.com/bbartling/pybog). Use the repository root, Git, Node.js with npm, Python and the Buildings 13.0.1 library from Lesson 2. These commands put the optional tools outside the course checkout.

~~~powershell
$tools = Join-Path $HOME "cdl-lab-tools"
$mj = Join-Path $tools "modelica-json"
$lib = Join-Path $tools "libraries"
$py = Join-Path $tools "env\Scripts\python.exe"

# One-time setup with the revisions used for this exercise
New-Item -ItemType Directory -Force -Path $lib | Out-Null
git clone https://github.com/lbl-srg/modelica-json.git $mj
git -C $mj checkout --detach 9f6ec3daa095189ba5f1b1860a07bb40ec68990a
npm.cmd --prefix $mj install --no-audit --no-fund
python -m venv "$tools\env"
& $py -m pip install "pybog>=0.3.1"   # latest pybog from PyPI

# modelica-json looks for a directory named Buildings without a version suffix.
$installed = "$env:APPDATA\.openmodelica\libraries\Buildings 13.0.1"
New-Item -ItemType Junction -Path "$lib\Buildings" -Target $installed

# Repeat this command after a change to the thermostat.
& $py labs\tutorial04\graph_pipeline\verify_cxf.py --app "$mj\app.js" --library-root $lib
~~~

If your library already lives under `Buildings\package.mo`, point `--library-root` to the parent of `Buildings` and skip the junction. If you start a new shell, set the first four variables again.

[verify_cxf.py](verify_cxf.py) invokes `node app.js -i ... -o json,cxf --elementary`. That produces two different outputs. Open these files under `labs/tutorial04/results/exchange/` after a successful run.

| File | Purpose |
| --- | --- |
| `json/HeatingThermostat.json` | Parsed Modelica syntax. Search for `connect_clause`. |
| `cxf/HeatingThermostat.jsonld` | Standard exchange description. Keep the exported class files alongside it. |
| `HeatingThermostat.cdl.json` | pybog's flat view of the CXF design. |
| `HeatingThermostat.graph.jsonl` | The same design reorganized into the course records. |
| `HeatingThermostat.pybog.bog` | Archive that pybog built directly from the CXF. |

**What passes?** For this thermostat the comparison checks four control blocks, three inputs, two outputs and eight wires. It checks the input units in the CXF itself because the flat document omits them. It ignores record order. A missing translator, unsupported input or mismatch fails this exercise. The adapter targets this thermostat and the pinned exporter. It is not a general JSON-LD reader.

## Why a wire sheet may look different

The real pybog run mapped each subtraction to `kitControl:Subtract`. Each hysteresis block expanded to **seven components** to implement thresholds and memory. pybog reported that offline replay assumes an initial false state and the archive does not store that assumption. Check startup inside the hysteresis band in Workbench, then cross each threshold and return to the band.

An offline archive check cannot establish station behavior. [Lesson 4](../README.md) uses an illustrative ZIP when the optional tools are absent. Its JavaScript example uses the course graph.

**Scaling exercise.** Imagine `VAV01.errHea.y` and `VAV02.errHea.y`. Dropping the zone prefix would give two different signals the same name. Keep the full instance path when combining graphs, check the destinations of every sensor and test controller memory separately. The [two-room FMU lab](../../tutorial02/FMU.md#2d-scale) demonstrates why.
