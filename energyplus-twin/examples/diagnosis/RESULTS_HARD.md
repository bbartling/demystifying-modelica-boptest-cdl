# Finding faults on made days

Written by `evaluate.py`. **Everything here is synthetic.** Building, sensors and faults are made, and the rules were finished before these days were made. They have small faults, another load, for which no rule was written, and a fault in the sensor that the controller itself uses. A review had asked about that last one before, so its true cause was added to the possible ones in advance. It is no unseen case. These numbers are no promise for a real building.

EnergyPlus 26.1.0 (6f2e40d102), 5 reference days, 14 hard days.

| Question | Answer, with 95 % interval |
| --- | --- |
| False alarms, also before a fault began | 0 events in 14 days |
| Faults noticed on the same day | 13 of 14 (69 to 99 %) |
| Delay after the fault was visible | 24 minutes in the middle, 376 at most |
| Right cause and no other | 5 of 11 (21 to 72 %) |
| Wrong cause named | 0 of 14 (0 to 22 %) |
| No cause named where none could be known | 3 of 3 (44 to 100 %) |

| Day | Where | Size | Outdoor °C | Events | False alarms | Delay, min | Result | Named | Least coverage |
| --- | --- | ---: | --- | ---: | ---: | ---: | --- | --- | ---: |
| sensor bias 0.1 K | telemetry | 0.1 | 16 to 25 | 2 | 0 | 197 | abstained |  | 0.5764 |
| sensor bias 0.2 K | telemetry | 0.2 | 16 to 25 | 2 | 0 | 21 | abstained |  | 0.5764 |
| sensor bias 0.4 K | telemetry | 0.4 | 16 to 25 | 2 | 0 | 18 | abstained |  | 0.5764 |
| sensor drift 0.03 K an hour | telemetry | 0.03 | 16 to 25 | 2 | 0 | 246 | abstained |  | 0.5764 |
| supply sensor bias 0.1 K | telemetry | 0.1 | 20.6 to 28.4 | 3 | 0 | 195 | abstained |  | 0.9771 |
| supply sensor bias 0.3 K | telemetry | 0.3 | 20.6 to 28.4 | 1 | 0 | 20 | right cause | supply air sensor | 0.9771 |
| clock offset 6 min | telemetry | 6 | 18.5 to 31.0 | 8 | 0 | 376 | right cause | clock of the controller | 0.9764 |
| coil factor 0.7 | plant | 0.7 | 21.5 to 31.7 | 3 | 0 | -4 | right cause | less cooling from the coil | 0.9771 |
| coil factor 0.85 | plant | 0.85 | 21.7 to 29.2 | 0 | 0 |  | missed, and nothing measured had changed |  | 0.9771 |
| airflow 0.2 m³/s | plant | 0.2 | 21.7 to 29.2 | 6 | 0 | 25 | right cause | air flow restriction | 0.9771 |
| airflow 0.26 m³/s | plant | 0.26 | 21.2 to 30.1 | 7 | 0 | 25 | right cause | air flow restriction | 0.9771 |
| more load in zone B, 20 % | plant | 1.2 | 20.0 to 29.8 | 10 | 0 | 24 | abstained |  | 0.9771 |
| more load in zone B, 60 % | plant | 1.6 | 20.0 to 29.8 | 8 | 0 | 24 | abstained |  | 0.9771 |
| sensor of the controller 1.5 K | plant | 1.5 | 16 to 25 | 10 | 0 | 14 | abstained |  | 0.5764 |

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

No answer: something was noticed, but the true cause was neither named nor among the possible ones. A negative delay: the alarm came before the true values had moved by the amount that counts as visible.

The size is degrees for a bias, degrees per hour for a drift, minutes for a clock, m³/s for a flow, a factor for a load and the capacity factor that is left for a coil. A sensor fault changes only the recording: the controller of the made building reads another, sound sensor. A fault in the sensor that the controller uses looks different and is named by no rule; one such day is among [the harder ones](RESULTS_HARD.md). The delay counts to the arrival of the last reading that was needed. Limits are in the units of the model.
