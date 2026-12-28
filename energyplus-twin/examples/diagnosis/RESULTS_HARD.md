# Finding faults on made days

Written by `evaluate.py`. **Everything here is synthetic.** Building, sensors and faults are made, and the rules were first finished before these days were made, but they have been corrected since these days were judged, so this is no longer an unseen test. The days have small faults, another load, for which no rule was written, and a fault in the sensor that the controller itself uses. A review had asked about that last one before, so its true cause was added to the possible ones in advance. It is no unseen case. These numbers are no promise for a real building. [README.md](README.md) says how an answer is judged.

EnergyPlus 26.1.0 (6f2e40d102), 5 reference days, 15 hard days.

No intervals are given: the variants of one date and seed share weather and noise, and there is only 1 independent base day (12 are needed).

| Question | Answer |
| --- | --- |
| Independent base days (date and seed) | 1 |
| Seeds | 1 |
| Scenarios | 15 |
| Days without a fault | 1 |
| Eligible minutes, of all points | 259200 |
| Judged share of them | 60.4 % |
| Days without a fault that stayed quiet | 1 of 1 |
| Of the days without a fault with at least 90 % judged, those that stayed quiet | — |
| False alarms per eligible day without a fault | 0.00 (0 events on 1 days) |
| False alarms on all days, also before a fault began | 0 events on 15 days |
| False diagnoses: a cause named that no matched event supports | 0 on 15 days |
| Faults that no recorded value shows, not counted below | 1 |
| Faults noticed on the same day | 10 of 13 |
| Faults noticed, when those that no recorded value shows count as missed | 10 of 14 |
| Faults missed | 3 of 13 |
| Right cause and no other | 7 of 10 |
| Faults with no cause named | 0 of 10 |
| Wrong cause named | 1 of 13 |
| No cause named where none could be known | 0 of 3 |
| Online detection delay after the start of the fault, minutes: median, 90th percentile, largest | 25, 48, 396 |
| Online detection delay after the true values had visibly moved, minutes: the same | 24.5, 32, 396 |
| Diagnosis at the end of the day, minutes: median, 90th percentile, largest | 1200, 1440, 1440 |

| Day | Where | Size | Outdoor °C | Events | False alarms | Delay after visible, min | Diagnosis, min | Result | Named | Least coverage |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | --- | --- | ---: |
| healthy | no fault |  | 20.1 to 29.8 | 0 | 0 |  |  | quiet |  | 0.0 |
| sensor bias 0.1 K | telemetry | 0.1 | 16 to 25 | 0 | 0 |  |  | missed |  | 0.0 |
| sensor bias 0.2 K | telemetry | 0.2 | 16 to 25 | 2 | 0 | 25 | 960 | right cause | zone air sensor | 0.0 |
| sensor bias 0.4 K | telemetry | 0.4 | 16 to 25 | 2 | 0 | 25 | 960 | right cause | zone air sensor | 0.0 |
| sensor drift 0.03 K an hour | telemetry | 0.03 | 16 to 25 | 0 | 0 |  |  | missed |  | 0.0 |
| supply sensor bias 0.1 K | telemetry | 0.1 | 20.6 to 28.4 | 0 | 0 |  |  | missed |  | 0.0 |
| supply sensor bias 0.3 K | telemetry | 0.3 | 20.6 to 28.4 | 3 | 0 | 21 | 840 | right cause | supply air sensor | 0.0 |
| clock offset 6 min | telemetry | 6 | 18.5 to 31.0 | 4 | 0 | 396 | 1440 | right cause | clock of the controller | 0.0 |
| coil factor 0.7 | plant | 0.7 | 21.5 to 31.7 | 6 | 0 | 8 | 740 | right cause | less cooling from the coil | 0.0 |
| coil factor 0.85 | plant | 0.85 | 21.7 to 29.2 | 0 | 0 |  |  | unobservable |  | 0.0 |
| airflow 0.2 m³/s | plant | 0.2 | 21.7 to 29.2 | 16 | 0 | 32 | 1440 | right cause | air flow restriction | 0.0 |
| airflow 0.26 m³/s | plant | 0.26 | 21.2 to 30.1 | 8 | 0 | 32 | 1440 | right cause | air flow restriction | 0.0 |
| more load in zone B, 20 % | plant | 1.2 | 20.0 to 29.8 | 12 | 0 | 24 | 1440 | no answer |  | 0.0 |
| more load in zone B, 60 % | plant | 1.6 | 20.0 to 29.8 | 15 | 0 | 24 | 1440 | no answer |  | 0.0 |
| sensor of the controller 1.5 K | plant | 1.5 | 16 to 25 | 10 | 0 | 24 | 959 | wrong cause | zone air sensor | 0.0 |

## Limits learned from the reference days

Modes of operation after the first half hour, and the outdoor temperature they were seen at:

1. 18 to 24 °C, `ahu.cooling_supply_setpoint_c=13, zone_a.cooling_setpoint_c=28, zone_a.heating_setpoint_c=16, zone_b.cooling_setpoint_c=28, zone_b.heating_setpoint_c=16, zone_b_vav_reheat.min_flow_fraction=0.3`
2. 20 to 32 °C, `ahu.cooling_supply_setpoint_c=13, zone_a.cooling_setpoint_c=24, zone_a.heating_setpoint_c=21, zone_b.cooling_setpoint_c=23.5, zone_b.heating_setpoint_c=21, zone_b_vav_reheat.min_flow_fraction=0.35`
3. 26 to 33 °C, `ahu.cooling_supply_setpoint_c=14.5, zone_a.cooling_setpoint_c=24, zone_a.heating_setpoint_c=21, zone_b.cooling_setpoint_c=23.5, zone_b.heating_setpoint_c=21, zone_b_vav_reheat.min_flow_fraction=0.35`
4. 22 to 32 °C, `ahu.cooling_supply_setpoint_c=14.5, zone_a.cooling_setpoint_c=28, zone_a.heating_setpoint_c=16, zone_b.cooling_setpoint_c=28, zone_b.heating_setpoint_c=16, zone_b_vav_reheat.min_flow_fraction=0.3`

| Point | Mode 1 | Mode 2 | Mode 3 | Mode 4 | Longest time without change |
| --- | ---: | ---: | ---: | ---: | ---: |
| ZA-T | 0.323 ± 0.120 | 0.219 ± 0.392 | 0.490 ± 0.149 | 0.434 ± 0.179 | 8 min |
| ZB-T | 0.749 ± 0.715 | 0.007 ± 0.111 | 0.107 ± 0.074 | 0.141 ± 0.855 | 6 min |
| AHU-SAT | 0.000 ± 0.117 | -0.004 ± 0.142 | 0.002 ± 0.085 | -0.002 ± 0.127 | 7 min |
| AHU-FLOW | 0.034 ± 0.023 | 0.091 ± 0.010 | 0.090 ± 0.005 | 0.064 ± 0.044 | 3 min |
| ZA-FLOW | 0.005 ± 0.004 | 0.005 ± 0.003 | 0.005 ± 0.003 | 0.005 ± 0.004 | 3 min |
| ZB-FLOW | 0.030 ± 0.022 | 0.086 ± 0.011 | 0.085 ± 0.003 | 0.060 ± 0.045 | 4 min |
| ZA-DAMPER | -0.000 ± 0.004 | -0.000 ± 0.003 | 0.000 ± 0.004 | 0.000 ± 0.004 | 4 min |
| ZB-DAMPER | 0.010 ± 0.060 | 0.013 ± 0.034 | -0.000 ± 0.003 | 0.090 ± 0.118 | 3 min |
| ZA-DAT | 0.001 ± 0.132 | -1.883 ± 4.977 | 0.007 ± 0.122 | 0.001 ± 0.111 | 7 min |
| ZB-DAT | 0.002 ± 0.119 | 0.006 ± 0.119 | 0.003 ± 0.090 | 0.003 ± 0.133 | 9 min |
| ZA-REHEAT | 0.000 ± 0.000 | -49.157 ± 144.228 | 0.000 ± 0.000 | 0.000 ± 0.000 | 1016 min |
| ZB-REHEAT | 0.000 ± 0.000 | 0.000 ± 0.000 | 0.000 ± 0.000 | 0.000 ± 0.000 | 1434 min |

No answer: something was noticed, but no diagnosis of the matched event gives the true cause, also not as a possible one. A negative delay: the alarm came before the true values had moved by the amount that counts as visible.

The size is degrees for a bias, degrees per hour for a drift, minutes for a clock, m³/s for a flow, a factor for a load and the capacity factor that is left for a coil. A sensor fault changes only the recording: the controller of the made building reads another, sound sensor. A fault in the sensor that the controller uses looks different and is named by no rule; one such day is among [the harder ones](RESULTS_HARD.md). The delay counts to the arrival of the last reading that was needed for the matched event. A diagnosis reads the whole day and is made when its last reading has arrived. Limits are in the units of the model.
