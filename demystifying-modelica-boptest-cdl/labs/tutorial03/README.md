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

The EnergyPlus input file (IDF) describes the building and a packaged terminal heat pump. [Python](run_cosim.py) runs the FMU through FMPy. EnergyPlus does not read the CDL source or load the FMU from the IDF.

1. **Sense.** After warmup, an EnergyPlus callback gives Python the current `ZONE ONE` air temperature. Python sends it and both setpoints to the FMU in kelvin.
2. **Decide.** Python advances the thermostat once per zone step. The FMU returns two Boolean calls. A separate Python check flags a disagreement with the expected rules.
3. **Act.** Python sets thermostat heating/cooling setpoint actuators on `ZONE ONE`, plus the `CDLHeatPumpAvail` schedule fraction that enables the packaged heat pump.
4. **Check.** EnergyPlus reports supply-node flow, sensible heat/cool delivered and the next room temperature. Within each weather period the next decision uses that temperature.

| FMU call | Zone heat setpoint | Zone cool setpoint | `CDLHeatPumpAvail` |
| --- | ---: | ---: | ---: |
| Heat | 35°C | 45°C | 1 |
| Cool | 12°C | 20°C | 1 |
| Neither | 10°C | 32°C | 0 |

The native dual setpoints stay valid for sizing and warmup. During the exercise the FMU calls drive those override setpoints and availability. The runner checks sensible delivery and supply flow, not a prescribed supply-air temperature. DX coils, supplemental electric heat and fan power follow the IDF curves.

## Read two rows

The time label marks the **end** of each ten-minute interval. Our January example used Lesson 0 setpoints of 21.125°C and 25.5°C. Without those results the defaults are 21°C and 24°C.

| Time | Start `T_in_C` | `heating` | Mean heat delivered | End `zone_C` |
| --- | ---: | ---: | ---: | ---: |
| Jan 01 00:20 | 20.00°C | ON | 4.56 kW | 22.89°C |
| Jan 01 00:30 | 22.89°C | OFF | 0 kW | 21.51°C |

The call applied during the same interval. The room warmed past the stop threshold before the next decision. Use `heat_mean_W` for interval averages. The sample at the end is an instantaneous reading. Both describe sensible heat delivered to the room, not electric power consumed.

## Heat, electricity and runtime are three different numbers

The runner prints them side by side. For four January days and three July days with the default 21/24°C setpoints:

| | Delivered to the room | Compressor electricity | Compressor runtime | Calls |
| --- | ---: | ---: | ---: | ---: |
| Heating | 108.5 kWh | 0.3 kWh | 0.2 h | 32.3 h |
| Cooling | 58.7 kWh | 19.1 kWh | 14.7 h | 15.2 h |

The unit used 139.4 kWh of electricity in all, and 113.1 kWh of that was **backup electric heat**. The model locks the compressor out below 2°C outdoors, and these January days stay below or near that. The thermostat called for heat and the room got it, but the compressor hardly ran. From the call and the room temperature alone you would not see this. A lower limit is common on newer cold-climate units, so treat 2°C as a property of this model.

The run fails if a compressor runs without a call, if a runtime is impossible or if the unit uses less than the sum of its parts.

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
