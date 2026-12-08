# Tutorial 01: Your First Modelica Room Models

Goal: build the simplest possible building model in Modelica, a single zone
treated as one thermal lump (a "1R1C" model), and see how it behaves:

1. **RoomCooling**: the room starts at 21 °C (70 °F) with outdoor air at 0 °C (32 °F) and cools down.
2. **RoomHeating**: same room, plus a constant 6 kW heater.
3. **RoomWeather**: same room, driven by one week of hourly Chicago winter outdoor temperatures taken from an EnergyPlus weather file, then compared with the EnergyPlus result for the same one-zone building.

## The physics

Every model uses the same energy balance on the room air:

```
C * dTRoom/dt = QHeater - UA * (TRoom - TOut)
```

| Symbol | Meaning | Value used |
| --- | --- | --- |
| `C` | Effective thermal capacitance of the zone (J/K) | 1,000,000 |
| `UA` | Envelope heat loss coefficient (W/K) | 200 |
| `TOut` | Outdoor air temperature | fixed, or from weather data |
| `QHeater` | Heating input (W) | 0, or 6,000 |

Because this is a first-order linear equation, the cooling and heating cases
have an exact "hand" solution:

```
T(t) = T_eq + (T_start - T_eq) * exp(-UA * t / C)
T_eq = TOut + QHeater / UA
```

`validate.py` compares the OpenModelica result with this exact solution.

## Files

| File | What it is |
| --- | --- |
| `RoomCooling.mo` | Room cooling toward a fixed outdoor temperature |
| `RoomHeating.mo` | Room with a constant 6 kW heater |
| `RoomWeather.mo` | Room driven by hourly outdoor temperature (linear interpolation between hours) |
| `WeatherData.mo` | 168 hourly outdoor temperatures (°C) and the initial zone temperature, generated from the EnergyPlus run |
| `simulate.mos` | OpenModelica script: simulate `RoomCooling` for 4 hours |
| `simulate_heating.mos` | OpenModelica script: simulate `RoomHeating` for 4 hours |
| `simulate_weather.mos` | OpenModelica script: simulate `RoomWeather` for 167 hours (7 days) |
| `validate.py` | Checks cooling/heating results against the exact solution |
| `validate_energyplus.py` | Checks that EnergyPlus and its Python API are installed |
| `generate_energyplus.py` | Runs EnergyPlus on a one-zone building for Jan 1–7 with Chicago weather, writes `energyplus/weather.csv` and `WeatherData.mo` |
| `energyplus/RoomCooling.idf` | The EnergyPlus input file produced by `generate_energyplus.py` (based on the EnergyPlus example `1ZoneUncontrolled.idf`) |
| `compare_models.py` | Compares Modelica vs EnergyPlus zone temperature, prints MAE/RMSE, saves `comparison.csv` and two plots |
| `energyplus_paths.py` | Small helper that finds your EnergyPlus install |

## Run it

Run everything from this folder (`labs/tutorial01`).

### 1. Cooling and heating (OpenModelica only)

```bash
omc simulate.mos
omc simulate_heating.mos
python validate.py
```

Each `omc` run writes a result file such as `RoomCooling_res.csv`, plus the
generated C code and executable. Those are ignored by git.

### 2. Weather-driven room vs EnergyPlus

EnergyPlus is only needed if you want to regenerate the weather data. The
committed `WeatherData.mo` already contains the 168 hourly values, so you can
skip straight to the Modelica run.

```bash
# optional: regenerate energyplus/weather.csv and WeatherData.mo
python validate_energyplus.py
python generate_energyplus.py

# simulate the Modelica room with that weather
omc simulate_weather.mos

# compare (needs energyplus/weather.csv and RoomWeather_res.csv)
python compare_models.py
```

If EnergyPlus is installed somewhere unusual, point the scripts at it:

```bash
# Windows PowerShell
$env:ENERGYPLUS_DIR = "C:\EnergyPlusV26-1-0"
# macOS / Linux
export ENERGYPLUS_DIR=/usr/local/EnergyPlus-26-1-0
```

`generate_energyplus.py` starts from the EnergyPlus example file
`ExampleFiles/1ZoneUncontrolled.idf` and the weather file
`WeatherData/USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw`, both of which ship
with EnergyPlus. It resets the run period to January 1–7 and asks for hourly
outdoor and zone air temperatures.

## What to look for

- **Cooling / heating:** the OpenModelica curve should sit on top of the exact
  exponential solution. `validate.py` prints `PASS` when the largest difference
  is under 0.01 °F.
- **Weather week:** the Modelica 1R1C room follows outdoor temperature closely
  and swings a lot. The EnergyPlus zone stays warmer and steadier in the cold
  stretch. The Modelica model only exchanges heat with outdoor air through one
  `UA`, while EnergyPlus runs a full surface heat balance (solar and sky
  radiation on the outside surfaces, surface convection, and the mass of each
  construction layer). That gap is the point: a simple RC model is a good
  way to learn the physics and to prototype controls, but its parameters (`C`,
  `UA`) have to be tuned, or the model extended, before it matches a detailed
  building simulation.

## Notes

- `WeatherData.mo` is plain Modelica with the weather values written in as
  constants, so this lab does not need the Modelica Buildings Library.
- Generated files (`*.c`, `*.o`, `*.exe`, `*_res.csv`, `*.log`,
  `energyplus/output/`, plots) are not committed. Re-run the steps above to
  recreate them.
