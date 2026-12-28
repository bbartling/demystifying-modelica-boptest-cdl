# One-minute forecasts of made days

Written by `benchmark.py`. **Everything here is synthetic.** The readings come from a changed copy of the two-zone model with sensor noise, delays, gaps and corrections. These numbers do not describe a real building.

EnergyPlus 26.1.0 (6f2e40d102). 720 minutes of lead-in, then 1440 decisions a day. “Nothing changes” repeats the last reading that had arrived. “Mean of five” averages the last five and so removes noise without any physics. **Worse** marks a forecast that loses against either.

## Summer

| Point | Period | Forecast MAE | RMSE | Bias | Worst | Nothing changes MAE | RMSE | Mean of five RMSE | EnergyPlus alone RMSE | Scored |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| ZA-T, degC | all | 0.0456 | 0.0576 | -0.0002 | 0.2801 at 07-15 12:03 UTC | 0.0583 | 0.0762 | 0.0634 | 0.4278 | 1429 of 1440 |
| ZA-T, degC | unoccupied | 0.0433 | 0.0539 | 0.0014 | -0.1872 at 07-15 10:56 UTC | 0.0573 | 0.074 | 0.0589 | 0.4185 | 746 of 746 |
| ZA-T, degC | transition | 0.0667 | 0.0933 | 0.0389 | 0.2801 at 07-15 12:03 UTC | 0.0622 | 0.0997 | 0.1098 | 0.3875 | 59 of 59 |
| ZA-T, degC | occupied | 0.0463 | 0.0575 | -0.0056 | 0.1627 at 07-15 12:53 UTC | 0.0592 | 0.0763 | 0.0626 | 0.4423 | 624 of 624 |
| ZB-T, degC | all | 0.0514 | 0.0734 | 0.0008 | 0.49 at 07-15 12:04 UTC | 0.0663 | 0.1153 | 0.1659 | 0.3701 | 1414 of 1440 |
| ZB-T, degC | unoccupied | 0.0476 | 0.0602 **worse** | -0.0029 | 0.229 at 07-15 23:35 UTC | 0.0578 | 0.0768 | 0.0581 | 0.4858 | 748 of 748 |
| ZB-T, degC | transition | 0.1754 | 0.2225 | 0.0434 | 0.49 at 07-15 12:04 UTC | 0.275 | 0.4048 | 0.7362 | 0.4392 | 60 of 60 |
| ZB-T, degC | occupied | 0.0437 | 0.0565 | 0.0011 | -0.2247 at 07-15 19:20 UTC | 0.0561 | 0.0867 | 0.0801 | 0.0953 | 606 of 606 |
| AHU-SAT, degC | all | 0.0865 | 0.1085 | -0.0004 | -0.354 at 07-15 21:31 UTC | 0.1178 | 0.1669 | 0.1517 | 0.1033 | 1429 of 1440 |
| AHU-FLOW, kg/s | all | 0.0047 | 0.007 | -0.0 | -0.0586 at 07-15 12:02 UTC | 0.0064 | 0.0151 | 0.0176 | 0.0737 | 1433 of 1440 |
| ZA-FLOW, kg/s | all | 0.0026 | 0.0032 | 0.0 | -0.0096 at 07-16 01:12 UTC | 0.0035 | 0.0044 | 0.0033 | 0.0054 | 1436 of 1440 |
| ZB-FLOW, kg/s | all | 0.0032 | 0.0056 | 0.0 | 0.062 at 07-15 23:01 UTC | 0.0041 | 0.014 | 0.0171 | 0.069 | 1433 of 1440 |
| ZA-DAT, degC | all | 0.1886 | 1.9263 **worse** | 0.0004 | 69.63 at 07-15 12:01 UTC | 0.2124 | 2.3592 | 1.8333 | 2.3764 | 1436 of 1440 |
| ZB-DAT, degC | all | 0.0891 | 0.1129 | 0.0006 | 0.4283 at 07-15 23:17 UTC | 0.1184 | 0.1713 | 0.1579 | 0.1078 | 1438 of 1440 |
| ZA-REHEAT, W | all | 3.1277 | 51.1936 | -0.0015 | 1837.6277 at 07-15 12:01 UTC | 3.492 | 84.0292 | 65.2063 | 66.0531 | 1435 of 1440 |
| ZB-REHEAT, W | all | 0.0 | 0.0 | 0.0 | 0.0 at 07-15 06:01 UTC | 0.0 | 0.0 | 0.0 | 0.0 | 1435 of 1440 |

## Summer, other weather

| Point | Period | Forecast MAE | RMSE | Bias | Worst | Nothing changes MAE | RMSE | Mean of five RMSE | EnergyPlus alone RMSE | Scored |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| ZA-T, degC | all | 0.0446 | 0.0575 | -0.0 | 0.3207 at 07-22 12:02 UTC | 0.0549 | 0.074 | 0.0628 | 0.4274 | 1432 of 1440 |
| ZA-T, degC | unoccupied | 0.0436 | 0.0543 | 0.0013 | -0.2171 at 07-22 10:53 UTC | 0.0547 | 0.0722 | 0.06 | 0.4168 | 747 of 747 |
| ZA-T, degC | transition | 0.0722 | 0.1018 | 0.0454 | 0.3207 at 07-22 12:02 UTC | 0.0732 | 0.1037 | 0.1063 | 0.3831 | 60 of 60 |
| ZA-T, degC | occupied | 0.0431 | 0.0552 | -0.0059 | -0.1942 at 07-22 15:03 UTC | 0.0535 | 0.0728 | 0.0604 | 0.4437 | 625 of 625 |
| ZB-T, degC | all | 0.0522 | 0.0738 | 0.0007 | 0.5303 at 07-22 12:06 UTC | 0.0686 | 0.1154 | 0.1663 | 0.3768 | 1413 of 1440 |
| ZB-T, degC | unoccupied | 0.0482 | 0.0608 **worse** | -0.0039 | 0.1843 at 07-22 23:31 UTC | 0.0605 | 0.0778 | 0.0591 | 0.4981 | 748 of 748 |
| ZB-T, degC | transition | 0.1881 | 0.2287 | 0.0584 | 0.5303 at 07-22 12:06 UTC | 0.2675 | 0.4105 | 0.744 | 0.4222 | 60 of 60 |
| ZB-T, degC | occupied | 0.0436 | 0.0544 | 0.0007 | -0.1893 at 07-22 20:31 UTC | 0.0589 | 0.0832 | 0.0735 | 0.084 | 605 of 605 |
| AHU-SAT, degC | all | 0.0865 | 0.1094 | 0.0005 | 0.3506 at 07-23 00:03 UTC | 0.1159 | 0.1674 | 0.1525 | 0.1039 | 1430 of 1440 |
| AHU-FLOW, kg/s | all | 0.0048 | 0.0071 | -0.0 | 0.0593 at 07-22 23:01 UTC | 0.0064 | 0.0152 | 0.0179 | 0.0735 | 1434 of 1440 |
| ZA-FLOW, kg/s | all | 0.0026 | 0.0032 | -0.0 | 0.0108 at 07-22 08:34 UTC | 0.0035 | 0.0043 | 0.0033 | 0.0055 | 1431 of 1440 |
| ZB-FLOW, kg/s | all | 0.0031 | 0.0055 | -0.0 | 0.061 at 07-22 23:01 UTC | 0.0041 | 0.0139 | 0.017 | 0.0693 | 1438 of 1440 |
| ZA-DAT, degC | all | 0.1771 | 1.6121 | 0.0004 | 58.1349 at 07-22 12:01 UTC | 0.2258 | 2.7917 | 2.1701 | 2.2153 | 1437 of 1440 |
| ZB-DAT, degC | all | 0.0865 | 0.1095 | -0.0003 | 0.4181 at 07-22 17:45 UTC | 0.1188 | 0.1711 | 0.1554 | 0.1037 | 1433 of 1440 |
| ZA-REHEAT, W | all | 3.2102 | 42.2231 | -0.8144 | 1430.6277 at 07-22 12:01 UTC | 4.1965 | 99.3315 | 77.0973 | 60.032 | 1435 of 1440 |
| ZB-REHEAT, W | all | 0.0 | 0.0 | 0.0 | 0.0 at 07-22 06:01 UTC | 0.0 | 0.0 | 0.0 | 0.0 | 1437 of 1440 |

## Mild

| Point | Period | Forecast MAE | RMSE | Bias | Worst | Nothing changes MAE | RMSE | Mean of five RMSE | EnergyPlus alone RMSE | Scored |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| ZA-T, degC | all | 0.0447 | 0.057 | -0.0001 | -0.3297 at 04-15 12:03 UTC | 0.0597 | 0.1041 | 0.1356 | 0.1667 | 1429 of 1440 |
| ZA-T, degC | unoccupied | 0.0419 | 0.0522 | 0.002 | -0.183 at 04-15 10:56 UTC | 0.0546 | 0.0713 | 0.0584 | 0.1623 | 746 of 746 |
| ZA-T, degC | transition | 0.0686 | 0.1002 | 0.0043 | -0.3297 at 04-15 12:03 UTC | 0.1478 | 0.3728 | 0.6026 | 0.2234 | 59 of 59 |
| ZA-T, degC | occupied | 0.0459 | 0.0569 | -0.003 | 0.1627 at 04-15 12:53 UTC | 0.0574 | 0.0748 | 0.0605 | 0.1656 | 624 of 624 |
| ZB-T, degC | all | 0.0494 | 0.0729 | 0.0006 | 0.5547 at 04-15 12:08 UTC | 0.0641 | 0.1041 | 0.1453 | 0.6509 | 1414 of 1440 |
| ZB-T, degC | unoccupied | 0.0437 | 0.0552 | -0.0016 | 0.1883 at 04-15 10:05 UTC | 0.058 | 0.0756 | 0.0608 | 0.8819 | 748 of 748 |
| ZB-T, degC | transition | 0.1767 | 0.2335 | 0.0262 | 0.5547 at 04-15 12:08 UTC | 0.2392 | 0.3599 | 0.6449 | 0.4774 | 60 of 60 |
| ZB-T, degC | occupied | 0.0438 | 0.0568 | 0.0008 | -0.2359 at 04-15 19:20 UTC | 0.0542 | 0.0737 | 0.0591 | 0.078 | 606 of 606 |
| AHU-SAT, degC | all | 0.0865 | 0.1083 | -0.0004 | -0.3537 at 04-15 21:31 UTC | 0.1179 | 0.1682 | 0.1529 | 0.1032 | 1429 of 1440 |
| AHU-FLOW, kg/s | all | 0.0047 | 0.0079 | -0.0 | -0.1077 at 04-15 12:08 UTC | 0.0066 | 0.0157 | 0.0183 | 0.0629 | 1433 of 1440 |
| ZA-FLOW, kg/s | all | 0.0026 | 0.0032 | 0.0 | -0.0096 at 04-16 01:12 UTC | 0.0035 | 0.0044 | 0.0033 | 0.0054 | 1436 of 1440 |
| ZB-FLOW, kg/s | all | 0.0031 | 0.0066 | 0.0 | -0.1122 at 04-15 12:08 UTC | 0.0043 | 0.0146 | 0.0177 | 0.0586 | 1433 of 1440 |
| ZA-DAT, degC | all | 0.2012 | 2.1781 | 0.0004 | 78.4577 at 04-15 12:05 UTC | 0.564 | 6.8063 | 6.8841 | 3.0001 | 1436 of 1440 |
| ZB-DAT, degC | all | 0.0884 | 0.1122 | 0.0006 | 0.3462 at 04-15 15:17 UTC | 0.1186 | 0.1725 | 0.1587 | 0.107 | 1438 of 1440 |
| ZA-REHEAT, W | all | 4.8427 | 77.1129 | 0.0008 | 2677.3374 at 04-15 12:05 UTC | 16.8098 | 240.0005 | 242.7845 | 76.7481 | 1435 of 1440 |
| ZB-REHEAT, W | all | 0.0 | 0.0 | 0.0 | 0.0 at 04-15 06:01 UTC | 0.0 | 0.0 | 0.0 | 0.0 | 1435 of 1440 |

## Winter

| Point | Period | Forecast MAE | RMSE | Bias | Worst | Nothing changes MAE | RMSE | Mean of five RMSE | EnergyPlus alone RMSE | Scored |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| ZA-T, degC | all | 0.0458 | 0.0624 | -0.0001 | 0.5151 at 01-20 13:15 UTC | 0.0646 | 0.1138 | 0.175 | 0.1044 | 1429 of 1440 |
| ZA-T, degC | unoccupied | 0.0412 | 0.0533 | -0.0027 | -0.1804 at 01-20 10:56 UTC | 0.0555 | 0.0729 | 0.0615 | 0.1172 | 745 of 745 |
| ZA-T, degC | transition | 0.1215 | 0.1619 | 0.0269 | 0.5151 at 01-20 13:15 UTC | 0.275 | 0.4346 | 0.8048 | 0.247 | 60 of 60 |
| ZA-T, degC | occupied | 0.044 | 0.0548 | 0.0005 | -0.143 at 01-20 21:16 UTC | 0.0551 | 0.0718 | 0.0582 | 0.0518 | 624 of 624 |
| ZB-T, degC | all | 0.0478 | 0.0609 | 0.0002 | -0.2421 at 01-21 00:04 UTC | 0.0587 | 0.0772 | 0.0676 | 0.8519 | 1414 of 1440 |
| ZB-T, degC | unoccupied | 0.0452 | 0.0567 | -0.006 | -0.1814 at 01-21 02:25 UTC | 0.0586 | 0.0762 | 0.0595 | 1.0732 | 747 of 747 |
| ZB-T, degC | transition | 0.0822 | 0.1031 | -0.0389 | -0.2421 at 01-21 00:04 UTC | 0.08 | 0.1099 | 0.1632 | 0.8348 | 60 of 60 |
| ZB-T, degC | occupied | 0.0476 | 0.0603 | 0.0117 | 0.2061 at 01-20 15:57 UTC | 0.0567 | 0.0744 | 0.0604 | 0.4519 | 607 of 607 |
| AHU-SAT, degC | all | 0.1011 | 0.1307 | -0.0011 | 0.6165 at 01-20 13:07 UTC | 0.1165 | 0.1584 | 0.137 | 1.7669 | 1429 of 1440 |
| AHU-FLOW, kg/s | all | 0.0044 | 0.0058 | 0.0 | 0.0462 at 01-21 00:01 UTC | 0.0059 | 0.0083 | 0.0076 | 0.0488 | 1433 of 1440 |
| ZA-FLOW, kg/s | all | 0.0026 | 0.0032 | 0.0 | -0.0096 at 01-21 01:12 UTC | 0.0035 | 0.0044 | 0.0033 | 0.0054 | 1436 of 1440 |
| ZB-FLOW, kg/s | all | 0.0028 | 0.0041 | 0.0 | 0.0471 at 01-21 00:02 UTC | 0.0036 | 0.0061 | 0.0062 | 0.0444 | 1433 of 1440 |
| ZA-DAT, degC | all | 0.23 | 1.4644 | 0.0012 | 37.6524 at 01-20 13:12 UTC | 0.4591 | 4.6717 | 5.8866 | 3.2404 | 1436 of 1440 |
| ZB-DAT, degC | all | 0.1016 | 0.1326 | 0.0 | 0.8241 at 01-20 13:01 UTC | 0.1151 | 0.16 | 0.1408 | 1.764 | 1438 of 1440 |
| ZA-REHEAT, W | all | 7.8267 | 55.5035 | 0.0642 | 1233.7512 at 01-20 13:12 UTC | 14.43 | 163.1879 | 205.4459 | 130.7669 | 1435 of 1440 |
| ZB-REHEAT, W | all | 0.0 | 0.0 | 0.0 | 0.0 at 01-20 06:01 UTC | 0.0 | 0.0 | 0.0 | 0.0 | 1435 of 1440 |

## Time, memory and restart

| Day | Steps | Whole run | Step p50 | p95 | p99 | Largest | Engine memory | Withheld | Resumed after | Largest difference | Same hash |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Summer | 2160 | 3.9 s | 0.49 ms | 0.68 ms | 0.92 ms | 4.17 ms | 239.8 MB | 0 | 1337 steps | 0.0 | yes |
| Summer, other weather | 2160 | 3.89 s | 0.49 ms | 0.68 ms | 0.9 ms | 4.21 ms | 240.3 MB | 0 | 1337 steps | 0.0 | yes |
| Mild | 2160 | 3.79 s | 0.47 ms | 0.58 ms | 0.66 ms | 6.24 ms | 240.1 MB | 0 | 1337 steps | 0.0 | yes |
| Winter | 2160 | 3.74 s | 0.47 ms | 0.58 ms | 0.67 ms | 6.39 ms | 239.5 MB | 0 | 1337 steps | 0.0 | yes |

Two days ran at the same time on one desktop computer. The days ran faster than the clock, so nothing here shows how the server behaves over weeks.
