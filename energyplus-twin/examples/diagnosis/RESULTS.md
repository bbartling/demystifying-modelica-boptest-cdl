# Finding faults on made days

Written by `evaluate.py`. **Everything here is synthetic.** Building, sensors and faults are made, and the made faults are larger and cleaner than most real ones, and of the kinds the rules were written for. [Smaller and unknown faults](RESULTS_HARD.md) show the limits. These numbers are no promise for a real building. [README.md](README.md) says how an answer is judged.

EnergyPlus 26.1.0 (6f2e40d102), 5 reference days, 36 held-out days.

No intervals are given: the variants of one date and seed share weather and noise, and there are only 3 independent base days (12 are needed).

| Question | Answer |
| --- | --- |
| Independent base days (date and seed) | 3 |
| Seeds | 3 |
| Scenarios | 36 |
| Days without a fault | 12 |
| Eligible minutes, of all points | 622080 |
| Judged share of them | 75.2 % |
| Days without a fault that stayed quiet | 12 of 12 |
| Of the days without a fault with at least 90 % judged, those that stayed quiet | 4 of 4 |
| False alarms per eligible day without a fault | 0.00 (0 events on 12 days) |
| False alarms on all days, also before a fault began | 0 events on 36 days |
| False diagnoses: a cause named that no matched event supports | 0 on 36 days |
| Faults that no recorded value shows, not counted below | 0 |
| Faults noticed on the same day | 24 of 24 |
| Faults noticed, when those that no recorded value shows count as missed | 24 of 24 |
| Faults missed | 0 of 24 |
| Right cause and no other | 19 of 21 |
| Faults with no cause named | 2 of 21 |
| Wrong cause named | 0 of 24 |
| No cause named where none could be known | 3 of 3 |
| Online detection delay after the start of the fault, minutes: median, 90th percentile, largest | 25.5, 376, 376 |
| Online detection delay after the true values had visibly moved, minutes: the same | 25.5, 376, 376 |
| Diagnosis at the end of the day, minutes: median, 90th percentile, largest | 903.5, 1440, 1447 |

| Day | Where | Size | Outdoor °C | Events | False alarms | Delay after visible, min | Diagnosis, min | Result | Named | Least coverage |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | --- | --- | ---: |
| healthy | no fault |  | 19.3 to 32.8 | 0 | 0 |  |  | quiet |  | 0.9243 |
| healthy | no fault |  | 19.5 to 29.4 | 0 | 0 |  |  | quiet |  | 0.9313 |
| healthy | no fault |  | 18.8 to 28.1 | 0 | 0 |  |  | quiet |  | 0.8965 |
| hot weather | no fault |  | 25 to 37 | 0 | 0 |  |  | quiet |  | 0.3597 |
| hot weather | no fault |  | 25 to 37 | 0 | 0 |  |  | quiet |  | 0.3958 |
| hot weather | no fault |  | 25 to 37 | 0 | 0 |  |  | quiet |  | 0.3194 |
| cool weather | no fault |  | 14 to 23 | 0 | 0 |  |  | quiet |  | 0.2076 |
| cool weather | no fault |  | 14 to 23 | 0 | 0 |  |  | quiet |  | 0.1868 |
| cool weather | no fault |  | 14 to 23 | 0 | 0 |  |  | quiet |  | 0.2417 |
| people stay late | no fault |  | 21.9 to 30.4 | 0 | 0 |  |  | quiet |  | 0.9243 |
| people stay late | no fault |  | 21.8 to 28.8 | 0 | 0 |  |  | quiet |  | 0.9313 |
| people stay late | no fault |  | 21.1 to 30.1 | 0 | 0 |  |  | quiet |  | 0.8965 |
| sensor bias | telemetry | 1.375 | 16 to 25 | 6 | 0 | 14 | 967 | right cause | zone air sensor | 0.4778 |
| sensor bias | telemetry | 1.484 | 16 to 25 | 4 | 0 | 38 | 960 | abstained |  | 0.4167 |
| sensor bias | telemetry | 1.317 | 16 to 25 | 6 | 0 | 15 | 960 | right cause | zone air sensor | 0.4889 |
| sensor drift | telemetry | 0.213 | 16 to 25 | 6 | 0 | 74 | 1027 | right cause | zone air sensor | 0.4778 |
| sensor drift | telemetry | 0.182 | 16 to 25 | 4 | 0 | 98 | 1020 | abstained |  | 0.4167 |
| sensor drift | telemetry | 0.207 | 16 to 25 | 6 | 0 | 55 | 1020 | right cause | zone air sensor | 0.4889 |
| stuck sensor | telemetry | 0.0 | 21.5 to 31.7 | 4 | 0 | 59 | 847 | right cause | stuck sensor | 0.9243 |
| stuck sensor | telemetry | 0.0 | 21.6 to 32.7 | 4 | 0 | 14 | 840 | right cause | stuck sensor | 0.9313 |
| stuck sensor | telemetry | 0.0 | 20.8 to 32.0 | 6 | 0 | 55 | 840 | right cause | stuck sensor | 0.8965 |
| clock offset | telemetry | 22.0 | 21.5 to 31.7 | 11 | 0 | 376 | 1447 | right cause | clock of the controller | 0.9097 |
| clock offset | telemetry | 19.0 | 21.6 to 32.7 | 8 | 0 | 376 | 1440 | right cause | clock of the controller | 0.9181 |
| clock offset | telemetry | 29.0 | 20.8 to 32.0 | 11 | 0 | 376 | 1440 | right cause | clock of the controller | 0.8764 |
| supply sensor bias | telemetry | 1.796 | 21.7 to 32.8 | 6 | 0 | 14 | 847 | right cause | supply air sensor | 0.9243 |
| supply sensor bias | telemetry | 1.151 | 20.5 to 32.2 | 6 | 0 | 37 | 840 | right cause | supply air sensor | 0.9313 |
| supply sensor bias | telemetry | 1.501 | 19.8 to 28.4 | 5 | 0 | 27 | 840 | right cause | supply air sensor | 0.8965 |
| airflow restriction | plant | 0.161 | 18.7 to 30.2 | 21 | 0 | 34 | 1447 | right cause | air flow restriction | 0.9243 |
| airflow restriction | plant | 0.162 | 19.6 to 30.2 | 20 | 0 | 24 | 1440 | right cause | air flow restriction | 0.9313 |
| airflow restriction | plant | 0.149 | 18.6 to 32.1 | 18 | 0 | 24 | 1440 | right cause | air flow restriction | 0.8965 |
| coil degradation | plant | 0.528 | 21.9 to 30.4 | 12 | 0 | 14 | 786 | right cause | less cooling from the coil | 0.9243 |
| coil degradation | plant | 0.519 | 21.8 to 28.8 | 15 | 0 | 15 | 779 | right cause | less cooling from the coil | 0.9313 |
| coil degradation | plant | 0.477 | 21.1 to 30.1 | 12 | 0 | 14 | 779 | right cause | less cooling from the coil | 0.8965 |
| coil or sensor | plant | 0.537 | 18.8 to 29.5 | 8 | 0 | 15 | 786 | abstained |  | 0.0 |
| coil or sensor | plant | 0.538 | 21.9 to 29.9 | 10 | 0 | 15 | 779 | abstained |  | 0.0 |
| coil or sensor | plant | 0.545 | 19.9 to 29.1 | 7 | 0 | 15 | 779 | abstained |  | 0.0 |

## Limits learned from the reference days

Modes of operation after the first half hour, and the outdoor temperature they were seen at:

1. 18 to 24 °C, `ahu.cooling_supply_setpoint_c=13, zone_a.cooling_setpoint_c=28, zone_a.heating_setpoint_c=16, zone_b.cooling_setpoint_c=28, zone_b.heating_setpoint_c=16, zone_b_vav_reheat.min_flow_fraction=0.3`
2. 20 to 32 °C, `ahu.cooling_supply_setpoint_c=13, zone_a.cooling_setpoint_c=24, zone_a.heating_setpoint_c=21, zone_b.cooling_setpoint_c=23.5, zone_b.heating_setpoint_c=21, zone_b_vav_reheat.min_flow_fraction=0.35`
3. 26 to 33 °C, `ahu.cooling_supply_setpoint_c=14.5, zone_a.cooling_setpoint_c=24, zone_a.heating_setpoint_c=21, zone_b.cooling_setpoint_c=23.5, zone_b.heating_setpoint_c=21, zone_b_vav_reheat.min_flow_fraction=0.35`
4. 22 to 32 °C, `ahu.cooling_supply_setpoint_c=14.5, zone_a.cooling_setpoint_c=28, zone_a.heating_setpoint_c=16, zone_b.cooling_setpoint_c=28, zone_b.heating_setpoint_c=16, zone_b_vav_reheat.min_flow_fraction=0.3`

| Point | Mode 1 | Mode 2 | Mode 3 | Mode 4 | Longest time without change |
| --- | ---: | ---: | ---: | ---: | ---: |
| ZA-T | 0.324 ± 0.119 | 0.218 ± 0.394 | 0.488 ± 0.147 | 0.434 ± 0.179 | 8 min |
| ZB-T | 0.748 ± 0.713 | 0.007 ± 0.112 | 0.107 ± 0.074 | 0.138 ± 0.860 | 6 min |
| AHU-SAT | -0.000 ± 0.104 | -0.003 ± 0.143 | 0.004 ± 0.083 | -0.002 ± 0.127 | 7 min |
| AHU-FLOW | 0.034 ± 0.023 | 0.091 ± 0.010 | 0.090 ± 0.005 | 0.064 ± 0.044 | 3 min |
| ZA-FLOW | 0.005 ± 0.004 | 0.005 ± 0.003 | 0.005 ± 0.003 | 0.005 ± 0.004 | 3 min |
| ZB-FLOW | 0.030 ± 0.022 | 0.087 ± 0.010 | 0.085 ± 0.003 | 0.059 ± 0.045 | 4 min |
| ZA-DAMPER | -0.000 ± 0.004 | -0.000 ± 0.003 | 0.000 ± 0.003 | 0.000 ± 0.003 | 4 min |
| ZB-DAMPER | 0.010 ± 0.060 | 0.014 ± 0.033 | -0.000 ± 0.003 | 0.090 ± 0.118 | 3 min |
| ZA-DAT | 0.001 ± 0.132 | -1.889 ± 4.969 | 0.006 ± 0.123 | 0.002 ± 0.110 | 7 min |
| ZB-DAT | 0.002 ± 0.119 | 0.007 ± 0.119 | 0.003 ± 0.090 | 0.002 ± 0.133 | 9 min |
| ZA-REHEAT | 0.000 ± 0.000 | -52.345 ± 140.540 | 0.000 ± 0.000 | 0.000 ± 0.000 | 1016 min |
| ZB-REHEAT | 0.000 ± 0.000 | 0.000 ± 0.000 | 0.000 ± 0.000 | 0.000 ± 0.000 | 1434 min |

No answer: something was noticed, but no diagnosis of the matched event gives the true cause, also not as a possible one. A negative delay: the alarm came before the true values had moved by the amount that counts as visible.

The size is degrees for a bias, degrees per hour for a drift, minutes for a clock, m³/s for a flow, a factor for a load and the capacity factor that is left for a coil. A sensor fault changes only the recording: the controller of the made building reads another, sound sensor. A fault in the sensor that the controller uses looks different and is named by no rule; one such day is among [the harder ones](RESULTS_HARD.md). The delay counts to the arrival of the last reading that was needed for the matched event. A diagnosis reads the whole day and is made when its last reading has arrived. Limits are in the units of the model.
