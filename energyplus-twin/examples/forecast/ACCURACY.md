# How accurate is a prediction, and when is it better than the last reading?

[Forecasts](../../FORECAST.md) | [Live predictions](../../LIVE.md) | [Protocol](PROTOCOL.md)

**All buildings here are made by EnergyPlus. Nothing has been compared with a real building.** The measured building always differs from the model that predicts. The rule was fixed in the commit that has the [protocol](PROTOCOL.md) (`ca9c54c`), before the holdout was made, and was not changed afterwards.

## Result

Error of the twin divided by the error of "the last reading stays" (persistence). In brackets: share of cases that are more than 5 % worse than persistence. **Bold**: may be called better, by the rule of the protocol (below 0.95, and at most 10 % of the cases worse).

| Holdout | 1 min | 5 min | 15 min | 30 min | 1 h | 2 h | 4 h |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| House with an on-off heat pump, 15 cases | **0.69** (7 %) | 0.87 (27 %) | **0.69** (7 %) | **0.76** (7 %) | 0.84 (20 %) | 0.68 (20 %) | **0.34** (0 %) |
| Two zones with VAV, 30 cases | **0.82** (7 %) | **0.78** (3 %) | **0.73** (3 %) | **0.65** (0 %) | **0.45** (0 %) | **0.38** (7 %) | **0.28** (0 %) |
| Five zones, never used for a choice, 30 cases | **0.81** (10 %) | **0.73** (3 %) | **0.62** (3 %) | **0.47** (3 %) | **0.40** (7 %) | **0.37** (0 %) | **0.20** (0 %) |

A case is one sensor of one made building in one season. Sensors of the same building are not independent, so 30 cases of the five zones are only two made buildings in three seasons.

What this does **not** show:

- **House at 5 minutes, 1 and 2 hours.** Better in the middle, and clearly worse in every fourth or fifth case (up to 2.2 times). A heat pump that goes on a few minutes earlier or later than predicted is the reason to expect. With the unit on, 5 minutes ahead is 1.19: worse than the last reading.
- **The twin is not the best simple answer at every horizon.** "The same time yesterday" is better for the two zones at 2 h (0.28) and 4 h (0.13), and for the five zones at 4 h (0.16). Their days repeat by schedule. A twin earns its place there when the schedule or the weather changes.
- **EnergyPlus without a correction is much worse than the last reading** at 1 and 5 minutes in every building (3 to 22 times). An uncalibrated model alone is no short-term forecast.
- Small numbers: at one minute the errors are 0.07 to 0.12 K beside a sensor noise of 0.02 to 0.1 K.
- A fault of the building is not found better because of this. The finding compares with EnergyPlus alone, see [FORECAST.md](../../FORECAST.md).

By state and disturbance, holdout: `accuracy.py` prints the rows *unit on*, *unit off*, *hours of use begin or end*, *steady hours*, *outdoor moves more than 2 K* and *sun*. The advantage is largest where the use of the building changes (house 0.45, two zones 0.37, five zones 0.39 at one hour) and small in steady hours of the house (0.93).

## Why the old rule was 13 times worse in the soak

The live soak has a formula as its building. Its room follows the heating slowly; the room of the model answers a change of the unit about 6 times faster. The old rule added the **whole** simulated change of the next minute to the last reading, and forgot in 5 minutes what it had learned.

One thing was made wrong at a time (`lab.py --set factors`, 66 cases). The error one minute ahead in K, house in winter, old rule; persistence has 0.49 unless noted:

| Wrong | Error | Verdict |
| --- | ---: | --- |
| nothing | 0.02 | the engine, the clock and the order of steps are right |
| sensor noise | 0.06 | harmless |
| sensor 1 K high | 0.06 | harmless, the correction takes it away |
| no lead-in; 2 hours of it | 0.08; 0.02 | harmless at one minute, not for hours |
| no sun measured; outdoor 2 K high; weather once an hour | 0.07; 0.08; 0.04 | harmless at one minute |
| leakage +40 %; gains +25 %; slab half | 0.02; 0.02; 0.03 | harmless at one minute |
| stamps 1 minute late; 5 minutes old | 0.32; 0.86 (persistence 0.67; 0.80) | matters |
| commands recorded 5 minutes late | 0.98 | **twice as bad as persistence** |
| unit not connected to the model | 0.56 | worse than persistence |
| **room holds 6 times the heat** | 0.93 (persistence 0.10) | **9 times worse** |

So the cause in the soak was the heat capacity of the room, not the start, the weather, the mapping or the clock (lag 0). Late commands have the same effect and are the first thing to check on a real device.

## The rule now

`learned-v1` ([`blend.py`](../../twin_server/blend.py)): the prediction is the last reading plus a **share** of the simulated change. The share, and three smaller terms, are learned for each sensor and each distance from the last three days, and begin at "believe all of it". When the model reacts too fast the share falls. It costs 3 ms a minute for 100 sensors. `"correction": "recent"` keeps the old rule, and old records keep their identity.

Development (seeds 1 to 3, used for choosing), one minute ahead: house 2.07 to 0.35, two zones 0.91 to 0.81. The looks ahead of the protocol are harder than that comparison, because future commands and weather are assumed there.

The soak repeated with this rule, last of four days: 0.049 K, the last reading 0.068 K, EnergyPlus alone 2.8 K. Before, it was 0.88 K beside 0.069 K. This building showed the cause, so it is a check of the repair and **no** independent evidence. The holdout is.

A made hospital with 55 sensors is in [RESULTS.md](../scale/RESULTS.md#looks-4-hours-ahead-for-the-hospital).

## Heat in walls and floors

EnergyPlus can not continue a run that ended, so a new segment repeats recorded hours first (lead-in). Difference from a simulation that never stopped, first hour, K:

| Lead-in | House, winter | House, summer | Two zones, summer |
| --- | ---: | ---: | ---: |
| 1 h | 1.15 | 1.54 | 0.54 |
| 12 h (before) | 0.30 | 0.22 | 0.10 |
| 24 h | 0.41 | 0.54 | 0.01 |
| 48 h (now) | 0.15 | 0.15 | 0.00 |
| 72 h | 0.09 | 0.09 | 0.01 |

More is not always better: 24 h was worse than 12 h for the house, probably because of the hour of the day at which it begins. The live service now asks for 48 h, and takes less (never below 12 h) when the building is so large that the lead-in would not be done in time.

## Do it again

```powershell
python energyplus-twin/examples/forecast/lab.py --set holdout --ahead --workers 6 --out OUT      # 30 cases, about 12 minutes on 8 cores
python energyplus-twin/examples/forecast/lab.py --set "other structure" --ahead --workers 6 --out OUT2
python energyplus-twin/examples/forecast/accuracy.py OUT
```

These seeds are used up: another rule needs another holdout.
