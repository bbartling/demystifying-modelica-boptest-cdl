# Sensitivity matrix

All differences are between simulations of the same model. The reference is the first case, not a measurement. A solver that agrees with another one is not more accurate for that reason.

## house

| Case | Electricity % | Heating load % | Cooling load % | Peak W % | Zone °C MAE | Zone °C RMSE | Zone °C max | Supply °C RMSE | RH % RMSE | HVAC starts | Warnings | Severe | Time s | ms per min | Memory MB |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| reference: 1 min | 0 | 0 | 0 | 0 | 0 | 0 | 0 | – | 0 | 405 | 2 | 0 | 50.62 | 0.0963 | 230.4 |
| 2 min | -0.009 | -0.03 | -0.029 | -0.018 | 0.001 | 0.0034 | 0.0275 | – | 0.0824 | 282 | 2 | 0 | 25.71 | 0.0489 | 228.4 |
| 3 min | -0.018 | -0.065 | -0.061 | -0.04 | 0.0023 | 0.0074 | 0.0574 | – | 0.1619 | 240 | 0 | 0 | 16.77 | 0.0319 | 229 |
| 5 min | -0.037 | -0.131 | -0.121 | -0.09 | 0.0048 | 0.0155 | 0.1175 | – | 0.3141 | 198 | 0 | 0 | 10.4 | 0.0198 | 228.3 |
| 10 min | -0.086 | -0.252 | -0.224 | -0.209 | 0.0107 | 0.0344 | 0.2649 | – | 0.6574 | 181 | 0 | 0 | 6.14 | 0.0117 | 228 |
| 15 min | -0.118 | -0.336 | -0.27 | -0.322 | 0.0159 | 0.051 | 0.3783 | – | 0.9559 | 162 | 0 | 0 | 4.31 | 0.0082 | 227.8 |
| conduction: ConductionFiniteDifference | 0.009 | 0.036 | 0.018 | 0.044 | 0.001 | 0.0033 | 0.0276 | – | 0.0089 | 410 | 2 | 0 | 55.71 | 0.106 | 230.4 |
| inside_convection: Simple | 1.608 | 7.395 | 1.769 | 1.773 | 0.0406 | 0.1172 | 0.6545 | – | 0.5584 | 520 | 2 | 0 | 49.3 | 0.0938 | 230.3 |
| inside_convection: AdaptiveConvectionAlgorithm | -1.304 | -5.822 | -0.477 | -4.136 | 0.0194 | 0.0606 | 0.4277 | – | 0.192 | 374 | 2 | 0 | 51.73 | 0.0984 | 230.6 |
| outside_convection: TARP | 0.002 | -2.004 | 4.876 | 0.537 | 0.0238 | 0.0964 | 1.223 | – | 0.2339 | 429 | 2 | 0 | 50.35 | 0.0958 | 230.4 |
| outside_convection: MoWiTT | -0.046 | -3.352 | 7.82 | 0.541 | 0.0303 | 0.1093 | 0.9527 | – | 0.2705 | 407 | 2 | 0 | 48.35 | 0.092 | 230.5 |
| outside_convection: AdaptiveConvectionAlgorithm | -0.34 | -1.257 | -0.945 | -0.618 | 0.0123 | 0.0469 | 0.5611 | – | 0.1159 | 452 | 2 | 0 | 45.32 | 0.0862 | 230.2 |
| zone_air: AnalyticalSolution | 0.001 | 0.003 | 0.002 | 0 | 0.0009 | 0.003 | 0.0274 | – | 0.0488 | 347 | 2 | 0 | 37.55 | 0.0714 | 230.6 |
| zone_air: EulerMethod | -0 | -0.001 | -0.001 | 0 | 0.0001 | 0.0003 | 0.0046 | – | 0.0037 | 349 | 2 | 0 | 36.87 | 0.0701 | 230.7 |

## two_zone

This model has autosized equipment. A case with other loads gets other sizes, so part of the difference is equipment.

| Case | Electricity % | Heating load % | Cooling load % | Peak W % | Zone °C MAE | Zone °C RMSE | Zone °C max | Supply °C RMSE | RH % RMSE | HVAC starts | Warnings | Severe | Time s | ms per min | Memory MB |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| reference: 1 min | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | 0 | 67.43 | 0.1283 | 242.1 |
| 2 min | -0.002 | -0.004 | -0 | -0.012 | 0.0002 | 0.0006 | 0.0062 | 0.001 | 0.0127 | 1 | 2 | 0 | 33.2 | 0.0632 | 236.2 |
| 3 min | -0.003 | -0.007 | -0.001 | -0.008 | 0.0004 | 0.001 | 0.0128 | 0.0019 | 0.0251 | 1 | 1 | 0 | 22.18 | 0.0422 | 234.3 |
| 5 min | -0.007 | -0.019 | 0.002 | -0.009 | 0.0008 | 0.0023 | 0.0266 | 0.0038 | 0.0498 | 1 | 1 | 0 | 13.6 | 0.0259 | 233 |
| 10 min | -0.019 | -0.067 | -0 | -0.025 | 0.0021 | 0.0061 | 0.0651 | 0.0089 | 0.1093 | 1 | 1 | 0 | 7.37 | 0.014 | 231.2 |
| 15 min | -0.028 | -0.089 | 0.007 | -0.036 | 0.0034 | 0.0097 | 0.1012 | 0.0137 | 0.1663 | 1 | 0 | 0 | 5.25 | 0.01 | 230.6 |
| conduction: ConductionFiniteDifference | 0 | 0.009 | -0.005 | 0.018 | 0.0004 | 0.0013 | 0.0091 | 0.0003 | 0.0053 | 1 | 2 | 0 | 98.45 | 0.1873 | 241.4 |
| inside_convection: Simple | 2.932 | 23.386 | -7.789 | 6.244 | 0.1183 | 0.2362 | 0.6425 | 0.0085 | 0.5378 | 1 | 2 | 0 | 66.4 | 0.1263 | 242.1 |
| inside_convection: AdaptiveConvectionAlgorithm | -1.766 | -21.838 | 20.483 | -8.016 | 0.1226 | 0.3165 | 1.2221 | 0.2055 | 0.8905 | 1 | 2 | 0 | 72.77 | 0.1385 | 242.3 |
| outside_convection: TARP | 0.043 | -0.729 | 1.112 | 0.59 | 0.0171 | 0.0551 | 0.4238 | 0.0555 | 0.2226 | 1 | 2 | 0 | 68.08 | 0.1295 | 241.9 |
| outside_convection: MoWiTT | -0.015 | -1.2 | 1.493 | 0.375 | 0.0233 | 0.0628 | 0.2734 | 0.0601 | 0.2334 | 1 | 2 | 0 | 68.35 | 0.13 | 241.8 |
| outside_convection: AdaptiveConvectionAlgorithm | -0.089 | -0.42 | -0.267 | -0.207 | 0.0085 | 0.0277 | 0.2203 | 0.0211 | 0.1012 | 1 | 2 | 0 | 67.12 | 0.1277 | 241.3 |
| zone_air: AnalyticalSolution | -0 | 0.001 | 0.001 | 0 | 0.0003 | 0.0009 | 0.0075 | 0.0003 | 0.0149 | 1 | 2 | 0 | 60.88 | 0.1158 | 241.4 |
| zone_air: EulerMethod | -0 | 0 | 0.001 | 0 | 0 | 0.0001 | 0.0013 | 0 | 0.0055 | 1 | 2 | 0 | 59.64 | 0.1135 | 241.2 |

EnergyPlus 26.1, {"name": "energyplus", "version": "26.1.0", "build": "6f2e40d102", "schema_sha256": "60b24d904e6fa553f773b38037a8a09730e6da1538647df552cd77db8d6704a9"}. Weather: the bundled file. 7 simulations at the same time, so times are upper values.
