# Lesson 02 — Modelica and building physics

[Course home](../../README.md) | [Previous: Lesson 01](../tutorial01/README.md) | [Next: Lesson 03](../tutorial03/README.md)

![The little house: a 10 m x 8 m x 3 m box with a gable roof over an attic, a south window and a north door, shown in the OpenStudio Application](../tutorial01/images/openstudio_app_house.png)

*This lesson's building: the Lesson 01 house (Chicago O'Hare TMY3 weather). Every lesson uses the same house, defined once in [labs/house.json](../house.json).*

## Learning objectives

Reduce the Lesson 01 house to a single-zone thermal model built from the first law of thermodynamics: derive its conductance UA and capacitance C from the actual walls, window, door, ceiling, attic and slab, compile it with OpenModelica, independently validate its numerical solution, and compare it against the same house simulated in detail by EnergyPlus for a Chicago winter week. This lesson is native Modelica, not ASHRAE CDL. We will introduce standardized control blocks later.

## Directory checklist — before and after running

~~~text
tutorial02/
  README.md
  RoomCooling.mo
  RoomHeating.mo
  RoomWeather.mo
  simulate.mos
  simulate_heating.mos
  simulate_weather.mos
  run_all.py
  house_rc.py                    # UA and C from labs/house.json
  house_energyplus.py            # free-floating house in EnergyPlus (also used by Lesson 03)
  validate.py
  validate_energyplus.py
  energyplus_paths.py
  generate_energyplus.py
  compare_models.py
~~~

After the full run, expect the following additional key outputs (not an exhaustive compiler inventory):

~~~text
tutorial02/
  house_rc.json                  # UA, C, tau, weather-file sizing temperature, heater size
  HouseData.mo                   # the same numbers as Modelica constants
  WeatherData.mo                 # hourly interval-mean outdoor temperature and window sun
  RoomCooling_res.csv
  RoomHeating_res.csv
  RoomWeather_res.csv
  comparison.csv
  temperature_comparison.png
  model_error.png
  energyplus/
    weather.csv
    house/
      freefloat.osm
      freefloat.osw
      run/
        eplusout.sql
        eplusout.err
~~~

OMC also generates C, headers, executables and initialization files alongside the source in this lesson. All of these outputs are gitignored, including HouseData.mo and WeatherData.mo, because they are regenerated from labs/house.json and the weather file on every run.

## 1. Set up the Windows engineering workstation

Install Git, Python 3.10 or newer, [OpenModelica](https://openmodelica.org/download/), [EnergyPlus](https://energyplus.net/) 26.1 and the [OpenStudio SDK](https://github.com/NatLabRockies/OpenStudio/releases) 3.11 (Lesson 01 explains the OpenStudio install). This lesson was run on Windows with OpenModelica 1.26.3, EnergyPlus 26.1.0, OpenStudio 3.11.0 and Python 3.14. VS Code is optional; no OMEdit GUI or Buildings Library is required.

In PowerShell:

~~~powershell
winget install --id OpenModelica.OpenModelica.Official --exact --source winget
~~~

If omc is not found after installation, adjust the following paths to your installed version:

~~~powershell
$env:OPENMODELICAHOME = "C:\Program Files\OpenModelica1.26.3-64bit"
$env:Path = "$env:OPENMODELICAHOME\bin;$env:Path"
$env:OPENSTUDIO_DIR = "C:\openstudio-3.11.0"
omc --version
python --version
git --version
~~~

These environment settings apply to the current PowerShell session. Open a new terminal or repeat them as needed.

From your chosen workspace (for example Desktop):

~~~powershell
cd $HOME\Desktop
git clone https://github.com/bbartling/demystifying-modelica-boptest-cdl.git
cd demystifying-modelica-boptest-cdl
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
cd labs\tutorial02
~~~

If already cloned, enter the repository root and use git pull instead of cloning. All remaining commands in this lesson run from labs/tutorial02. Using the explicit virtual environment interpreter avoids activation-policy problems.

To run the whole lesson in one command (about 37 seconds on the reference machine), use the runner from the repository root. It derives the house UA and C, simulates cooling and heating, runs the analytical check, runs the free-floating house in EnergyPlus and does the weather comparison. The step-by-step sections below explain each stage.

~~~powershell
cd ..\..
& $py labs\tutorial02\run_all.py
~~~

Expected final line begins with `PASS: Lesson 2 complete`. Run `git status --short` afterwards; it should print nothing.

Return to the lesson directory before following the manual commands below:

~~~powershell
cd labs\tutorial02
~~~

## 2. Engineering fundamentals: the house as a 1R1C model

~~~mermaid
flowchart LR
    O["Outdoor temperature"] --- R["Thermal resistance R = 1/UA"]
    R --- Z["Room temperature"]
    H["Heater input Q"] --> Z
    S["Sun through the window"] --> Z
    Z --- C["Effective thermal capacitance C"]
~~~

The room is represented by one thermal state. Its capacitance lumps together the room air and the concrete floor slab. Every heat path to outdoors (walls, window, door, ceiling through the attic, and infiltration) is lumped into one conductance UA.

### Derive UA and C from the house

[house_rc.py](house_rc.py) reads [labs/house.json](../house.json), the same file Lesson 01's model builder reads, and prints this arithmetic:

~~~powershell
& $py house_rc.py
~~~

Each opaque path is U = 1 / (R_inside film + R_layer + R_outside film), with ASHRAE design film resistances of 0.12 m²K/W inside a wall, 0.11 m²K/W inside a ceiling (heat flowing up) and 0.03 m²K/W outside. Infiltration uses the same Tutorial 00 winning ACH as Lesson 01 when `best_model.json` exists; otherwise both use `house.json`. The displayed 0.40 ACH value is the current winner and also the default.

| Heat path | Area | U, W/(m²K) | UA, W/K |
|---|---:|---:|---:|
| Walls, RSI 2.0, net of window and door: 2 × 10 × 3 + 2 × 8 × 3 − 4.5 − 2.1 | 101.40 m² | 1 / (0.12 + 2.0 + 0.03) = 0.465 | 47.16 |
| South window, 3.0 m × 1.5 m, U 2.8 | 4.50 m² | 2.800 | 12.60 |
| North door, 1.0 m × 2.1 m, RSI 0.4 | 2.10 m² | 1 / (0.12 + 0.4 + 0.03) = 1.818 | 3.82 |
| Ceiling to attic to outdoors (see below) | 80.00 m² | 0.254 | 20.29 |
| Infiltration, 0.40 ACH: 1.2 × 1005 × 240 m³ × 0.40 / 3600 | | | 32.16 |
| **Total UA** | | | **116.03** |

The ceiling path runs through the attic, so it is two conductances in series. The ceiling alone is 80 / (0.11 + 3.5 + 0.11) = 21.51 W/K. From the attic air to outdoors, the two roof slopes (2 × 10 m × 4.47 m = 89.44 m² at RSI 0.15) give 308.42 W/K, the gable ends (16 m² at RSI 0.5) 24.62 W/K and the attic venting (1.0 ACH of the 80 m³ attic) 26.80 W/K, for 359.84 W/K. In series: 1 / (1/21.51 + 1/359.84) = 20.29 W/K. The roof is so leaky compared with the insulated ceiling that the attic sits close to outdoor temperature, and the ceiling insulation does almost all the work.

| Capacitance | Arithmetic | C, J/K |
|---|---|---:|
| Room air | 1.2 kg/m³ × 1005 J/(kg K) × 240 m³ | 289,440 |
| Concrete floor slab | 80 m² × 0.1 m × 2240 kg/m³ × 837 J/(kg K) | 14,999,040 |
| **Total C** | | **15,288,480** |

| Symbol | Meaning | Value |
|---|---|---|
| C | Effective thermal capacitance | 15,288,480 J/K |
| UA | Envelope conductance | 116.03 W/K |
| R | Thermal resistance, 1/UA | 0.00862 K/W |
| TOut | Fixed outdoor temperature | 273.15 K (0°C, 32°F) |
| TRoom(0) | Initial room temperature, the house heating setpoint | 294.15 K (21°C, 69.8°F) |
| QHeater | Constant heat input | 0 or 5,000 W |

### Size the heater from the design load

The script also reads every hour of the Chicago weather file and sorts its hourly outdoor dry-bulb temperatures. It uses the cold 0.4th percentile of this typical year as the tutorial sizing condition. For this file it is −20.0°C. The design load is UA × (21 − (−20.0)) = 4,757 W, and the heater is rounded up to the next 500 W: **5,000 W**. Lesson 04 uses the same heater. For a building project, look up the published heating design dry-bulb for the project station and design frequency. Compare that value with the tutorial’s single-file estimate.

### The energy balance

First law: rate of energy storage equals heat entering minus heat leaving.

$$C\frac{dT}{dt}=Q_{heater}-UA(T-T_{out})$$

The left side has units J/K × K/s = W, matching both heat flow terms. Positive QLoss means heat leaves the room; negative QLoss means heat enters from outdoors.

At the start, heat loss is 116.03 × 21 = 2,437 W. Without heating, the initial cooling rate is −2,437 / 15,288,480 = −1.59 × 10⁻⁴ K/s, or −0.57 K/h. This is the initial slope, not a constant cooling rate: as the room approaches outdoor temperature, heat loss falls.

The thermal time constant is

$$\tau=\frac{C}{UA}=\frac{15{,}288{,}480}{116.03}=131{,}759\ \mathrm{s}=36.60\ \mathrm{h}.$$

After one time constant, 36.8% of the original difference from equilibrium remains. The slab makes the house slow: almost all of C is concrete.

## 3. Read your first Modelica model

Open [RoomCooling.mo](RoomCooling.mo):

~~~modelica
model RoomCooling
  parameter Real C = HouseData.C "Thermal capacitance J/K";
  parameter Real UA = HouseData.UA "Envelope conductance W/K";
  parameter Real TOut = 273.15 "Outdoor temperature K (0 C)";
  Real TRoom(start=HouseData.TSetC + 273.15, fixed=true);
  Real TRoomF;
  Real QLoss;
equation
  QLoss = UA * (TRoom - TOut);
  C * der(TRoom) = -QLoss;
  TRoomF = (TRoom - 273.15) * 1.8 + 32;
end RoomCooling;
~~~

HouseData is a small generated package of constants (UA, C, QHeater, TSetC, TDesignC) that house_rc.py writes, so the model always matches labs/house.json. Unlike an imperative Python assignment, a Modelica equation describes a mathematical relationship. The compiler determines how to solve the system. Parameters are fixed for a run. The start and fixed attributes establish the initial state. The der operator represents a time derivative.

| Unknown | Governing equation |
|---|---|
| QLoss | Envelope heat transfer |
| TRoom | Differential energy balance |
| TRoomF | Fahrenheit conversion |

There are three scalar equations and three scalar unknowns, with one dynamic state. Equal counts are necessary but not sufficient for solvability; the equations must also be structurally consistent.

## 4. Compile and simulate

~~~powershell
omc simulate.mos
Get-Item .\RoomCooling_res.csv
Import-Csv .\RoomCooling_res.csv | Select-Object -First 5
~~~

[simulate.mos](simulate.mos) loads HouseData.mo and the model, calls checkModel, and simulates from 0 to 259,200 seconds (72 hours, about two time constants) using DASSL, tolerance 1e-6, 432 output intervals and CSV output.

~~~mermaid
flowchart LR
    A["Modelica .mo"] --> B["OMC parsing and flattening"]
    B --> C["Symbolic equation processing"]
    C --> D["Generated C and native executable"]
    D --> E["DASSL numerical integration"]
    E --> F["CSV results"]
~~~

The requested output spacing is 600 seconds. DASSL uses adaptive internal integration steps; output spacing is not the integration step size. Event or initialization records may add rows.

Look for successful initialization and simulation, a resultFile path, and timing fields such as timeCompile and timeSimulation.

## 5. Solve the same problem by hand

For constant outdoor temperature and heater power, equilibrium occurs when the derivative is zero:

$$T_{eq}=T_{out}+\frac{Q_{heater}}{UA}$$

Separating the first-order differential equation gives

$$T(t)=T_{eq}+(T(0)-T_{eq})e^{-t/\tau}.$$

For cooling, equilibrium is 0°C. After 72 hours, e^(−259,200/131,759) = 0.140, so the room is at 21 × 0.140 = 2.94°C (37.29°F). This provides an independent analytical reference, rather than merely trusting the compiler.

## 6. Add the 5 kW house heater

[RoomHeating.mo](RoomHeating.mo) adds QHeater = HouseData.QHeater (5,000 W) and changes the balance:

~~~modelica
C * der(TRoom) = QHeater - QLoss;
~~~

Initial net heat input is 5,000 − 2,437 = 2,563 W, so the room initially warms at 1.68 × 10⁻⁴ K/s (0.60 K/h). Equilibrium is 0 + 5,000 / 116.03 = 43.09°C, and after 72 hours the room is at 43.09 + (21 − 43.09) × 0.140 = 40.00°C (104.00°F). This is constant open-loop heating, not thermostat control; Lesson 04 adds the thermostat.

~~~powershell
omc simulate_heating.mos
Get-Item .\RoomHeating_res.csv
& $py validate.py
~~~

[validate.py](validate.py) reads UA, C and the heater size from house_rc.json, evaluates the analytical solution at every recorded time, compares it to TRoomF, and checks that the last time is 259,200 s and the maximum absolute error is less than 0.01°F. Expect PASS for both models. The reference run reported 37.286°F after 72 hours for cooling and 104.003°F for heating, with maximum errors of 0.00037°F and 0.00038°F.

## 7. Run the house in EnergyPlus with Chicago weather

EnergyPlus resolves much more detailed building physics than our single-state model: the attic as its own zone, solar on every surface, long-wave radiation, and heat flow into and out of the slab. We use the same house from Lesson 01, free-floating (no heating, cooling, lights or plugs), so only weather and sun drive the room. It is a simulated reference, not measured building truth.

~~~powershell
& $py validate_energyplus.py
& $py generate_energyplus.py
~~~

The first script checks the EnergyPlus executable and Python API, including creation and deletion of a simulation state. The second calls [house_energyplus.py](house_energyplus.py), which runs Lesson 01's [build_model.py](../tutorial01/build_model.py) with the freefloat variant: the same geometry, constructions and inherited infiltration as the house, run from January 1 to 7 with hourly outdoor dry-bulb, room and attic air temperatures and solar radiation transmitted through the south window. The OpenStudio CLI runs the model, and the script reads hourly interval means from eplusout.sql.

Expected outputs:

- energyplus/house/run/eplusout.sql and eplusout.err: the EnergyPlus run
- energyplus/weather.csv: 168 cleaned hourly records (outdoor, room, attic, window sun)
- WeatherData.mo: generated Modelica package with hourly interval-mean outdoor temperature, window solar gain and the first room interval mean

The script requires exactly 168 hourly records. The reference run reported outdoor temperatures from −22.57 to 2.01°C, room interval means from −13.89 to 0.46°C, attic temperatures from −25.46 to 8.61°C, and window solar gain from 0 to 1,259.8 W (mean 152.5 W). EnergyPlus warmup establishes its initial thermal conditions. TMY weather represents a typical meteorological year, not necessarily actual weather from the year printed in the simulation log.

## 8. Drive Modelica with the same weather

~~~mermaid
flowchart TD
    A["Lesson 01 house (freefloat) + Chicago EPW"] --> B["generate_energyplus.py"]
    B --> C["EnergyPlus hourly reference CSV"]
    B --> D["WeatherData.mo"]
    D --> E["RoomWeather.mo + HouseData.mo + OMC"]
    E --> F["RoomWeather_res.csv"]
    C --> G["compare_models.py"]
    F --> G
    G --> H["Metrics and plots"]
~~~

[RoomWeather.mo](RoomWeather.mo) uses each EnergyPlus hourly interval mean as a constant forcing over its matching hour. Row i at time i·3600 s represents the interval [i·3600, (i+1)·3600] s. The model's initial state is chosen so the predicted mean over the first interval equals the first EnergyPlus room mean; that conditioning interval is excluded from the reported error.

~~~modelica
idx = min(N, max(1, integer(floor(time / dt)) + 1));
TOutC = WeatherData.TOutdoorC[idx];
QSolar = WeatherData.QSolarW[idx];
C * der(TRoom) = QSolar - QLoss;
~~~

Modelica arrays are one-based. The index is bounded to the available interval means, including at the final simulation time. The sun through the window is the only heat input: the free-floating house has no heater, lights or plugs.

~~~powershell
omc simulate_weather.mos
Get-Item .\RoomWeather_res.csv
& $py compare_models.py
~~~

The weather simulation spans 604,800 s (168 complete hourly intervals) with 10,080 requested one-minute output intervals. The first hourly room mean conditions the initial state; the next 167 intervals are scored.

## 9. Interpret the comparison

The Python script sorts timestamps, removes duplicate Modelica event records, and integrates the Modelica trajectory over each EnergyPlus interval using trapezoidal quadrature. It compares interval means, not point states, and excludes the conditioning interval. Error is defined as Modelica minus EnergyPlus.

$$MAE=\frac{1}{n}\sum|e_i|,\qquad RMSE=\sqrt{\frac{1}{n}\sum e_i^2}$$

Mean bias is the signed mean error; maximum error is the largest absolute error. Convert temperature differences from Celsius to Fahrenheit by multiplying by 1.8, without adding 32.

Results from the reference Windows run:

| Metric | Value |
|---|---:|
| EnergyPlus hourly samples | 168 |
| MAE | 1.205°C (2.169°F) |
| RMSE | 1.470°C (2.646°F) |
| Maximum absolute error | 3.427°C |
| Mean bias | −0.236°C |

![Free-floating house, Chicago January 1–7: outdoor air, EnergyPlus zone air, and the 1R1C interval mean](images/temperature_comparison.png)

*Chicago outdoor air (gray), EnergyPlus zone air for the free-floating Lesson 01 house (blue), and the 1R1C interval mean solved from the same hourly outdoor temperature and window sun (orange). Error is that 1R1C mean minus EnergyPlus. The reference run's RMSE is 1.470 °C (2.65 °F). The first hour sets the initial state and is not scored.*

![Signed temperature error, 1R1C minus EnergyPlus, over the same week](images/model_error.png)

*The same error in °F. Mean bias is −0.236 °C: the one-state model runs a little cool on average. The attic, long-wave radiation, and a layered slab are still missing, which is why the curves are not on top of each other.*

These are reference observations, not hard-coded pass criteria. With UA and C taken straight from the envelope, and no tuning at all, the one-state model tracks the detailed EnergyPlus house to about 1.5°C over a week in which the outdoor temperature swings by more than 24°C. What is left is missing physics: the attic is its own zone that the sun warms by day (up to 8.6°C in this week), surfaces exchange long-wave radiation with each other and with the sky, the slab stores heat in layers rather than as one lump. Both the inputs and the scored temperatures are hourly averages, represented here as constant interval forcing and predicted interval means. Lesson 03 asks how much a calibrated time constant can absorb.

The analytical validation tests the numerical implementation. The EnergyPlus comparison tests the adequacy of the physical approximation. These are two different questions.

Open the generated plots:

~~~powershell
Invoke-Item .\temperature_comparison.png
Invoke-Item .\model_error.png
~~~

The comparison script may open plot windows; close them to return to PowerShell. comparison.csv contains the aligned engineering data.

## 10. Source and output inventory

| File | Purpose |
|---|---|
| ../house.json | The one house used by every lesson |
| house_rc.py | UA, C, tau, weather-file sizing temperature and heater size; writes house_rc.json and HouseData.mo |
| RoomCooling.mo / RoomHeating.mo | Fixed-weather physics |
| RoomWeather.mo | Weather- and sun-driven physics |
| simulate.mos / simulate_heating.mos / simulate_weather.mos | OMC scripts |
| validate.py | Independent analytical check |
| energyplus_paths.py / validate_energyplus.py | Installation discovery and verification |
| house_energyplus.py | Builds and runs the free-floating house, reads hourly results from eplusout.sql |
| generate_energyplus.py | Runs the house for Jan 1–7, writes weather.csv and WeatherData.mo |
| compare_models.py | Alignment, metrics and plots |

Lesson 2 writes OMC artifacts alongside source; all generated files are gitignored. Windows LF output handling reduces spurious Git diffs. Lesson 3 introduces fully isolated generated directories.

~~~powershell
git status --short
~~~

Do not commit generated compiler artifacts.

## 11. Troubleshooting

| Symptom | Check |
|---|---|
| omc not recognized | Verify installation path and PATH in section 1 |
| Model file cannot load | Run from labs/tutorial02; run house_rc.py first so HouseData.mo exists |
| Missing numpy/pandas/matplotlib | Install requirements with the same interpreter used to run scripts |
| EnergyPlus executable or EPW missing | Check ENERGYPLUS_DIR and the installed weather files |
| OpenStudio CLI not found | Set OPENSTUDIO_DIR to the SDK folder (for example C:\openstudio-3.11.0) |
| EnergyPlus simulation fails | Read energyplus/house/run/eplusout.err |
| Missing comparison CSV | Run generate_energyplus.py and simulate_weather.mos first |
| Analytical check fails | Rerun house_rc.py and the corresponding simulation so both use the same house numbers |
| Plot window blocks terminal | Close it or set $env:MPLBACKEND = "Agg" before running compare_models.py |

## 12. Engineering exercises and completion checklist

- [ ] Predict the effect of doubling C before running the model.
- [ ] Predict the effect of doubling UA on time constant and heating equilibrium.
- [ ] Calculate the heater power required to hold 21°C at 0°C outdoors, and at the −20.0°C weather-file sizing temperature (the Chicago weather file's cold 0.4th percentile).
- [ ] Change the wall RSI in labs/house.json, rerun house_rc.py, and see which line of the UA table moves.
- [ ] Run cooling and heating and verify both analytical PASS messages.
- [ ] Run the weather comparison and explain the signed bias and RMSE.
- [ ] Set QSolar to zero in a scratch copy of RoomWeather.mo and see how much the sun matters.
- [ ] Restore original files after experiments.

## Engineering deep dive — think like a mechanical engineer

### What C, U, A and R physically represent

C is effective thermal capacitance, in J/K. For a uniform material, C = mass × specific heat. The house slab is 80 m² × 0.1 m × 2240 kg/m³ = 17,920 kg of concrete at 837 J/(kg K), so it stores 15.0 MJ per kelvin; the room air stores only 0.29 MJ/K. In reality only part of the slab responds quickly, which is one reason a lumped C is an approximation.

U is overall heat-transfer coefficient in W/(m² K), and A is surface area in m². For multiple parallel envelope paths, sum the individual U_i A_i values, as the table in section 2 does. Paths in series, like the ceiling and the attic, combine like resistors in series. Infiltration is approximated by an additional conductance because its airflow is fixed.

R = 1/UA = 0.00862 K/W is the thermal resistance. Think of electrical voltage as temperature difference, current as heat flow, resistance as thermal resistance, and capacitance as heat storage. The analogy is why this is called a 1R1C model.

### Derive the temperature response

With constant heating and outdoor temperature, define equilibrium T_eq = T_out + Q_heater/UA and x = T - T_eq. Substitution gives

$\frac{dx}{dt}=-\frac{x}{\tau},\qquad \tau=C/UA.$

Separate variables, integrate from initial state to time t, and exponentiate:

$\ln|x(t)/x(0)|=-t/\tau,\qquad x(t)=x(0)e^{-t/\tau}.$

The equilibrium case x(0)=0 is the constant solution. Units of tau are (J/K)/(W/K) = J/W = seconds. For the house at 21°C with 0°C outdoors and the heat off, the model predicts:

| Elapsed time | Room °C | Fraction of initial temperature difference |
|---|---:|---:|
| 0 | 21.00 | 100% |
| 1 tau (36.6 h) | 7.73 | 36.8% |
| 2 tau (73.2 h) | 2.84 | 13.5% |
| 3 tau (109.8 h) | 1.05 | 5.0% |

These are analytical examples, not EnergyPlus results. Doubling C doubles tau without changing equilibrium; doubling UA halves tau and halves the heater-induced equilibrium temperature rise. To hold 21°C at 0°C outdoors requires 116.03 × 21 = 2.44 kW in this model, about half of the 5 kW heater.

### How Modelica and Python differ

Modelica declares equations and lets the compiler arrange the unknowns and integrate the state. Python validation evaluates the closed-form expression at each CSV timestamp. The two independent approaches should agree within the numerical tolerance. EnergyPlus is a third, more detailed physical model of the same house, not another implementation of the same three equations.

### Worked weather interpolation

If the hourly outdoor mean is −10°C for [0, 1 h] and −6°C for [1, 2 h], this lesson holds −10°C over the first interval and −6°C over the second. The hourly averages do not reconstruct actual subhourly weather.

## Next lesson

[Lesson 03 — EnergyPlus, Modelica and SciPy calibration](../tutorial03/README.md) runs the same free-floating house for two weeks, starts from this lesson's physics time constant, calibrates it against EnergyPlus on week 1, scores it on a held-out week 2, and isolates all compiler outputs. Neither lesson is a CDL controller yet.

References: [Modelica language](https://modelica.org/), [OpenModelica documentation](https://openmodelica.org/doc/OpenModelicaUsersGuide/latest/), [EnergyPlus documentation](https://bigladdersoftware.com/epx/docs/), [ASHRAE Handbook—Fundamentals](https://www.ashrae.org/technical-resources/ashrae-handbook) (film resistances and design temperatures).
