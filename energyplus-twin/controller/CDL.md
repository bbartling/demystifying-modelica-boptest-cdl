# One CDL file, two translations

![The four steps](../images/steps.svg)

The thermostat is written once, in CDL: [`HeatingThermostat.mo`](../../demystifying-modelica-boptest-cdl/labs/tutorial02/models/HeatingThermostat.mo). Everything that runs is made from it.

| | For the simulated year | For the edge |
| --- | --- | --- |
| Tool | OpenModelica | modelica-json, then obc of Normal Framework |
| On the way | C code | CXF, the exchange form of ASHRAE 231P |
| Result, committed and never edited | [`heating_thermostat.fmu`](heating_thermostat.fmu), for Windows and Linux | [`heating_thermostat.cdl.js`](heating_thermostat.cdl.js) |
| Made by | [`build_fmu.py`](build_fmu.py) | [`translate_cdl.py`](translate_cdl.py) |
| Who runs it | `twin_server/study.py` with FMPy: EnergyPlus gives the temperature, the FMU decides, the actuator of EnergyPlus gets the answer. One instance for each room | [`thermostat_core.js`](thermostat_core.js) in the edge service, once a minute |

After the building is carried to the edge, no FMU is needed any more: the edge decides, and EnergyPlus gets what it decided.

## Make the FMU

~~~powershell
python energyplus-twin/controller/build_fmu.py
~~~

It needs OpenModelica with `Buildings 13.0.1` as in [Lesson 2](../../demystifying-modelica-boptest-cdl/labs/tutorial02/README.md), and Docker for the Linux part. Simulate with it: **Control: CDL thermostat of the edge** in the Guideline 14 tab, or `POST /api/annual` with `{"controllers": ["cdl_thermostat"]}`. It decides every minute, so the year has steps of one minute and takes longer than an hourly one.

## Make the JavaScript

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
2. Make the JavaScript and the FMU again. Read the difference of the JavaScript.
3. Run `python -m unittest test_cdl_translation test_controller_parity test_fmu_parity` in `tests`, and `node --test tests/js/*.test.js`.
4. Commit source and made file together. A test fails when only one of them changed.
5. Repin and package in [NF functional testing](https://github.com/normalframework/nf-hvac-functional-test). Switching on an output needs the yes of the owner.

## What the tests hold

- Both made files name the hash of the `.mo` file, and the limits are those of the `.mo` file.
- 20,000 random steps give the calls of the equations, also exactly at the limits.
- 10,000 steps of a made day give the same calls in the FMU, the JavaScript and the small Python copy for clients, and so do the golden vectors.

## Memory, and a larger sequence

A hysteresis remembers its last output. The edge service stores that between two minutes and after a restart, so `run(memory, inputs)` takes it in and gives it back. `MEMORY` in the script says for each library block what it remembers. **A block that is not listed stops the translation**, because its memory would be lost at every step without a word. Delays and timers also need the time; look at how the block of obc gets it, add it, and write a test that restarts the sequence in the middle.

## What stays outside of CDL

Minimum on and off times, missing sensors, the lease of an output, read-back, BACnet, the schedule of a person, weather and the link to EnergyPlus. They are in [`edge/`](../edge/README.md), and they can only hold a call back, never invent one.
