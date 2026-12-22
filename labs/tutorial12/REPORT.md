# Offline replay report

Record: `SITE-A/HP-1/heating-01`. Origin: synthetic: public BOPTEST benchmark with added sensor errors, no building and no client data.

Written by `replay.py` from saved files. Nothing was read from or written to a building.

## Control replay

Design calls: compiled CDL FMU on the logged zone temperature (384 intervals of 15 min). Generated JavaScript: same calls. Python port: same calls.

| Item | Result |
| --- | --- |
| Intervals where the BAS and the design call differ | 129 |
| Intervals under operator override (counted apart) | 28, of which 8 differ |
| BAS switches | 4.75 h off, 6.5 h on, 23.75 h off, 28.75 h on, 31.5 h off, 39.25 h on, 50.25 h off, 54 h on, 71.75 h off, 75.5 h on |
| Design switches | 24.25 h off, 76 h on |

## Plant replay

The twin received the logged setpoint. Windows are 4 h. A window is judged only if its data pass.

| Case | Valid | No load | Invalid | Comparison | Reasons after hour 12 |
| --- | ---: | ---: | ---: | --- | --- |
| as logged | 18 | 3 | 3 | usable | none |
| clock 30 min late | 0 | 0 | 24 | **not usable** | measurements and commands are 30 min apart; weather does not match |
| flow missing for 6 h | 16 | 3 | 5 | usable | missing flow_kg_s |
| supply sensor +1 K after hour 48 | 7 | 3 | 14 | **not usable** | heat meter and flow x dT disagree |

The first 12 h are invalid in every case: the log does not say how warm the floor was. The last three cases add one known fault to the same log.

Held-out period, as logged (12 of 12 windows):

| | Log | Twin | Difference |
| --- | ---: | ---: | ---: |
| Heat into the water | 205.2 kWh | 213.5 kWh | -3.9% |
| Compressor electricity | 73.2 kWh | 73.1 kWh | +0.1% |

## Correction

Fitted on hours 12-48, tested on hours 48-96. Decision: **proposed for review**.

| | Prior | Fitted | Allowed | Error before | Error after |
| --- | ---: | ---: | --- | ---: | ---: |
| Zone offset | 0 K | -0.15 K | ±0.5 K | 0.159 K | 0.028 K |
| Heat gain | 1 | 0.974 | 0.9 to 1.1 | 272 W | 178 W |

The correction is applied to twin output only. To roll back, use the prior. It does not say whether a sensor, the meter or the equipment is the cause.

## Capacity

Verdict: **inconclusive**. The log has 2 h in a row at full compressor speed, but these are missing: heat meter calibration, defrost status, lockout status, rated conditions.
