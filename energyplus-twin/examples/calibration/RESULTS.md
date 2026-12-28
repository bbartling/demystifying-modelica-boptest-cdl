# Calibration from bills, before any point data

Written by `billing_plan.py`. **Building, bills and weather are made.** The true values are known here only because of that.

EnergyPlus 26.1.0 (6f2e40d102), 279 simulated years. Twelve electricity and twelve gas bills of 2025, read on different days, are for fitting. The 24 bills of 2026, with weather that is 1.2 K warmer and has other cold spells, were compared once at the end.

## The plan

| Open number | Assumed | Range | Spread of the assumption | Unit | Source | Changes | Bills decide it? | With hourly electricity? |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| infiltration_ach | 0.3 | 0.1 to 0.9 | 0.15 | air changes per hour | assumed, never measured | Zone A Infiltration, Zone B Infiltration | **fitted**; 19 % of the doubt remains | yes; 18 % remains |
| plugs_factor | 1.0 | 0.6 to 1.6 | 0.2 | times 500 W in zone A and 3,500 W in zone B (6.25 and 43.75 W/m²) | counted once during a visit | Zone A Gains, Zone B Gains | **fitted**; 11 % of the doubt remains | yes; 10 % remains |
| lights_w_m2 | 8.0 | 3.0 to 16.0 | 2.5 | W/m² | typical for the age of the building | Zone A Lights, Zone B Lights | no, more parameters than the data support (2); 23 % of the doubt remains | yes; 22 % remains |
| burner_efficiency | 0.8 | 0.7 to 0.95 | 0.04 | gas to heat | name plate | every Coil:Heating:Fuel | no, looks like infiltration_ach (similarity 0.994); 95 % of the doubt remains | no, looks like infiltration_ach (similarity 0.993); 91 % remains |
| cooling_cop | 3.0 | 2.2 to 4.0 | 0.3 | at rated conditions, high speed | name plate | AHU Cooling Coil | no, too weak: one prior standard deviation moves the data by 0.72 measurement uncertainties; 87 % of the doubt remains | no, looks like a combination of the chosen parameters; 49 % remains |

- Fixed: all schedules and setpoints. Reason: read from the control system, so they are known.
- Fixed: minimum terminal flows. Reason: from the commissioning report.
- Fixed: walls, roof, floor. Reason: from the drawings; their loss looks like infiltration in a bill.
- Fixed: fan. Reason: no measurement that shows it alone.
- Fixed: convection, heat balance, time step. Reason: choices of the solver, never fitted to bills.

All five together have a condition number of 199.82, the chosen ones 2.47. 24 observations of tier 0 support at most 2 parameters: 5 independent observations each, and 2 for this kind of data.

Slopes from steps of 5 % and 15 % of the range differ by 1 % for infiltration_ach, 0 % for plugs_factor, 0 % for lights_w_m2, 0 % for burner_efficiency, 1 % for cooling_cop.

## Fit

| Start | Found | Misfit, in bill uncertainties | At a bound |
| --- | --- | --- | --- |
| infiltration_ach 0.5, plugs_factor 0.9333 | infiltration_ach 0.4348, plugs_factor 1.1416 | 0.5733 | no |
| infiltration_ach 0.3, plugs_factor 1.2667 | infiltration_ach 0.4348, plugs_factor 1.1416 | 0.5733 | no |
| infiltration_ach 0.7, plugs_factor 0.7111 | infiltration_ach 0.4348, plugs_factor 1.1416 | 0.5733 | no |

True values: infiltration_ach 0.44, plugs_factor 1.12. A fitted value also absorbs the errors of what stayed fixed (lights_w_m2 8.6, burner_efficiency 0.79, cooling_cop 2.85 in truth), so it is not the true one.

## Bills against the model

| Fuel | Year | Fitted numbers p | NMBE before | CV(RMSE) before | NMBE after | CV(RMSE) after | Within 5 % and 15 % |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| electricity | 2025, fitted | 2 | 10.4 % | 10.6 % | -0.21 % | 1.35 % | yes |
| electricity | 2026, not used | 0 | 11.07 % | 11.3 % | 0.54 % | 1.43 % | yes |
| gas | 2025, fitted | 2 | 17.69 % | 23.95 % | -0.46 % | 1.16 % | yes |
| gas | 2026, not used | 0 | 18.42 % | 25.54 % | 0.38 % | 2.73 % | yes |

n is 12 for each line. NMBE is the sum of measured minus simulated over (n − p) times the mean bill, CV(RMSE) the root of the squared sum over (n − p), over the mean bill. The limits are the monthly limits usually quoted from ASHRAE Guideline 14. Meeting them here is no statement of compliance: the bills are made, and the guideline asks for more than two numbers.

## Two numbers that look alike in a bill: burner_efficiency and infiltration_ach

Their effects have a similarity of -0.994. Each line holds the first at one value and fits the second and the other fitted numbers again.

| burner_efficiency, held | infiltration_ach, fitted | Misfit | Do the bills allow it? |
| --- | --- | --- | --- |
| 0.72 | 0.3809 | 0.5271 | yes |
| 0.76 | 0.4081 | 0.4916 | yes |
| 0.8 | 0.4348 | 0.5733 | yes |
| 0.84 | 0.4612 | 0.7088 | no |
| 0.88 | 0.4874 | 0.8601 | no |

The bills allow 3 of 5 lines, with infiltration_ach from 0.3809 to 0.4348. Fitting both at once gives burner_efficiency 0.7507, infiltration_ach 0.4022, misfit 0.4889. With the assumption counted as one more measurement it gives burner_efficiency 0.768, infiltration_ach 0.4137, misfit 0.5017. True values: burner_efficiency 0.79, infiltration_ach 0.44.

A flue gas test of the burner, or a blower door test of the building, measures one of them directly. An hourly electricity meter hardly helps here: see the last column of the plan.

## Bills

| From | To, not included | Fuel | kWh | Use |
| --- | --- | --- | ---: | --- |
| 2025-01-01 | 2025-02-03 | electricity | 4879.0 | train |
| 2025-02-03 | 2025-03-03 | electricity | 4189.8 | train |
| 2025-03-03 | 2025-04-05 | electricity | 5134.1 | train |
| 2025-04-05 | 2025-05-03 | electricity | 4370.1 | train |
| 2025-05-03 | 2025-06-04 | electricity | 5233.9 | train |
| 2025-06-04 | 2025-07-03 | electricity | 4903.1 | train |
| 2025-07-03 | 2025-08-04 | electricity | 5930.1 | train |
| 2025-08-04 | 2025-09-04 | electricity | 5322.4 | train |
| 2025-09-04 | 2025-10-03 | electricity | 4904.8 | train |
| 2025-10-03 | 2025-11-05 | electricity | 5233.7 | train |
| 2025-11-05 | 2025-12-03 | electricity | 4338.9 | train |
| 2025-12-03 | 2026-01-01 | electricity | 4318.2 | train |
| 2025-01-01 | 2025-01-29 | gas | 1263.5 | train |
| 2025-01-29 | 2025-03-01 | gas | 1258.7 | train |
| 2025-03-01 | 2025-03-29 | gas | 622.7 | train |
| 2025-03-29 | 2025-04-30 | gas | 598.7 | train |
| 2025-04-30 | 2025-05-29 | gas | 201.5 | train |
| 2025-05-29 | 2025-06-30 | gas | 28.1 | train |
| 2025-06-30 | 2025-07-30 | gas | 2.8 | train |
| 2025-07-30 | 2025-08-31 | gas | 16.8 | train |
| 2025-08-31 | 2025-09-29 | gas | 83.9 | train |
| 2025-09-29 | 2025-10-30 | gas | 351.8 | train |
| 2025-10-30 | 2025-12-01 | gas | 734.9 | train |
| 2025-12-01 | 2026-01-01 | gas | 1420.4 | train |
| 2026-01-01 | 2026-02-03 | electricity | 4936.8 | validation |
| 2026-02-03 | 2026-03-03 | electricity | 4233.3 | validation |
| 2026-03-03 | 2026-04-05 | electricity | 5200.6 | validation |
| 2026-04-05 | 2026-05-03 | electricity | 4529.1 | validation |
| 2026-05-03 | 2026-06-04 | electricity | 5308.2 | validation |
| 2026-06-04 | 2026-07-03 | electricity | 5003.1 | validation |
| 2026-07-03 | 2026-08-04 | electricity | 6061.8 | validation |
| 2026-08-04 | 2026-09-04 | electricity | 5430.1 | validation |
| 2026-09-04 | 2026-10-03 | electricity | 4789.0 | validation |
| 2026-10-03 | 2026-11-05 | electricity | 5366.1 | validation |
| 2026-11-05 | 2026-12-03 | electricity | 4293.7 | validation |
| 2026-12-03 | 2027-01-01 | electricity | 4354.6 | validation |
| 2026-01-01 | 2026-01-29 | gas | 1204.5 | validation |
| 2026-01-29 | 2026-03-01 | gas | 1227.4 | validation |
| 2026-03-01 | 2026-03-29 | gas | 704.7 | validation |
| 2026-03-29 | 2026-04-30 | gas | 449.1 | validation |
| 2026-04-30 | 2026-05-29 | gas | 128.4 | validation |
| 2026-05-29 | 2026-06-30 | gas | 37.0 | validation |
| 2026-06-30 | 2026-07-30 | gas | 1.3 | validation |
| 2026-07-30 | 2026-08-31 | gas | 6.9 | validation |
| 2026-08-31 | 2026-09-29 | gas | 66.8 | validation |
| 2026-09-29 | 2026-10-30 | gas | 413.9 | validation |
| 2026-10-30 | 2026-12-01 | gas | 634.6 | validation |
| 2026-12-01 | 2027-01-01 | gas | 1212.6 | validation |
