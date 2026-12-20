# Engineering review of the course at c30dc06

The strongest evidence is the separation of controller logic, EnergyPlus plant and measured
response. The following is a source review of selected paths. No new EnergyPlus, OpenStudio,
Unity, Niagara or FMU runs are claimed here.

| Lesson and source | What the check supports | What would strengthen the claim |
| --- | --- | --- |
| [0](../tutorial00/calibrate.py) | Seeded synthetic bills and monthly NMBE and CVRMSE with p=1 are reproducible teaching exercises. | Multiple infiltration and lighting combinations can fit the same meter. Hold out another weather year or validate against submeter data before interpreting fitted inputs as measured parameters. |
| [1](../tutorial01/compare.py) | The 2% exit check compares annual box electricity totals. | Opposite monthly errors can cancel. Inspect signed monthly residuals and peak demand separately. |
| [2](../tutorial02/models/HeatingThermostat.mo) | Opposite heating and cooling error signs feed stateful hysteresis. | Test exact thresholds and both approach directions. Keep heat and cool setpoints ordered. |
| [3](../tutorial03/cosim_validate.py) | Feedback continuity, timestep grid, delivered sensible rates and simultaneous calls are checked. The engine blocks shim publication. | The [adapter](../heat_pump_idf.py) translates calls to 35/45 or 12/20 °C setpoint pairs plus availability. These are test inputs, not relay outputs. A 20 °C cooling target cannot guarantee compressor operation. |
| [4](../tutorial04/compare_fmu.py) | Equality on sampled inputs provides a regression test for FMU and JS calls. | Reboot, stale sensors, timing and Niagara execution need separate tests. |
| [5](../tutorial05/live_stream.py) | Streaming and point mapping exercise a data path. | A moving display cannot validate energy or air balance. |
| [6](../tutorial06/run_all.py) | Graph and link checks catch translation mistakes. | Compare time-aligned traces from an actual station before claiming runtime equivalence. |
| [7](../tutorial07/run_all.py) | Two FMU instances with scripted inputs test independent memory. | Benchmark wall time and state isolation separately for a larger fleet. |
| [8](../tutorial08/blast.py) | The January schedule and finite samples can pass with an unloaded cooling coil. The NF hook targets virtual points. | Repeat on a warm day with a native baseline and trend DX electricity, coil rate and supply flow before claiming compressor response. |
| [9](../tutorial09/README.md) | Placeholder only. | A skipped runner provides no BOPTEST evidence. |

## Reading the Lesson 3 summary

heat_kWh and cool_kWh integrate zone sensible rates over time. Use separate equipment
electricity meters for input energy, including a defined fan and auxiliary boundary for COP.
command_on_fraction is the historical heating-only field. Use heating_on_fraction,
cooling_on_fraction and any_call_fraction for explicit controller duty. None measures actual
compressor runtime. For a 10-minute command held across a system timestep, native equipment
can still cycle internally.

## Reproduce the narrow checks

~~~powershell
python -m unittest discover -s tests -p test_point_inventory.py -v
python -m unittest discover -s tests -v
node labs/tutorial08/normal_hook.js
~~~

The review ran the scanner suite and selected existing modules for CDL parsing, heat pump
wiring, trial selection and Lessons 8 and 9. Run the full second command in the course environment.
Read SKIP messages even when the wrapper returns success.
