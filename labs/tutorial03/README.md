# Lesson 3 — CDL FMU drives EnergyPlus

[Course home](../../README.md) | [Previous: Lesson 2](../tutorial02/README.md) | [Next: Lesson 4](../tutorial04/README.md)

**The thermostat calls for heat. What happens next?** EnergyPlus calculates the room temperature. The controller decides when to heat or cool. Python connects the two.

Wiring diagram in code: [`../tutorial02/models/HeatingThermostat.mo`](../tutorial02/models/HeatingThermostat.mo) · co-simulation runner [`run_cosim.py`](run_cosim.py).

![January co-simulation — zone air and CDL calls](images/cosim_january.png)

![Heating interval — supply and delivered sensible heat](images/cosim_heating.png)

*Tracked plots from a reference run; refresh with `python labs/tutorial03/run_cosim.py --update-images`.*

## Run

Use the [course setup](../../README.md#prerequisites) and complete [Lesson 2](../tutorial02/README.md). This runner rebuilds the house from Lesson 1 using OpenStudio. It uses Chicago weather from the EnergyPlus installation and runs the EnergyPlus engine bundled with OpenStudio. You do not need a saved Lesson 1 IDF.

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial03\run_all.py
~~~

On Linux or macOS use `python labs/tutorial03/run_all.py` in your activated environment. Look for `PASS: Lesson 3 complete`. Open `labs/tutorial03/energyplus/cosim/cosim.csv` and check that `controller` says `fmu`.

## Follow one decision

The EnergyPlus input file (IDF) describes the building and an ideal air supply. [Python](run_cosim.py) runs the FMU through FMPy. EnergyPlus does not read the CDL source or load the FMU from the IDF.

1. **Sense.** After warmup, an EnergyPlus callback gives Python the current `ZONE ONE` air temperature. Python sends it and both setpoints to the FMU in kelvin.
2. **Decide.** Python advances the thermostat once per zone step. The FMU returns two Boolean calls. A separate Python check flags a disagreement with the expected rules.
3. **Act.** Python sets the [Ideal Loads Air System actuators](https://energyplus.readthedocs.io/en/stable/ems-application-guide/ems-application-guide.html#ideal-loads-air-system). These settings are our choice for the demonstration.
4. **Check.** EnergyPlus reports actual supply conditions, heat delivered and the next room temperature. Within each weather period the next decision uses that temperature.

| FMU call | Supply flow | Supply temperature | Humidity ratio |
| --- | ---: | ---: | ---: |
| Heat | 0.26332 kg/s | 40°C | 0.007 kg water/kg dry air |
| Cool | 0.26332 kg/s | 12°C | 0.007 kg water/kg dry air |
| Neither | 0 kg/s | No air delivered | Override released |

The native dual setpoints stay valid for sizing and warmup. During the exercise the FMU calls drive the supply. The runner checks measured flow because EnergyPlus can still limit a command. Prescribing humidity also affects moisture. This example has no compressor, fan power model or minimum run timer.

## Read two rows

The time label marks the **end** of each ten-minute interval. Our January example used Lesson 0 setpoints of 21.125°C and 25.5°C. Without those results the defaults are 21°C and 24°C.

| Time | Start `T_in_C` | `heating` | Mean heat delivered | End `zone_C` |
| --- | ---: | ---: | ---: | ---: |
| Jan 01 00:20 | 20.00°C | ON | 4.56 kW | 22.89°C |
| Jan 01 00:30 | 22.89°C | OFF | 0 kW | 21.51°C |

The call applied during the same interval. The room warmed past the stop threshold before the next decision. Use `heat_mean_W` for interval averages. The sample at the end is an instantaneous reading. Both describe sensible heat delivered to the room, not electric power consumed.

## What does a pass mean?

The runner checks the calls, supply measurements, interval energy and feedback. It also requires at least 85% of all end readings between 1.5 K below the heating setpoint and 1.5 K above the cooling setpoint. That broad check is separate from the 20–26°C screen below. Neither establishes occupant comfort.

We ran the same IDF for four January days and three July days with the same setpoints, airflow and ten-minute steps. Each weather period starts with a fresh thermostat.

| Hysteresis per call | Changes of operating state | January outside 20–26°C | July outside 20–26°C |
| --- | ---: | ---: | ---: |
| ±0.5 K | 442 | 39/576 | 88/432 |
| ±1 K | 380 | 103/576 | 162/432 |

Widening the band reduced switching but increased the time outside the screen in this run. These counts are simulated command changes. They do not predict equipment life.

**Try a shorter interval.** Run `python labs/tutorial03/run_cosim.py --steps-per-hour 12`. This changes both the EnergyPlus zone step and FMU timing from ten to five minutes. Compare the new switch count and room extremes. Save the previous CSV before rerunning.

[Next · Lesson 4](../tutorial04/README.md)
