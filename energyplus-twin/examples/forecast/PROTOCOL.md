# Protocol: how looks ahead are judged

Written and committed before the holdout was made. Later changes are listed at the end with their reason.

**Question.** Is the twin better than the last reading (persistence), how far ahead, and in which states of operation?

**Buildings.** All made by EnergyPlus. The measured building differs from the model in several ways at once, drawn at random: heat capacity of the room 1 to 8 times, leakage 0.6 to 1.6,
internal gains 0.6 to 1.5, thickness of the heavy layers 0.5 to 1.5, heating and cooling power 0.7 to 1.3 (house), noise of the sensors 0.02 to 0.1 K, outdoor sensor up to 1 K off,
commands recorded 0 to 3 minutes late. Weather has fronts and overcast days, so no day repeats the one before.

| Set | Seeds | Buildings | Use |
| --- | --- | --- | --- |
| factors | 7 | house, two zones; one thing wrong at a time | finding causes |
| development | 1, 2, 3 | house, two zones | choosing the rule and its two constants |
| holdout | 101 to 105 | house, two zones | judged once, with the rule of the commit that has this file |
| other structure | 201, 202 | five zones with VAV, boiler and chiller, never used for a choice | judged once |

**Looks.** Every 3 hours over two days, 4 hours ahead, each with only the readings that had arrived. Future weather is assumed. The setpoint schedule is known, as a controller knows it;
when an on-off unit switches is not known.

**Measure.** rmse / rmse of persistence for each case (one building, season and sensor), as geometric mean over cases, with the share of cases more than 5 % worse than persistence and
the worst case. The implemented ratio floors each RMSE separately at 0.02 K before division. Two errors at or below the floor therefore tie. Differences below 0.02 K above or across the floor need not tie. The earlier wording described an absolute-difference rule and was imprecise. A change to that rule requires a new protocol version. Shown by horizon (1, 5, 15, 30, 60, 120, 240 minutes), by state (unit on, unit off, steady hours, hours of use begin or end)
and by disturbance (outdoor moves more than 2 K, sun). Also beside EnergyPlus alone, the mean of five minutes and the same time yesterday.

**What may be said afterwards.** "Better than persistence at horizon h" only where the ratio is below 0.95 in the holdout and at most 10 % of the cases are more than 5 % worse. Everything
else is reported as not shown. None of this is evidence about a real building.

**Not allowed.** Changing the rule, MEMORY, PRIOR or the features after seeing the holdout and reporting the same holdout again; leaving cases out; tuning on the soak's formula building.

**Clarification after review.** The synthetic holdout screening rule remains a ratio below 0.95 and at most 10% of cases above 1.05. It is separate from the live per-point comparison described in [LIVE.md](../../LIVE.md).
