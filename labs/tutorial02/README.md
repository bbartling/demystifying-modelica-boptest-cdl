# Lesson 2 — CDL basics and the FMU

[Course home](../../README.md) | [Previous: Lesson 1](../tutorial01/README.md) | [Next: Lesson 3](../tutorial03/README.md)

**How can two thermostats see 21°C and make different decisions?** One room just warmed up. The other just cooled down. Our thermostat remembers its last call.

CDL source: [`models/HeatingThermostat.mo`](models/HeatingThermostat.mo) (the same sequence Lesson 4 exports to [`normal_hook.js`](../tutorial04/normal_hook.js)).

![Open-loop FMU deadband bench — heating and cooling hysteresis](images/thermostat_open_loop.png)

*Scripted room temperatures through the exported FMU; bands come from the `Hysteresis` parameters in the `.mo` file.*

[ASHRAE Standard 231](https://data.ashrae.org/standard231/) defines **Control Description Language (CDL)**. It gives controls engineers a common way to describe a sequence using blocks and wires. The Buildings library supplies the blocks in Modelica. We choose the wiring and settings. OpenModelica packages that design as a **Functional Mock-up Unit (FMU)** so another program can run it.

In this lesson you supply pretend sensor readings. In Lesson 3, EnergyPlus supplies the readings and calculates how the room responds.

## Prerequisites

- OpenModelica + Buildings 13.0.1 (`omc labs/tutorial02/install.mos` once)
- Python 3.10+, `pip install FMPy`
- Optional Lesson 0 results set the house targets for the deadband bench test and readable examples. The FMU accepts setpoints as inputs.

## Run

~~~powershell
omc .\labs\tutorial02\install.mos
.\.venv\Scripts\python.exe -m pip install FMPy
.\.venv\Scripts\python.exe labs\tutorial02\run_all.py
~~~

~~~bash
omc labs/tutorial02/install.mos
python -m pip install FMPy
python labs/tutorial02/run_all.py
~~~

**Expected:** `PASS: Lesson 2 complete`.

## CDL block → JavaScript (Lesson 4 preview)

The same wiring in [`HeatingThermostat.mo`](models/HeatingThermostat.mo) becomes the tracked hook [`../tutorial04/normal_hook.js`](../tutorial04/normal_hook.js). Export and regenerate with Lesson 4; verify in Node:

```bash
omc labs/tutorial02/install.mos
python labs/tutorial02/export_fmu.py
node labs/tutorial04/normal_hook.js   # deadband bench self-test
```

```mermaid
flowchart TB
  subgraph mo["HeatingThermostat.mo (CDL)"]
    TSH[TSetHeat] --> EH[errHea Subtract]
    TR1[TRoom] --> EH
    EH --> HH[hysHea Hysteresis]
    HH --> YH[heating Boolean]
    TSL[TSetCool] --> EC[errCoo Subtract]
    TR2[TRoom] --> EC
    EC --> HC[hysCoo Hysteresis]
    HC --> YC[cooling Boolean]
  end
  subgraph js["normal_hook.js"]
    step[stepHvac] --> he[heatErrorK = TSetHeat - TRoom]
    he --> hysH[if/else hysteresis state]
    hysH --> outH[heating]
    step --> ce[coolErrorK = TRoom - TSetCool]
    ce --> hysC[if/else hysteresis state]
    hysC --> outC[cooling]
  end
  EH -.->|same math| he
  HH -.->|±0.5 K band| hysH
  EC -.->|same math| ce
  HC -.->|±0.5 K band| hysC
```

| CDL block (`.mo`) | Normal Framework hook (`normal_hook.js`) |
| --- | --- |
| `CDL.Reals.Subtract` `errHea` | `heatErrorK = tSetHeatC - tRoomC` inside `stepHvac` |
| `CDL.Reals.Hysteresis` `hysHea` | `heating` latch with `bandK` (default 0.5 K half-width) |
| `CDL.Reals.Subtract` `errCoo` | `coolErrorK = tRoomC - tSetCoolC` |
| `CDL.Reals.Hysteresis` `hysCoo` | `cooling` latch with the same band |
| `ThermostatTest.mo` scripted `TRoom` | `runDeadbandBenchTest()` steps zone temperature through the band |

## Read the controller like a wire sheet

Open [HeatingThermostat.mo](models/HeatingThermostat.mo). The `equation` section contains eight `connect` statements. Each one wires two ports together. The room temperature arrives through a port called `TRoom`.

| Follow the heating signal | What the block does |
| --- | --- |
| `TSetHeat` and `TRoom` → `errHea` | A `Subtract` block finds how far the room is below the heating setpoint. |
| `errHea.y` → `hysHea.u` | The heating error goes into a `Hysteresis` block. It remembers the previous decision between two thresholds. |
| `hysHea.y` → `heating` | The output is a Boolean call, either ON or OFF. |

`Hysteresis` is a block type. `hysHea` and `hysCoo` are two instances with separate memory. Cooling reverses the subtraction because a warm room needs cooling. All three temperature inputs use kelvin. The examples show °C. A temperature **difference** of 1 K is a change of 1°C.

## Predict the next call

At a heating setpoint of 21°C the default parameters start heat **below 20.5°C** and stop it **above 21.5°C**. Exactly at either threshold the previous call holds. Each new instance starts with its previous call OFF.

| Room sensor, in order | Heat | Why |
| --- | --- | --- |
| 21°C | OFF | Starts inside the band |
| 20°C | ON | Crossed the lower room threshold |
| 21°C | ON | Same reading as the first row, different history |
| 22°C | OFF | Crossed the upper room threshold |

Try those readings on one running FMU.

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial02\try_fmu.py --point 21 24 21 --point 21 24 20 --point 21 24 21 --point 21 24 22
~~~

The 21°C and 24°C setpoints are **3 K apart**. Each call has a **1 K hysteresis width** (±0.5 K). Setpoints are inputs you can change at each step. The hysteresis thresholds are parameters fixed at export in this lab.

## FMU lab

See [FMU.md](FMU.md) for export details, port list, and `try_fmu.py` scenarios. Co-simulation with EnergyPlus is **Lesson 3** only ([FMU.md § 2C](FMU.md#2c-connect) points to `labs/tutorial03`).

## Change one thing

1. With the default FMU run `python labs/tutorial02/try_fmu.py --point 23 24 22`. Expect heat ON.
2. In both `hysHea` and `hysCoo` set `uLow=-1, uHigh=1`. Keep `pre_y_start=false`. Run `python labs/tutorial02/run_all.py` again to rebuild and test.
3. Repeat the same point in a fresh process. Expect OFF. The 1 K error now lands exactly on the threshold. Try `--point 24 26 22` to cross it.
4. Restore both blocks to `uLow=-0.5, uHigh=0.5` and rerun Lesson 2 before continuing with the reference examples.

The course checks assume matching symmetric bands and an initial OFF state. Those are choices for this exercise. The generated `results/sequence.py` and `sequence.json` are templates using the selected settings. The compiled FMU runs the actual Modelica wiring.

[`thermostat_trace.py`](thermostat_trace.py) records the FMU's answer for 52 steps: band edges, setpoint changes and resets. Every Python and JavaScript copy of this thermostat in the course must give the same answers. If you change the model, record the trace again; the tests fail until you do.

## Next

[Lesson 3 — CDL FMU drives EnergyPlus](../tutorial03/README.md)