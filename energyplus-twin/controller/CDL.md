# From CDL to the JavaScript on the edge

The thermostat is written once, in CDL: [`HeatingThermostat.mo`](../../demystifying-modelica-boptest-cdl/labs/tutorial02/models/HeatingThermostat.mo). Everything that runs is made from it.

~~~text
HeatingThermostat.mo             the source. A person or an agent edits only this
   |  modelica-json              reads the .mo with the Buildings library
CXF, a JSON-LD graph             the exchange form of ASHRAE 231P
   |  obc of Normal Framework    translates the graph
JavaScript                       blocks and connections
   |  translate_cdl.py           puts sequence and blocks into one file, unchanged
heating_thermostat.cdl.js        committed, never edited
   |  thermostat_core.js         setpoints, limits and the points of the twin around it
edge service and its package     deploy_nf.py bundles both files
~~~

## Translate

~~~powershell
git clone https://github.com/lbl-srg/modelica-json
git clone https://github.com/normalframework/obc
python energyplus-twin/controller/translate_cdl.py --modelica-json DIR --obc DIR --libraries DIR
python energyplus-twin/controller/translate_cdl.py --modelica-json DIR --obc DIR --libraries DIR --check
~~~

Check out the commits named in [`translate_cdl.py`](translate_cdl.py) first; the script refuses others. Install with `npm install` in modelica-json and `npx pnpm@9 install --frozen-lockfile` in obc. `--libraries` holds `Buildings 13.0.1`. `--check` writes nothing and fails when the committed file is not what the tools make. Lesson 4 describes the [same export](../../demystifying-modelica-boptest-cdl/labs/tutorial04/graph_pipeline/CXF.md).

These are tools of a workstation. The edge device and the twin server need neither of them.

## Change the sequence

1. Edit the `.mo` file and test it in Lesson 2.
2. Translate. Read the difference of the made file.
3. Run `python -m unittest test_cdl_translation test_controller_parity test_fmu_parity` in `tests`, and `node --test tests/js/*.test.js`.
4. Commit source and made file together. A test fails when only one of them changed.
5. Repin and package in [NF functional testing](https://github.com/normalframework/nf-hvac-functional-test). Switching on an output needs the yes of the owner.

## What the tests hold

- The made file names the hash of the `.mo` file, and its limits are those of the `.mo` file.
- 20,000 random steps give the calls of the equations, also exactly at the limits.
- The golden vectors, the Python copy and, when it was exported, the FMU give the same answers.

## Memory, and a larger sequence

A hysteresis remembers its last output. The edge service stores that between two minutes and after a restart, so `run(memory, inputs)` takes it in and gives it back. `MEMORY` in the script says for each library block what it remembers. **A block that is not listed stops the translation**, because its memory would be lost at every step without a word. Delays and timers also need the time; look at how the block of obc gets it, add it, and write a test that restarts the sequence in the middle.

## What stays outside of CDL

Minimum on and off times, missing sensors, the lease of an output, read-back, BACnet, the schedule of a person, weather and the link to EnergyPlus. They are in [`edge/`](../edge/README.md), and they can only hold a call back, never invent one.
