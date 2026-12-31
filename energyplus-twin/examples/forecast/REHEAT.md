# The start of a reheat coil

Written by `reheat_start.py` with EnergyPlus 26.1.0. Synthetic, 04-15, 8 to 22 °C, first 7 hours of the day.

| Zone A, supply air after the reheat coil | as it is | with a limit |
| --- | ---: | ---: |
| Hottest, °C | 146.7 | 35.0 |
| Largest difference between model and made building in one minute, K | 78.7 | 0.0 |
| Minutes with more than 10 K | 4 | 0 |
| Largest change from one minute to the next (error of "nothing changes"), K | 133.1 | 22.0 |
| Minutes in which that is more than 10 K | 6 | 1 |
| Air side minus coil power, largest, W | 10.88 | 7.55 |
| Zone below its setpoint after 07:00, at most, K | 0.00 | 0.00 |

## Minutes around the largest difference, as it is

Model / made building. Values are the state at the end of the minute, UTC.

| Minute | Zone, °C | Setpoint, °C | Before the coil, °C | After it, °C | Flow, kg/s | Coil, W | Damper |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 12:00 | 18.05 / 18.12 | 16.0 / 16.0 | 13.0 / 13.0 | 13.0 / 13.0 | 0.030 / 0.035 | 0 / 0 | 0.30 / 0.30 |
| 12:01 | 18.51 / 18.63 | 21.0 / 21.0 | 12.4 / 12.4 | 146.1 / 146.1 | 0.030 / 0.035 | 4085 / 4708 | 0.30 / 0.30 |
| 12:02 | 19.21 / 19.44 | 21.0 / 21.0 | 13.0 / 13.0 | 146.7 / 146.7 | 0.030 / 0.035 | 4085 / 4708 | 0.30 / 0.30 |
| 12:03 | 19.95 / 20.28 | 21.0 / 21.0 | 13.0 / 13.0 | 146.7 / 146.7 | 0.030 / 0.035 | 4085 / 4708 | 0.30 / 0.30 |
| 12:04 | 20.61 / 21.00 | 21.0 / 21.0 | 13.0 / 13.0 | 146.7 / 136.6 | 0.030 / 0.035 | 4085 / 4351 | 0.30 / 0.30 |
| 12:05 ** | 21.00 / 21.11 | 21.0 / 21.0 | 13.0 / 13.0 | 91.7 / 13.0 | 0.030 / 0.035 | 2404 / 0 | 0.30 / 0.30 |
| 12:06 | 21.00 / 21.00 | 21.0 / 21.0 | 13.0 / 13.0 | 29.6 / 47.0 | 0.030 / 0.035 | 506 / 1196 | 0.30 / 0.30 |
| 12:07 | 21.00 / 21.00 | 21.0 / 21.0 | 13.0 / 13.0 | 83.9 / 78.9 | 0.030 / 0.035 | 2168 / 2319 | 0.30 / 0.30 |
| 12:08 | 21.00 / 21.00 | 21.0 / 21.0 | 13.0 / 13.0 | 63.7 / 52.3 | 0.030 / 0.035 | 1549 / 1383 | 0.30 / 0.30 |

## Minutes around the largest difference, with a limit

Model / made building. Values are the state at the end of the minute, UTC.

| Minute | Zone, °C | Setpoint, °C | Before the coil, °C | After it, °C | Flow, kg/s | Coil, W | Damper |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 12:03 | 18.92 / 19.10 | 21.0 / 21.0 | 13.0 / 13.0 | 35.0 / 35.0 | 0.100 / 0.115 | 2240 / 2582 | 0.30 / 0.30 |
| 12:04 | 19.22 / 19.44 | 21.0 / 21.0 | 13.0 / 13.0 | 35.0 / 35.0 | 0.100 / 0.115 | 2240 / 2582 | 0.30 / 0.30 |
| 12:05 | 19.48 / 19.73 | 21.0 / 21.0 | 13.0 / 13.0 | 35.0 / 35.0 | 0.100 / 0.115 | 2240 / 2582 | 0.30 / 0.30 |
| 12:06 | 19.71 / 19.98 | 21.0 / 21.0 | 13.0 / 13.0 | 35.0 / 35.0 | 0.100 / 0.115 | 2240 / 2582 | 0.30 / 0.30 |
| 12:07 | 19.90 / 20.20 | 21.0 / 21.0 | 12.9 / 13.0 | 35.0 / 35.0 | 0.100 / 0.115 | 2252 / 2582 | 0.30 / 0.30 |
| 12:08 ** | 20.07 / 20.38 | 21.0 / 21.0 | 13.0 / 13.0 | 35.0 / 35.0 | 0.100 / 0.115 | 2244 / 2582 | 0.30 / 0.30 |
| 12:09 | 20.22 / 20.54 | 21.0 / 21.0 | 13.0 / 12.8 | 35.0 / 35.0 | 0.100 / 0.115 | 2236 / 2600 | 0.30 / 0.30 |
| 12:10 | 20.35 / 20.68 | 21.0 / 21.0 | 13.0 / 13.1 | 35.0 / 35.0 | 0.100 / 0.115 | 2242 / 2574 | 0.30 / 0.30 |
| 12:11 | 20.47 / 20.80 | 21.0 / 21.0 | 13.0 / 13.0 | 35.0 / 35.0 | 0.100 / 0.115 | 2240 / 2585 | 0.30 / 0.30 |

## What it means

- The heat given to the air equals the power of the coil within 11 W in every minute, with an assumed humidity ratio of 0.008. No node is wrong, the flow is far above zero, and moist or dry air makes no difference of this size.
- The terminal of the example has no **Maximum Reheat Air Temperature**. EnergyPlus then puts the whole power of the coil into the smallest air flow. The air reaches 147 °C. A real electric coil has a safety switch that opens long before.
- Both buildings heat up after the setpoint rises and switch the coil off once the zone is warm. They do this one or two minutes apart, because leakage and load differ. In between one coil is on and the other is off, and the whole rise in temperature counts as an error. "Nothing changes" fails in the same way.
- So the error is one of timing, made large by a missing limit. With the limit it can not be larger than the limit minus the supply air temperature, here 22 K. In these seven hours both terminals were at the limit in the same minutes, so the difference was zero.
- The limit also changes the sizes that EnergyPlus chooses: the terminal gets three times the air flow, and the zone warms up more slowly. It is another building, not a corrected number.
- **Do not use the outlet of a reheat coil in the minutes after a start for a decision, and do not call such a difference a fault.** Zone temperatures are not affected in this way.
- The example keeps its terminals, so that earlier results can be repeated. For a real building, enter the limit of the installed coil.
