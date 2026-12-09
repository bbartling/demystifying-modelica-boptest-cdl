# Lesson 02 — Modelica and building physics

[Course home](../../README.md) | [Previous: Lesson 01](../tutorial01/README.md) | [Next: Lesson 03](../tutorial03/README.md)

## Learning objectives

Build a single-zone thermal model from the first law of thermodynamics, compile it with OpenModelica, independently validate its numerical solution, and compare it against a detailed EnergyPlus building simulation. This lesson is native Modelica, not ASHRAE CDL. We will introduce standardized control blocks later.

## Directory checklist — before and after running

~~~text
tutorial02/
  README.md
  RoomCooling.mo
  RoomHeating.mo
  RoomWeather.mo
  WeatherData.mo                 # tracked generated snapshot
  simulate.mos
  simulate_heating.mos
  simulate_weather.mos
  run_all.py
  validate.py
  validate_energyplus.py
  energyplus_paths.py
  generate_energyplus.py
  compare_models.py
  energyplus/
    RoomCooling.idf              # tracked generated snapshot
~~~

After the full run, expect the following additional key outputs (not an exhaustive compiler inventory):

~~~text
tutorial02/
  RoomCooling_res.csv
  RoomHeating_res.csv
  RoomWeather_res.csv
  comparison.csv
  temperature_comparison.png
  model_error.png
  energyplus/
    weather.csv
    output/
      eplusout.csv
      eplusout.err
~~~

OMC also generates C, headers, executables and initialization files alongside the source in this lesson. Weather-related outputs are only expected if the EnergyPlus stage runs. The two tracked snapshots may be regenerated; do not confuse them with ignored outputs.

## 1. Set up the Windows engineering workstation

Install Git, Python 3.10 or newer, [OpenModelica](https://openmodelica.org/download/), and optionally [EnergyPlus](https://energyplus.net/) 26.1 for the weather comparison. The original Windows experiments used OpenModelica 1.26.3, EnergyPlus 26.1.0 and Python 3.14. VS Code is optional; no OMEdit GUI or Buildings Library is required.

In PowerShell:

~~~powershell
winget install --id OpenModelica.OpenModelica.Official --exact --source winget
~~~

If omc is not found after installation, adjust the following paths to your installed version:

~~~powershell
$env:OPENMODELICAHOME = "C:\Program Files\OpenModelica1.26.3-64bit"
$env:Path = "$env:OPENMODELICAHOME\bin;$env:Path"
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

To run the whole lesson in one command (about 17 seconds on the reference machine), use the runner from the repository root. It simulates cooling and heating, runs the analytical check and, if EnergyPlus is installed, does the weather comparison. The step-by-step sections below explain each stage.

~~~powershell
cd ..\..
& $py labs\tutorial02\run_all.py
~~~

Expected final line begins with `PASS: Lesson 2 complete`. Run `git status --short` afterwards; it should print nothing.

Return to the lesson directory before following the manual commands below:

~~~powershell
cd labs\tutorial02
~~~

## 2. Engineering fundamentals: the 1R1C model

~~~mermaid
flowchart LR
    O["Outdoor temperature"] --- R["Thermal resistance R = 1/UA"]
    R --- Z["Room temperature"]
    H["Heater input Q"] --> Z
    Z --- C["Effective thermal capacitance C"]
~~~

The room is represented by one thermal state. Its effective capacitance lumps together heat storage; it is not necessarily the capacitance of the air alone. Heat transfer through the envelope is represented by a single conductance.

| Symbol | Meaning | Value |
|---|---|---|
| C | Effective thermal capacitance | 1,000,000 J/K |
| UA | Envelope conductance | 200 W/K |
| R | Thermal resistance, 1/UA | 0.005 K/W |
| TOut | Fixed outdoor temperature | 273.15 K (32°F) |
| TRoom(0) | Initial room temperature | 294.15 K (69.8°F) |
| QHeater | Constant heat input | 0 or 6,000 W |

First law: rate of energy storage equals heat entering minus heat leaving.

$$C\frac{dT}{dt}=Q_{heater}-UA(T-T_{out})$$

The left side has units J/K × K/s = W, matching both heat flow terms. Positive QLoss means heat leaves the room; negative QLoss means heat enters from outdoors.

At the start, heat loss is 200 × 21 = 4,200 W. Without heating, the initial cooling rate is -0.0042 K/s, or -15.12 K/h. This is the initial slope, not a constant cooling rate: as the room approaches outdoor temperature, heat loss falls.

The thermal time constant is

$$\tau=\frac{C}{UA}=5000\ \mathrm{s}=83.33\ \mathrm{min}.$$

After one time constant, 36.8% of the original difference from equilibrium remains. A larger capacitance slows the response; larger conductance speeds it up.

## 3. Read your first Modelica model

Open [RoomCooling.mo](RoomCooling.mo):

~~~modelica
model RoomCooling
  parameter Real C = 1000000 "Thermal capacitance J/K";
  parameter Real UA = 200 "Envelope conductance W/K";
  parameter Real TOut = 273.15 "Outdoor temperature K";
  Real TRoom(start=294.15, fixed=true);
  Real TRoomF;
  Real QLoss;
equation
  QLoss = UA * (TRoom - TOut);
  C * der(TRoom) = -QLoss;
  TRoomF = (TRoom - 273.15) * 1.8 + 32;
end RoomCooling;
~~~

Unlike an imperative Python assignment, a Modelica equation describes a mathematical relationship. The compiler determines how to solve the system. Parameters are fixed for a run. The start and fixed attributes establish the initial state. The der operator represents a time derivative.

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

[simulate.mos](simulate.mos) loads the model, calls checkModel, and simulates from 0 to 14,400 seconds using DASSL, tolerance 1e-6, 240 output intervals and CSV output.

~~~mermaid
flowchart LR
    A["Modelica .mo"] --> B["OMC parsing and flattening"]
    B --> C["Symbolic equation processing"]
    C --> D["Generated C and native executable"]
    D --> E["DASSL numerical integration"]
    E --> F["CSV results"]
~~~

The requested output spacing is 60 seconds. DASSL uses adaptive internal integration steps; output spacing is not the integration step size. Event or initialization records may add rows.

Look for successful initialization and simulation, a resultFile path, and timing fields such as timeCompile and timeSimulation. On the original run, compilation took roughly 9.3 seconds and simulation 0.6 seconds; timings vary.

## 5. Solve the same problem by hand

For constant outdoor temperature and heater power, equilibrium occurs when the derivative is zero:

$$T_{eq}=T_{out}+\frac{Q_{heater}}{UA}$$

Separating the first-order differential equation gives

$$T(t)=T_{eq}+(T(0)-T_{eq})e^{-t/\tau}.$$

For cooling, equilibrium is 32°F. The expected room temperature after four hours is approximately 34.12°F. This provides an independent analytical reference, rather than merely trusting the compiler.

## 6. Add a 6 kW heater

[RoomHeating.mo](RoomHeating.mo) adds QHeater = 6000 and changes the balance:

~~~modelica
C * der(TRoom) = QHeater - QLoss;
~~~

Initial net heat input is 6,000 - 4,200 = 1,800 W. The room initially warms at 0.0018 K/s. Equilibrium is 30°C (86°F), and the four-hour temperature is about 85.09°F. This is constant open-loop heating, not thermostat control.

~~~powershell
omc simulate_heating.mos
Get-Item .\RoomHeating_res.csv
& $py validate.py
~~~

[validate.py](validate.py) evaluates the analytical solution at every recorded time, compares it to TRoomF, and checks that the last time is 14,400 s and the maximum absolute error is less than 0.01°F. Expect PASS for both models. The original cooling run reported maximum error approximately 0.00123°F.

The heating check is conditional on its CSV existing, so verify both PASS messages rather than assuming a single PASS covers both. The script assumes the original parameters; if you change them for an exercise, update its analytical reference as well.

## 7. Introduce EnergyPlus and Chicago weather

EnergyPlus resolves much more detailed building physics than our single-state model. We will use its shipped example as a simulated reference, not as measured building truth.

~~~powershell
$env:ENERGYPLUS_DIR = "C:\EnergyPlusV26-1-0"
& $py validate_energyplus.py
& $py generate_energyplus.py
~~~

The first script checks the executable and Python API, including creation and deletion of a simulation state. The second locates the installation, reads ExampleFiles/1ZoneUncontrolled.idf and WeatherData/USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw, and creates a modified copy at energyplus/RoomCooling.idf. The original installed IDF is not modified.

The generated IDF runs January 1–7, six zone timesteps per hour, and requests hourly outdoor dry-bulb and zone mean air temperatures. EnergyPlus warmup establishes its initial thermal conditions. TMY weather represents a typical meteorological year, not necessarily actual weather from the year printed in the simulation log.

Expected outputs:

- energyplus/output/eplusout.csv: raw EnergyPlus output
- energyplus/output/eplusout.err: diagnostic log
- energyplus/weather.csv: cleaned 168 hourly records
- WeatherData.mo: generated Modelica package with outdoor values and initial room temperature

The script requires exactly 168 hourly records. The original run reported outdoor temperatures from -22.55 to 1.99°C and zone temperatures from -10.90 to -0.96°C.

## 8. Drive Modelica with the same weather

~~~mermaid
flowchart TD
    A["EnergyPlus example IDF + Chicago EPW"] --> B["generate_energyplus.py"]
    B --> C["EnergyPlus hourly reference CSV"]
    B --> D["WeatherData.mo"]
    D --> E["RoomWeather.mo + OMC"]
    E --> F["RoomWeather_res.csv"]
    C --> G["compare_models.py"]
    F --> G
    G --> H["Metrics and plots"]
~~~

[RoomWeather.mo](RoomWeather.mo) uses the generated package and interpolates the outdoor temperature between consecutive hourly values:

~~~modelica
idx = min(N - 1, max(1, integer(floor(time / dt)) + 1));
fraction = time / dt - (idx - 1);
TOutC = WeatherData.TOutdoorC[idx]
  + fraction * (WeatherData.TOutdoorC[idx + 1] - WeatherData.TOutdoorC[idx]);
~~~

Modelica arrays are one-based. The index is bounded so the final sample can be interpolated without accessing an element outside the array. The remaining equations implement the same heat balance as the cooling model.

~~~powershell
omc simulate_weather.mos
Get-Item .\RoomWeather_res.csv
& $py compare_models.py
~~~

The weather simulation spans 601,200 s (167 hours between 168 hourly records) with 10,020 requested one-minute output intervals. The first hourly zone value initializes the Modelica state.

You can run the weather Modelica simulation without EnergyPlus using the committed WeatherData.mo, but the comparison script also needs energyplus/weather.csv, which must be generated locally.

## 9. Interpret the comparison

The Python script sorts timestamps, removes duplicate Modelica event records, and interpolates the Modelica temperature to the EnergyPlus hourly times. Error is defined as Modelica minus EnergyPlus.

$$MAE=\frac{1}{n}\sum|e_i|,\qquad RMSE=\sqrt{\frac{1}{n}\sum e_i^2}$$

Mean bias is the signed mean error; maximum error is the largest absolute error. Convert temperature differences from Celsius to Fahrenheit by multiplying by 1.8, without adding 32.

Historical results from the original Windows experiment:

| Metric | Value |
|---|---:|
| EnergyPlus hourly samples | 168 |
| MAE | 4.242°C (7.635°F) |
| RMSE | 5.369°C (9.663°F) |
| Maximum absolute error | 11.728°C |
| Mean bias | -3.140°C |

These are reference observations, not hard-coded pass criteria. The negative bias means the simplified model was colder on average. EnergyPlus includes surface heat storage, radiation, solar effects and other physics missing from our model. Hourly averages are also treated as instantaneous boundary values in this introductory comparison, which is an approximation.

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
| RoomCooling.mo / RoomHeating.mo | Fixed-weather physics |
| RoomWeather.mo / WeatherData.mo | Weather-driven physics and input package |
| simulate.mos / simulate_heating.mos / simulate_weather.mos | OMC scripts |
| validate.py | Independent analytical check |
| energyplus_paths.py / validate_energyplus.py | Installation discovery and verification |
| generate_energyplus.py | IDF generation, EnergyPlus execution and data export |
| compare_models.py | Alignment, metrics and plots |

Lesson 2 writes OMC artifacts alongside source; most generated files are gitignored. WeatherData.mo and energyplus/RoomCooling.idf are intentionally tracked example snapshots and may change if regenerated using different inputs. Windows LF output handling reduces spurious Git diffs. Lesson 3 introduces fully isolated generated directories.

~~~powershell
git status --short
~~~

Do not commit generated compiler artifacts.

## 11. Troubleshooting

| Symptom | Check |
|---|---|
| omc not recognized | Verify installation path and PATH in section 1 |
| Model file cannot load | Run from labs/tutorial02 |
| Missing numpy/pandas/matplotlib | Install requirements with the same interpreter used to run scripts |
| EnergyPlus executable or EPW missing | Check ENERGYPLUS_DIR and installed example/weather files |
| EnergyPlus simulation fails | Read energyplus/output/eplusout.err |
| Missing comparison CSV | Run generate_energyplus.py and simulate_weather.mos first |
| Analytical check fails | Confirm original parameters and rerun the corresponding simulation |
| Plot window blocks terminal | Close it or set $env:MPLBACKEND = "Agg" before running compare_models.py |

## 12. Engineering exercises and completion checklist

- [ ] Predict the effect of doubling C before running the model.
- [ ] Predict the effect of doubling UA on time constant and heating equilibrium.
- [ ] Calculate heater power required to maintain 70°F at 0°C outdoors.
- [ ] Run cooling and heating and verify both analytical PASS messages.
- [ ] Run the weather comparison and explain the signed bias and RMSE.
- [ ] Restore original parameters after experiments.

## Engineering deep dive — think like a mechanical engineer

### What C, U, A and R physically represent

C is effective thermal capacitance, in J/K. For a uniform material, C = mass × specific heat. For example, 1000 kg of material with specific heat 1000 J/(kg K) stores 1 MJ per kelvin. Our lumped C is an approximation of participating air, walls, furniture and other mass, not a literal inventory of all materials.

U is overall heat-transfer coefficient in W/(m² K), and A is surface area in m². For example, a 100 m² envelope with U = 2 W/(m² K) has UA = 200 W/K. For multiple parallel envelope paths, sum the individual U_i A_i values. Infiltration may be approximated by an additional conductance if airflow is fixed. Our single UA is a simplified effective coefficient, not a detailed envelope calculation.

R = 1/UA = 0.005 K/W is the thermal resistance. Think of electrical voltage as temperature difference, current as heat flow, resistance as thermal resistance, and capacitance as heat storage. The analogy is why this is called a 1R1C model.

### Derive the temperature response

With constant heating and outdoor temperature, define equilibrium T_eq = T_out + Q_heater/UA and x = T - T_eq. Substitution gives

$\frac{dx}{dt}=-\frac{x}{\tau},\qquad \tau=C/UA.$

Separate variables, integrate from initial state to time t, and exponentiate:

$\ln|x(t)/x(0)|=-t/\tau,\qquad x(t)=x(0)e^{-t/\tau}.$

The equilibrium case x(0)=0 is the constant solution. Units of tau are (J/K)/(W/K) = J/W = seconds. For a 21°C room with 0°C outdoors and no heater, the original model predicts:

| Elapsed time | Room °C | Fraction of initial temperature difference |
|---|---:|---:|
| 0 | 21.00 | 100% |
| 1 tau (83.3 min) | 7.73 | 36.8% |
| 2 tau | 2.84 | 13.5% |
| 3 tau | 1.05 | 5.0% |

These are analytical examples, not EnergyPlus results. Doubling C doubles tau without changing equilibrium; doubling UA halves tau and halves the heater-induced equilibrium temperature rise. To hold 70°F (21.11°C) at 0°C outdoors requires approximately 4.22 kW in this model.

### How Modelica and Python differ

Modelica declares equations and lets the compiler arrange the unknowns and integrate the state. Python validation evaluates the closed-form expression at each CSV timestamp. The two independent approaches should agree within the numerical tolerance. EnergyPlus is a third, more detailed physical model, not another implementation of the same three equations.

### Worked weather interpolation

If outdoor temperature is -10°C at hour zero and -6°C at hour one, the model uses -8°C at 30 minutes. The interpolation fraction is 0.5. This makes the forcing continuous between hourly values. It does not reconstruct actual subhourly weather from hourly averages.

## Next lesson

[Lesson 03 — EnergyPlus, Modelica and SciPy calibration](../tutorial03/README.md) estimates the effective time constant instead of guessing it, introduces a held-out validation week, and isolates all compiler outputs. Neither lesson is a CDL controller yet.

References: [Modelica language](https://modelica.org/), [OpenModelica documentation](https://openmodelica.org/doc/OpenModelicaUsersGuide/latest/), [EnergyPlus documentation](https://bigladdersoftware.com/epx/docs/).
