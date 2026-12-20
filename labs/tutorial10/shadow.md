# From a CDL thermostat to a field comparison

**Start with one zone.** The technician sees a heating call on the BAS. Does the translated
controller make the same call? Does the room warm as the twin predicted? These are separate tests.

~~~powershell
python labs/tutorial10/shadow.py
# After exporting the Lesson 2 FMU and setting up Lesson 3 dependencies
python labs/tutorial10/shadow.py --fmu
~~~

The first command requires Python and Node. It runs the actual [Lesson 4 JS module](../tutorial04/normal_hook.js)
on four [invented samples](synthetic.csv). All columns including twin_end are synthetic.
It does not run EnergyPlus or contact a gateway. Open results/shadow.csv. Expect two field
disagreements, a +0.225 °C model bias and 0.250 °C RMSE. The optional second command also runs
the compiled thermostat and fails at the first difference between the two implementations.

## Trace the decision at 08:20

1. In [CDL](../tutorial02/models/HeatingThermostat.mo), trace TSetHeat minus TRoom through
   the heating hysteresis block. At 08:00 the 0.7 K error starts heating.
2. In [Lesson 4](../tutorial04/README.md) inspect the exported graph and generated hook.
   This is a translation for the supported thermostat graph. It is not a general CDL compiler.
   The equivalent heating branch in JavaScript is

~~~js
const heatErrorK = Number(tSetHeatC) - Number(tRoomC);
if (!heating && heatErrorK > bandK) {
  heating = true;
} else if (heating && heatErrorK < -bandK) {
  heating = false;
}
~~~

3. At 08:20 the room reaches 21.1 °C. The example field controller stops at setpoint.
   JavaScript remembers the previous call until the room exceeds 21.5 °C. Investigate
   deadband, sample timing and prior state before blaming a sensor. Try changing
   only the last two field_heat flags to 1 in a copy. Disagreement disappears but RMSE stays fixed.
4. Run the [Lesson 8 hook](../tutorial08/normal_hook.js) with Node and inspect its virtual writes.
   That hook is the scheduled exercise, separate from the generated thermostat.

## Map one Normal Framework gateway

| Signal | Source and timing | Use |
| --- | --- | --- |
| room_start | BAS space sensor at t, °C | Same input for FMU and JS |
| heat_sp, cool_sp | Effective occupied or unoccupied setpoints at t, °C | Include operator overrides |
| field_heat, field_cool | Actual controller requests at t, 0 or 1 | Compare commands, separately trend compressor proof |
| room_end | Same field sensor at t + 600 s | Response |
| twin_end | Simulated zone_C at interval end | Prediction |
| Other evidence | Outdoor conditions, occupancy, unit availability, supply flow, SAT, power | Check whether the scenarios match |

Bind each input to a site, equipment and point ID. Keep original units, quality flags and UTC
timestamps. In a shadow deployment, schedule the generated logic once per interval and publish
only to dedicated virtual points such as shadow_heat and shadow_cool. Keep state per equipment ID.
The generated module uses shared variables. A module reused across zones mixes memory, and a fresh
process per tick erases it. Persist state explicitly across NF invocations and test a restart.
This exercise uses one Node process for one zone with both calls initially off.

## Replace the synthetic rows

Export a continuous 10-minute window in the [sample schema](synthetic.csv). Include the UTC offset.
Join by interval start and equipment ID before replay. Use °C throughout. Reject stale data and
split gaps into separate runs with known initial state. Do not interpolate binary calls.

For [Lesson 3](../tutorial03/cosim_engine.py), T_in_C is the model input at interval start and
zone_C is the simulated end value. Map t_start_s to the actual start of each weather period.
Never concatenate January and July as contiguous field time. Match sensor location, averaging
window, weather, schedules and initial conditions. A typical weather year is a scenario,
not a reconstruction of yesterday. Calibrate on one period and reserve another for evaluation.

~~~powershell
python labs/tutorial10/shadow.py C:\trends\zone01.csv --fmu
~~~

The script scores an already paired export. It does not synchronize clocks or fit a model.
For a plant-response test replay the actual command history in the twin. Running a different
controller in the twin mixes control differences with plant differences.

## Functional test

First replay a recorded heating event in the twin. Compare baseline, call, proof and recovery.
Record time to airflow, supply temperature change, zone response and release. If the field and
twin disagree, check sensor placement, interlocks and load before diagnosing a fault. A cold
zone with no cooling demand cannot prove DX capacity. Rehearse the sequence on simulated or
virtual points. A live exercise needs site authorization, equipment protections, abort criteria,
a bounded override and verified relinquishment.
