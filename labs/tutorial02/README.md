# Lesson 2 — External ASHRAE CDL thermostat on EnergyPlus

[Course home](../../README.md) | [Previous: Lesson 1](../tutorial01/README.md) | [Next: Lesson 3](../tutorial03/README.md)

![CDL thermostat on the EnergyPlus house](images/cosim_january.png)

*CDL heating and cooling calls switching the Lesson 1 house in EnergyPlus (winter + summer windows).*

## What you learn

**EnergyPlus is the building. CDL is the thermostat.** Each zone timestep EnergyPlus hands the room temperature to Python, the CDL sequence decides whether heating and cooling should run, and Python flips the equipment on or off. That is the same per-timestep loop a real BAS or digital twin runs.

**CDL** (Control Description Language, ASHRAE Standard 231P) describes portable control sequences as Modelica *blocks*. A CDL sequence takes **sensor and setpoint signals in** and produces **commands out**. It does not know about constructions, UA, or EnergyPlus surfaces.

In this lesson you:

1. Build a heat+cool thermostat from Buildings Library CDL blocks (two subtract + hysteresis pairs)
2. Test it on **scripted** room-temperature staircases (no plant model)
3. Export a readable sequence snapshot (`results/sequence.json`, `results/sequence.py`)
4. Co-simulate: each EnergyPlus zone timestep, **E+ sensor → CDL FMU → IdealLoads supply-air actuators**

Guideline 36 zone terminal control uses heating and cooling setpoints with a deadband so equipment does not chatter. This lab is that idea as two CDL Boolean calls. Full G36 is the direction of travel for [Lesson 6 / BOPTEST](../tutorial06/README.md).

## Controller and plant (co-simulation)

| Role | Who | What moves each timestep |
| --- | --- | --- |
| Plant | EnergyPlus (Lesson 1 house) | Zone air temperature and delivered heat/cool |
| Controller | CDL FMU (`HeatingThermostat`) | Boolean heating call and Boolean cooling call |

**CDL call = BAS binary output; EnergyPlus IdealLoads supply air = the equipment.** Loop: read zone temperature → step the CDL FMU → set Ideal Loads Air System actuators `Air Mass Flow Rate`, `Air Temperature`, and `Air Humidity Ratio` (heat call → design flow at ~40 °C, cool call → same flow at ~12 °C, neither → flow 0; humidity held at 0.007 kg/kg when flowing so supply air stays unsaturated). DualSetpoint stays at the house heating/cooling setpoints (heat < cool) only so EnergyPlus input processing is valid; it does not stage the unit. Actuator names come from `api.exchange.list_available_api_data_csv` (component `Ideal Loads Air System`).

`run_all.py` always passes `--controller fmu`. A missing or broken FMU **fails** — there is no quiet Python fallback on the lesson path. `--controller python` exists for cloud CI without OpenModelica and prints a loud **NOT the CDL FMU** banner when used.

## Comfort reporting (honest)

The PASS check uses a **validator band** of the heating/cooling setpoints ± 1.5 K (at 21/24 °C that is about 19.5–25.5 °C). That is wider than a typical occupied comfort window. The PASS line also prints the fraction of timesteps inside **20–26 °C** so summer overshoot is not hidden. A July day can still briefly climb above 26 °C with this single-stage supply; the lab is teaching external control, not fine-tuning capacity.

## What this lesson is not

- No Modelica room / thermal-mass / tau models
- No ODE or heat-balance derivations
- CDL never receives construction or weather as sequence inputs — only signals

## Run it

Install Buildings Library once:

~~~powershell
omc .\labs\tutorial02\install.mos
.\.venv\Scripts\python.exe -m pip install FMPy
.\.venv\Scripts\python.exe labs\tutorial02\run_all.py
~~~

Expected: nine heating and nine cooling checkpoint `PASS` lines, sequence export `PASS` lines, co-simulation `PASS` lines (including never heat+cool together, and OFF ≈ 0 W), then `PASS: Lesson 2 complete`.

Default co-sim runs a short January window and a short July window so both heat and cool show up, with about the same total timesteps as a single winter week. Plots land in gitignored `results/`; refresh the README figures with:

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial02\run_cosim.py --controller fmu --update-images
~~~

EnergyPlus may still log IdealLoads humidity notes if the humidity actuator is unavailable on an older build; with the `Air Humidity Ratio` override they should stay quiet.

## Sequence in plain language

Heating setpoint 21 °C and cooling setpoint 24 °C from `labs/house.json` (or Lesson 0 `g36_controls.json` when present). Total deadband 1 K on each call.

- Heating **off** → turn **on** only when room is below 20.5 °C
- Heating **on** → turn **off** only when room is above 21.5 °C
- Cooling **off** → turn **on** only when room is above 24.5 °C
- Cooling **on** → turn **off** only when room is below 23.5 °C
- In between, keep the last command

The Modelica source is [models/HeatingThermostat.mo](models/HeatingThermostat.mo). After `run_all.py`, open `results/sequence.json` and `results/sequence.py` for the same rules without Modelica.

## Files

| File | Role |
| --- | --- |
| `models/HeatingThermostat.mo` | CDL heat+cool block |
| `models/ThermostatTest.mo` | Scripted open-loop test |
| `export_sequence.py` | CDL → JSON + Python |
| `export_fmu.py` | FMI 2.0 co-simulation FMU |
| `run_cosim.py` | EnergyPlus + FMPy; IdealLoads supply-air actuators |
| `house_setpoint.py` | Reads heat/cool setpoints from `house.json` / G36 |
| `run_all.py` | Checkpoints → export → cosim |

Optional UDP into the Lesson 5 viewer (`cdlHeating` and `cdlCooling`):

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial02\run_cosim.py --udp 127.0.0.1:8765
~~~

## Next

[Lesson 3](../tutorial03/README.md) — translate this CDL model to JSON / graph JSONL for deploy tools.
