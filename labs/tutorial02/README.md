# Lesson 2 — External ASHRAE CDL thermostat on EnergyPlus

[Course home](../../README.md) | [Previous: Lesson 1](../tutorial01/README.md) | [Next: Lesson 3](../tutorial03/README.md)

**EnergyPlus is the house. CDL is the thermostat.** Open [HeatingThermostat.mo](models/HeatingThermostat.mo). Its `equation` section connects signals. It contains no room or wall heat balance.

**First time with an FMU?** [2A · Build the thermostat](FMU.md#2a-build) → [2B · Try your own setpoints](FMU.md#2b-test) → [2C · Connect it to EnergyPlus](FMU.md#2c-connect) → [2D · Scale beyond one room](FMU.md#2d-scale).

To run the full lesson in one go, use these commands from the repository root.

~~~powershell
omc .\labs\tutorial02\install.mos
.\.venv\Scripts\python.exe -m pip install FMPy
.\.venv\Scripts\python.exe labs\tutorial02\run_all.py
~~~

## Follow one ten-minute step

1. EnergyPlus finishes warmup using its normal dual setpoints. Python reads the room temperature and sends it and the two setpoints to the compiled controller (FMI 2.0 co-simulation FMU) in kelvin.
2. At the Lesson 0 example settings of **21.125/25.5°C**, heating starts below 20.625°C and stops above 21.625°C. Cooling starts above 26°C and stops below 25°C. At a threshold the previous call holds. Without Lesson 0 results the defaults are 21/24°C.
3. Python holds the command until the next zone step. A call supplies about 0.263 kg/s at 40°C for heat or 12°C for cooling. Idle means zero flow. The fixed supply humidity ratio of 0.007 kg water/kg dry air also affects moisture.
4. EnergyPlus calculates the room response. For example, one January step started at 20.00°C. Heating delivered an average 4.56 kW and the room reached 22.89°C. The next step switched heating off.

Supply flow and temperature are prescribed. Delivered sensible heat varies with room conditions. These kW describe heat transfer to the room. They cannot tell you the electric draw or the efficiency of a real furnace.

## Read the evidence

The runner checks 18 scripted points in Modelica, exports a fresh FMU and tests seven input combinations on the compiled controller. Once connected to the house it checks each call against the thermostat rules and compares the commanded air with the EnergyPlus supply node. For each interval it checks that mean watts times seconds match reported joules. Inspect `energyplus/cosim/cosim.csv`. Use `heat_mean_W` and `cool_mean_W` for energy. The `sample` columns are end-of-step readings.

The broad temperature check requires 85% of readings between the heating setpoint minus 1.5 K and the cooling setpoint plus 1.5 K (about **19.6–27.0°C** here). The separate 20–26°C screen includes all hours.

| Reference run | Outside 20–26°C | Room range |
| --- | ---: | ---: |
| Jan 1–4 | 39/576 (6.8%) | 19.08–24.15°C |
| Jul 1–3 | 88/432 (20.4%) | 23.09–27.17°C |

These are separate weather periods with separate warmups. Passing the broad check does not establish comfort. Try `run_cosim.py --steps-per-hour 12` after the lesson and compare switching, delivered energy and overshoot. This changes the EnergyPlus zone step too. A repeat at five minutes reduced July excursions to 16.9% but increased total switching from 442 to 782 transitions across the two periods. A real compressor would also need minimum on and off times.

Fresh plots go to `results/`. The [saved illustration](images/cosim_january.png) changes only with `--update-images`. `sequence.py` and `sequence.json` are hand-written examples populated with current settings. The lesson requires the FMU. Only an explicit `--controller python` uses the CI stand-in, with separate CSV output and no CDL plots or live stream.
