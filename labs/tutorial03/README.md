# Lesson 03 — EnergyPlus, Modelica and SciPy thermal calibration

[Course home](../../README.md) | [Previous: Lesson 02](../tutorial02/README.md) | [Next: Lesson 04](../tutorial04/README.md)

![The little house: a 10 m x 8 m x 3 m box with a gable roof over an attic, a south window and a north door, shown in the OpenStudio Application](../tutorial01/images/openstudio_app_house.png)

*This lesson's building: the Lesson 01 house (Chicago O'Hare TMY3 weather). Every lesson uses the same house, defined once in [labs/house.json](../house.json).*

## Learning objectives

In Lesson 2 we derived the house's UA and C from its envelope and compared the one-state model against the same house in EnergyPlus. Now we start from that physics time constant, calibrate it against two weeks of the free-floating house in EnergyPlus, evaluate performance on a held-out second week, and independently verify the calibrated model in OpenModelica.

This is a self-contained native Modelica physics lab, not ASHRAE CDL. The Buildings Library is not required.

**What tau is.** tau = C / UA, in seconds (the plots use hours). It is the time scale of the one-state house. After you turn the heat off, the gap between the room and the outdoors shrinks by about a factor of e (about 2.7) every tau. A large tau is a heavy or well-insulated house: it coasts. A small tau is a light or drafty house: it follows the weather. The envelope arithmetic in Lesson 02 gives tau = 36.60 h. This lesson asks whether a slightly different tau tracks the EnergyPlus room better.

**What SciPy does, and what it does not do.** `scipy.optimize.minimize_scalar` runs offline, once, on week 1. It only turns the tau knob. It does not integrate the house during the OpenModelica run. When the fit finishes, SciPy is done. OpenModelica's solver then integrates `der(T) = (T_out - T) / tau + Q_sun / C` with that fixed tau. C stays at the Lesson 02 envelope value. Lesson 04 does not use this fitted tau: it puts the CDL thermostat on the EnergyPlus house and leaves the 1R1C plant here.

## Directory checklist — before and after running

Immediately after cloning:

~~~text
tutorial03/
  README.md
  run_all.py
  models/
    RoomWeather.mo
  scripts/
    generate_energyplus.py
    calibrate.py
    run_modelica.py
    compare_models.py
    free_fit.py                  # optional exercise: fit tau and C together
~~~

After a successful full run, the following key generated files should also exist:

~~~text
tutorial03/
  energyplus/
    house/
      freefloat.osm
      run/
        eplusout.sql
        eplusout.err
  data/
    weather.csv
    WeatherData.mo
    house_rc.json
    HouseData.mo
    calibration.json
    python_predictions.csv
  build/
    baseline/
      simulate.mos
      compiler.log
      RoomWeather_res.csv
    calibrated/
      simulate.mos
      compiler.log
      RoomWeather_res.csv
  results/
    metrics.csv
    comparison.csv
    optimization_history.csv
    calibration_objective.png
    temperature_comparison.png
    model_error.png
    free_fit.csv                 # only if you run the optional free_fit.py
    capacity_profile.png         # only if you run the optional free_fit.py
~~~

Additional compiler artifacts are normal inside build/. All four generated directories are ignored. The source model and scripts remain tracked.

## 1. Architecture

~~~mermaid
flowchart TD
    A["Lesson 01 house (freefloat) + Chicago EPW"] --> B["generate_energyplus.py"]
    P["Lesson 02 house_rc.py: UA, C, tau"] --> B
    B --> C["336 hourly samples"]
    B --> D["WeatherData.mo + HouseData.mo"]
    C --> E["calibrate.py: exact RC solver + SciPy"]
    E --> F["calibration.json + Python predictions"]
    F --> G["run_modelica.py"]
    D --> G
    G --> H["build/baseline"]
    G --> I["build/calibrated"]
    H --> J["compare_models.py"]
    I --> J
    F --> J
    J --> K["Parity checks, metrics and plots"]
~~~

EnergyPlus supplies the reference. Python fits a reduced-order model. OpenModelica independently integrates that same reduced-order model. Do not confuse agreement between Python and Modelica with agreement against EnergyPlus.

## 2. Windows setup and quick start

The repository documents successful end-to-end Windows testing using OpenModelica 1.26.3, EnergyPlus 26.1.0, OpenStudio 3.11.0, Python 3.14 and pandas 3.1.2. Python 3.10+ is the intended minimum. Install the tools as described in Lessons 01 and 02. This lesson reuses Lesson 02's house_rc.py and house_energyplus.py, so keep the whole repository together.

From your chosen workspace:

~~~powershell
git clone https://github.com/bbartling/demystifying-modelica-boptest-cdl.git
cd demystifying-modelica-boptest-cdl
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
~~~

Already cloned? Run git pull from the repository root and install requirements into your existing environment. All commands below run from the repository root.

~~~powershell
$env:ENERGYPLUS_DIR = "C:\EnergyPlusV26-1-0"
$env:OPENMODELICAHOME = "C:\Program Files\OpenModelica1.26.3-64bit"
$env:Path = "$env:OPENMODELICAHOME\bin;$env:Path"
$env:OMC_EXE = "$env:OPENMODELICAHOME\bin\omc.exe"
$env:OPENSTUDIO_DIR = "C:\openstudio-3.11.0"
omc --version
& "$env:ENERGYPLUS_DIR\energyplus.exe" --version
.\.venv\Scripts\python.exe -m pip show scipy pandas
~~~

Adjust paths for your installation. The runner searches PATH for omc before using OMC_EXE. Environment variables apply to the current shell.

Run the whole lab:

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial03\run_all.py
~~~

Expected final line: `PASS: Lesson 3 complete. Review labs/tutorial03/results/.` The run takes about 27 seconds on the reference machine. Or work through each step below. The one-command runner executes those same four scripts sequentially and stops on failure.

## 3. Generate a 14-day reference dataset

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial03\scripts\generate_energyplus.py
Import-Csv .\labs\tutorial03\data\weather.csv | Select-Object -First 5
~~~

The script first saves the Lesson 02 house physics (data/house_rc.json and data/HouseData.mo: UA = 116.03 W/K, C = 15,288,480 J/K, tau = 131,759 s or 36.60 h). It then builds the free-floating Lesson 01 house (no heating, cooling, lights or plugs) for January 1–14 with Chicago O'Hare TMY3 weather, runs it with the OpenStudio CLI, and reads the hourly outdoor, room and attic temperatures and the window solar gain from eplusout.sql.

Expect PASS: Generated 336 hourly records. The reference run reported outdoor temperatures from −22.57 to 4.21°C and room temperatures from −15.43 to 4.06°C.

| CSV field | Meaning |
|---|---|
| time | Seconds from first hourly record |
| datetime | Original EnergyPlus report label |
| outdoor_C | Hourly outdoor dry-bulb average |
| zone_C | Hourly room (zone) mean air temperature average |
| solar_W | Hourly solar radiation transmitted through the south window |
| dataset | calibration or validation |

| Period | Record indices (zero-based) | Samples used for scoring |
|---|---|---:|
| Calibration | 0–167 | 167 |
| Validation | 168–335 | 168 |

Record zero is excluded from calibration error: its interval mean conditions the unknown starting state of the model (see section 5). Validation begins at hour 168. The model propagates continuously across the split without resetting to the observed validation temperature.

## 4. Why fit a time constant rather than C and UA?

Recall the energy balance of the free-floating house, where the only heat input is the sun through the window:

$$C\frac{dT}{dt}=Q_{sun}-UA(T-T_{out}).$$

Dividing by C gives

$$\frac{dT}{dt}=\frac{T_{out}-T}{\tau}+\frac{Q_{sun}}{C},\qquad \tau=\frac{C}{UA}.$$

The baseline is the physics value from Lesson 02: tau = 15,288,480 / 116.03 = 131,759 seconds (36.60 hours). We hold C at its physics value, so the sun term keeps its size, and fit only tau. Changing tau is then the same as changing UA: the implied conductance is C / tau.

Why not fit C and UA freely? With no heat input at all, C and UA could not be separately identified: C = 15.3 MJ/K with UA = 116 W/K gives the same response as C = 30.6 MJ/K with UA = 232 W/K, because both have tau = 36.6 h. This lesson is not quite that case. The window solar gain Qsun is a known input, and it enters as Qsun/C, so doubling both C and UA would halve the sun's effect and change the trajectory. In principle that makes C and UA separately identifiable, provided Qsun is known accurately and varies enough.

In practice we still fix C and fit only tau, for two reasons. The EnergyPlus window transmission is not the same as the heat the room air actually receives (the slab and surfaces absorb it first, and this one-state model does not resolve that), and the whole fit then rests on how well that single term is known. The optional script [free_fit.py](scripts/free_fit.py) reproduces this check. Fitting C and tau together on the calibration week converged to the same answer from three different starting points (a check on optimizer repeatability), but the answer was tau = 16.67 h, C = 3.51 MJ/K and UA = 58.5 W/K with a calibration RMSE of 0.897°C and a held-out week 2 RMSE of 1.378°C, against the envelope values of 15.29 MJ/K and 116.03 W/K. The fit is better, yet the parameters are far from the physical envelope, because they are absorbing the physics the model leaves out. Holding C at its envelope-derived value keeps the fitted tau interpretable. Open `results/capacity_profile.png` to see how quickly the week 1 error rises away from the minimum. For each heat capacity on the horizontal axis, the script refits tau using only the calibration week. A broad, shallow minimum means a range of parameter pairs predicts nearly the same temperatures.

Where there is no known heat input, non-identifiability is structural: more samples alone cannot fix it. A known, sufficiently informative heat input, such as Lesson 04's heater, and an adequate physical model can help identify the separate coefficients. This motivates future simulated functional testing.

A fitted tau is an effective parameter for this model and dataset, not a direct measurement of envelope conductance or building thermal mass.

## 5. Derive the Python solver

EnergyPlus reports hourly means: each outdoor temperature and solar value is treated as the mean over the one-hour interval that starts at its row's time. The solver therefore holds each forcing value constant over its own hour instead of interpolating between samples. For one hour of length h with constant outdoor temperature u, the energy balance dT/dt = (u - T)/tau has an exact solution:

$$T(s)=u+(T_k-u)e^{-s/\tau},\qquad 0\le s\le h.$$

At the end of the hour the state is

$$T_{k+1}=u+(T_k-u)e^{-h/\tau}.$$

The value to compare with EnergyPlus is the mean over the hour, not the end-of-hour state. Averaging T(s) over the hour gives

$$\bar T_k=u+(T_k-u)\,\frac{\tau}{h}\left(1-e^{-h/\tau}\right).$$

The sun term does not change this. Writing the equation as dT/dt = (T_eff − T)/tau with an effective outdoor temperature T_eff = T_out + Q_sun × tau / C, the forcing is still constant within each hour, so the same recurrence applies with T_eff in place of the outdoor temperature. The starting state is not known either, because EnergyPlus reports only a mean for the first hour. The solver picks the starting state whose first-hour mean equals the observed first value, which is why record zero is not scored. The helper interval_rc in [house_rc.py](../tutorial02/house_rc.py) (Lesson 02) implements this, and [calibrate.py](scripts/calibrate.py) calls it with the solar term folded into the forcing. The core of the loop is:

~~~python
effective = outdoor + solar*tau/capacitance
decay = np.exp(-dt/tau)
mean_factor = tau/dt*(1-decay)
for i, forcing in enumerate(effective):
    means[i] = forcing + (state-forcing)*mean_factor
    state = forcing + (state-forcing)*decay
~~~

This is exact for forcing that is constant over each hour, not for arbitrary real weather or for the EnergyPlus building itself. It avoids recompiling Modelica for every candidate parameter.

## 6. SciPy optimization

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial03\scripts\calibrate.py
Get-Content .\labs\tutorial03\data\calibration.json
~~~

For each candidate tau, Python predicts the full temperature trajectory and calculates calibration RMSE:

$$J(\tau)=\sqrt{\frac{1}{167}\sum_{i=1}^{167}(T_{model,i}-T_{reference,i})^2}.$$

SciPy minimizes this objective using bounded scalar minimization in log space:

~~~python
optimum = minimize_scalar(
    objective, method="bounded",
    bounds=(np.log(600), np.log(30*86400)),
    options={"xatol": 1e-8, "maxiter": 500},
)
~~~

The objective converts log_tau back using exp(log_tau). This keeps tau positive and allows exploration across orders of magnitude. Bounds are 600 seconds (10 minutes) to 30 days. The xatol setting is in log-parameter space, not degrees Celsius. Optimizer success means numerical convergence, not proof of a globally optimal or physically correct model.

The pandas compatibility fix uses to_numpy(copy=True) for the mutable calibration mask before setting cal[0] = False. This preserves the tested pandas 3 behavior.

Read calibration.json for baseline (physics) and optimal tau, the capacitance used, the physics UA and the UA implied by the fitted tau, calibration/validation RMSE in Celsius, and optimizer evaluation count. The fitted value is computed from your run, not hard-coded in the scripts.

Open the objective plot:

~~~powershell
Invoke-Item .\labs\tutorial03\results\calibration_objective.png
~~~

The plot sweeps 100 logarithmically spaced candidate values. Look for the minimum and compare the baseline and fitted markers. A broad minimum indicates weak practical identification; a solution near a bound warrants investigation. Compare the training objective against the baseline before drawing conclusions.

![Calibration RMSE against the thermal time constant](images/calibration_objective.png)

*Week-1 RMSE of the 1R1C interval mean against EnergyPlus, over 100 candidate values of tau. The physics tau from the envelope is 36.60 h. The offline fit lands at 32.91 h. SciPy only searches this curve; it does not replace the EnergyPlus plant or the OpenModelica integrator.*

### 6.1 What SciPy is doing (and what Modelica is doing)

Recall Lesson 00: the optimizer chooses infiltration and lighting, calls a simulator, and receives one error score. Here the pattern is identical. Only the simulator, adjustable parameters and score change.

| Job | Lesson 00 | Lesson 03 |
| --- | --- | --- |
| Adjustable parameters | ACH and lighting density | tau (C fixed), or tau and C in the optional exercise |
| Forward simulator inside objective | EnergyPlus | Python exact RC recurrence |
| Reference | Monthly synthetic bills | Hourly EnergyPlus room temperatures |
| Score | Sum of fuel CV(RMSE) | Week 1 temperature RMSE |
| Search | Grid or Nelder-Mead | Bounded scalar search or optional Nelder-Mead |

A forward problem asks: given C, UA, weather, solar gain and an initial room temperature, what will the room temperature be? An inverse problem asks: which parameters make the predicted temperature match the reference? OpenModelica solves the forward differential equation; SciPy searches the inverse problem by repeatedly calling a forward solver. SciPy is not required to compile or integrate Modelica.

Here is the actual callback, with history logging omitted for clarity:

~~~python
def objective(log_tau):
    tau = float(np.exp(log_tau))
    estimate = rc_solution(tau, times, outdoor, reference[0], solar)
    return rmse(reference[cal], estimate[cal])
~~~

Passing `objective` rather than `objective()` gives SciPy the function to call. For example, a trial of 30 hours means SciPy passes log(108000), the callback converts it to 108000 seconds, the Python solver predicts all 336 temperatures, and the callback returns one score from the 167 calibration residuals. SciPy chooses another trial. These are not calls to OpenModelica. A grid search could call the same objective at predefined log(tau) values; the physics would not change.

After the search, `calibrate.py` writes the baseline and optimal tau in seconds to `data/calibration.json`. `run_modelica.py` reads those values and runs the same Modelica source twice with different `-override=tau=...` flags. The weather and house packages supply the forcing and fixed C. DASSL integrates the equation; the parity check compares its temperatures with the Python recurrence. Agreement checks implementation consistency, not whether the simplified house is physically exact.

To see the actual search rather than an illustrative sequence:

~~~powershell
Import-Csv .\labs\tutorial03\results\optimization_history.csv | Format-Table
~~~

### 6.2 Optional: two adjustable thermal parameters

After the main lab, run:

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial03\scripts\free_fit.py
Import-Csv .\labs\tutorial03\results\free_fit.csv | Format-Table
Invoke-Item .\labs\tutorial03\results\capacity_profile.png
~~~

This exercise uses the same Nelder-Mead method as Lesson 00, but supplies two log parameters instead of one:

~~~python
def objective(log_params):
    tau, c = np.exp(log_params)
    return calibrate.rmse(reference[cal], predict(tau, c)[cal])
~~~

The exponential transformation enforces positive parameters (not engineering upper or lower bounds). Each trial changes both the response time and the solar gain term Qsun/C; UA is derived as C/tau. Three starting points check repeatability, not global optimality. The capacity profile fixes C at each candidate value and uses a nested scalar minimization to refit tau, showing how strongly the data constrain C.

The free fit is an optional Python experiment, not the parameter set passed to OpenModelica by the main runner. It does not replace calibration.json. To reproduce it in Modelica would require overriding both tau and C and independently checking parity. Its lower RMSE does not establish that the fitted capacitance and conductance are the actual envelope properties. See Section 4 for the physical interpretation.

## 7. Independently simulate in OpenModelica

The handwritten [RoomWeather.mo](models/RoomWeather.mo) implements the same ODE:

~~~modelica
parameter Real tau(unit="s", min=1) = HouseData.C/HouseData.UA;
parameter Real C(unit="J/K") = HouseData.C;
der(TRoomC) = (TOutC-TRoomC)/tau + QSolar/C;
TRoomF = 1.8*TRoomC+32;
~~~

It reads the generated house and weather packages and holds each outdoor temperature and window solar gain constant over its own hour, the same assumption the Python solver makes. The initial room state is chosen so that the first-hour mean equals the first EnergyPlus value. Python uses an exact interval recurrence; Modelica uses DASSL numerical integration.

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial03\scripts\run_modelica.py
Get-ChildItem .\labs\tutorial03\build
~~~

The runner generates separate simulate.mos scripts and launches OMC with each build directory as its working directory. Both runs use the same source model and different runtime parameter overrides:

~~~modelica
simflags="-override=tau=131759.096915"
~~~

That is the baseline (physics) tau; the calibrated run substitutes the fitted tau. Stop time is 1,209,600 seconds (336 hours), with 20,160 requested one-minute output intervals and tolerance 1e-8. The solver may use different internal steps or output event records.

Each run removes its previous result CSV, captures compiler output, checks LOG_SUCCESS and verifies the final timestamp. Expect PASS messages for baseline and calibrated variants.

Inspect the generated scripts and compiler logs:

~~~powershell
Get-Content .\labs\tutorial03\build\baseline\simulate.mos
Get-Content .\labs\tutorial03\build\calibrated\simulate.mos
Get-Content .\labs\tutorial03\build\calibrated\compiler.log -Tail 30
~~~

This is how we keep generated C code, executables, XML, logs and CSV files out of the handwritten models directory.

## 8. Numerical parity and engineering performance

~~~powershell
.\.venv\Scripts\python.exe labs\tutorial03\scripts\compare_models.py
Import-Csv .\labs\tutorial03\results\metrics.csv | Format-Table
~~~

First, the script sorts and deduplicates OMC output, checks time coverage, averages the one-minute Modelica output over each EnergyPlus hour with trapezoid integration, and compares those hourly means with the Python predictions. For both variants, maximum absolute difference must be at most 0.01°C. Expect PASS: Python and Modelica numerical parity.

This is a software/numerical acceptance criterion. It does not require agreement with EnergyPlus within 0.01°C.

Next, the script computes four sets of physical approximation metrics:

| Dataset | Model |
|---|---|
| Calibration | Baseline |
| Calibration | Calibrated |
| Validation | Baseline |
| Validation | Calibrated |

Error is Modelica minus EnergyPlus. MAE measures typical absolute error, RMSE emphasizes larger deviations, bias measures signed systematic error, and MaxError is the largest absolute error. The metrics CSV reports Fahrenheit differences; calibration.json reports RMSE in Celsius.

Results from the reference Windows run (OpenModelica 1.26.3, EnergyPlus 26.1.0, OpenStudio 3.11.0, Python 3.14, pandas 3.1.2; the whole run_all.py takes about 27 seconds). Your numbers should be very close:

| Quantity | Baseline (house physics) | Calibrated |
|---|---:|---:|
| tau | 131,759 s (36.60 h) | 118,482 s (32.91 h) |
| UA (C / tau, C = 15,288,480 J/K) | 116.03 W/K | 129.04 W/K |
| Calibration-week RMSE | 1.470°C (2.645°F) | 1.437°C (2.587°F) |
| Held-out validation RMSE | 2.816°C (5.069°F) | 2.787°C (5.017°F) |
| Calibration-week bias | −0.422°F | −0.773°F |
| Validation bias | −3.420°F | −3.557°F |
| Python vs Modelica maximum difference | 2.9e-6°C | 2.2e-6°C |

The optimizer used 11 objective evaluations. The headline is how little calibration has to do: the physics tau is already within 10% of the best fit, and calibration improves the week-1 RMSE by only 0.03°C. The fit nudges tau down, which is the same as saying the house loses heat about 11% faster than the envelope arithmetic suggests. Notice that the bias gets slightly worse in both weeks even as the RMSE improves, which is exactly why the lesson asks you to compare more than one metric.

The held-out week is the real test. Its RMSE is about twice week 1's, with a cold bias of about −3.4 to −3.6°F (about −1.9°C) for both tau values. A single time constant cannot fix a systematic error like that: in week 2 the weather and sun differ, and physics the one-state model leaves out (the sun-warmed attic, sky radiation, layered slab storage) matter more. Do not tune against the holdout repeatedly and then call it independent validation.

Lesson 2's single-week RMSE of 1.470°C used the same house and the same week 1, so it matches this lesson's baseline calibration-week RMSE of 1.470°C: both treat the hourly values as interval means and neither scores the initial record.

## 9. Interpret the plots

~~~powershell
Invoke-Item .\labs\tutorial03\results\temperature_comparison.png
Invoke-Item .\labs\tutorial03\results\model_error.png
~~~

The temperature plot shows Chicago weather, the EnergyPlus reference, and the baseline and calibrated 1R1C trajectories. A vertical marker indicates the start of validation. The error plot shows the signed residuals for both variants. On the reference machine OpenModelica matches the Python interval means to about 1e-6 °C, so the curves below are that solution. The RMSE values are the ones in the table above (week 1: 1.470 °C to 1.437 °C; week 2: 2.816 °C to 2.787 °C).

![EnergyPlus zone air and the baseline and calibrated 1R1C models over two January weeks](images/temperature_comparison.png)

*Outdoor air, the free-floating EnergyPlus room, and the 1R1C model at the envelope tau and at the fitted tau. The dotted line is where the held-out week starts. Week 2 is not used to choose tau.*

![1R1C minus EnergyPlus over the calibration week and the held-out week](images/model_error.png)

*Signed error, model minus EnergyPlus. The fitted tau trims the week-1 RMSE a little and does not remove the cold bias on the held-out week.*

Ask: Does the fitted model respond too quickly or too slowly? Does the residual correlate with weather? Does calibration reduce bias, or simply smooth the temperature response? Are errors larger during the second week?

## 10. Repository layout and generated outputs

~~~
labs/tutorial03/
  README.md
  models/RoomWeather.mo
  scripts/generate_energyplus.py
  scripts/calibrate.py
  scripts/run_modelica.py
  scripts/compare_models.py
  scripts/free_fit.py         # optional exercise
  run_all.py
  energyplus/                 # generated
  data/                       # generated
    weather.csv
    WeatherData.mo
    calibration.json
    python_predictions.csv
  build/                      # generated
    baseline/
    calibrated/
  results/                    # generated
    metrics.csv
    comparison.csv
    optimization_history.csv
    calibration_objective.png
    temperature_comparison.png
    model_error.png
    free_fit.csv              # optional exercise
    capacity_profile.png      # optional exercise
~~~

All four generated directories are gitignored. Run git status --short after the lab to verify no generated artifacts are staged. The runner is independent of the current working directory; the PowerShell examples assume the repository root.

## 11. Troubleshooting

| Symptom | Action |
|---|---|
| Cannot find EnergyPlus | Set ENERGYPLUS_DIR; check the Chicago EPW in WeatherData |
| Cannot find OpenStudio | Set OPENSTUDIO_DIR to the SDK folder (for example C:\openstudio-3.11.0) |
| EnergyPlus fails | Read labs/tutorial03/energyplus/house/run/eplusout.err |
| Expected 336 hourly records | Check run period, report frequency and simulation diagnostics |
| Read-only NumPy array | Pull the tested pandas 3 fix on main |
| Cannot find omc | Check PATH and OMC_EXE |
| OMC baseline/calibrated failed | Inspect corresponding build directory compiler.log |
| Numerical parity failed | Inspect runtime tau override, time alignment, weather package and solver results |
| Poor validation RMSE | Investigate model structure and data; this is not necessarily a software failure |

## 12. Limitations and engineering exercises

EnergyPlus reports hourly means, so this lab holds the forcing constant over each hour and compares predicted interval means; the first hourly zone mean is used to infer the starting state rather than being scored. The 1R1C model includes the sun through the window but omits the attic as a separate zone, solar on opaque surfaces, layered slab and wall heat storage, surface radiation and other effects. A one-week holdout within the same TMY file does not establish real-building generalization.

- [ ] Run all four stages and verify numerical parity.
- [ ] Compare baseline (physics) and fitted tau in hours, convert both to UA, and explain the physical effect.
- [ ] Explain why scaling C and UA together leaves the no-gain model unchanged, and why known solar input breaks that invariance.
- [ ] Examine the objective curve and discuss parameter uncertainty.
- [ ] Compare the two validation RMSE values without assuming improvement.
- [ ] Explain how known heating excitation could help identify C and UA separately.
- [ ] **Exercise:** run the optional free fit, which is not part of run_all, after a full lesson run:

  ~~~powershell
  .\.venv\Scripts\python.exe labs\tutorial03\scripts\free_fit.py
  ~~~

  It fits tau and C together on week 1 from three starting points (the physics values, half tau with twice C, and twice tau with half C) and writes results/free_fit.csv. Check that all three starts give tau = 16.67 h, C = 3.51 MJ/K and UA = 58.5 W/K, with calibration RMSE 0.897°C and held-out RMSE 1.378°C. Then explain why this lower error does not make those parameters better estimates of the house's envelope and slab (see section 4).
- [ ] Propose an improved experiment using distinct weather periods, a 2R2C model with the attic as a second node, and, once available, measured rather than simulated data.

## Engineering deep dive — from heat transfer to system identification

### Refresh: what are C and UA?

C is thermal capacitance (J/K), the effective ability of the building to store heat. UA is thermal conductance (W/K), the rate of heat transfer per degree of indoor/outdoor difference. U is heat-transfer coefficient (W/m² K), A is area (m²), and R = 1/UA is thermal resistance (K/W).

For the house, C = 15.3 MJ/K and UA = 116.03 W/K. With indoor/outdoor temperatures 21°C and 0°C, the initial heat loss is 2.44 kW and the initial cooling slope is −2,437 / 15,288,480 = −1.59 × 10⁻⁴ K/s (−0.57 K/h). This slope decreases in magnitude as the room cools.

For a model with zero heat input, dividing the energy balance by C leaves only UA/C. Scaling both parameters by the same factor leaves that trajectory unchanged. However, this lesson includes a prescribed window solar gain Qsun, so the equation also contains Qsun/C. Scaling both parameters changes the solar response. With sufficiently informative and accurately known solar gains, both coefficients may in principle be identifiable. This lab deliberately fixes C at its envelope-derived value and fits only tau; the reported UA = 129.04 W/K is conditional on that assumption.

### Derive the exact Python interval solver, step by step

Let local time s start at zero for each hourly interval and let the forcing u be constant over the interval, since EnergyPlus reports an hourly mean. The differential equation becomes

$T'(s)+T(s)/\tau=u/\tau.$

The constant u is a particular solution (its derivative is zero and (u-u)/tau is zero). The homogeneous solution is K exp(-s/tau). Add them and impose T(0)=T_k:

$T(s)=u+(T_k-u)e^{-s/\tau}.$

At s=h this is the end-of-hour state carried to the next interval:

$T_{k+1}=u+(T_k-u)e^{-h/\tau},$

and averaging T(s) over the hour gives the interval mean that is compared with EnergyPlus:

$\bar T_k=u+(T_k-u)\,\dfrac{\tau}{h}\left(1-e^{-h/\tau}\right).$

In the actual solar-driven solver, u is the effective forcing temperature Tout + Qsun × tau/C, recalculated for every trial tau. The derivation above applies unchanged to that piecewise-constant forcing. The following worked example sets solar gain to zero.

Every term is a temperature, and h/tau is dimensionless. This is the same exponential decay as Lesson 2, applied one hour at a time with a new outdoor temperature each hour.

Worked example (illustrative, not Chicago data, no sun): T_k=21°C, u=0°C, h=3600 s, and the house's physics tau=131,759 s. The decay factor is exp(-h/tau) = 0.97305, so the state at the next hour is 20.43°C and the mean over the hour is 20.72°C: the slab-heavy house loses only about 0.6°C in an hour even with 21 K of temperature difference. Python repeats this calculation for each of the 336 hours, carrying each predicted end-of-hour state into the next interval. It does not reset the state to the EnergyPlus measurement at every hour.

### What SciPy actually does

~~~mermaid
flowchart TD
    A["Choose trial log(tau)"] --> B["exp converts to positive tau"]
    B --> C["rc_solution predicts 336 hourly means"]
    C --> D["Compare 167 calibration records"]
    D --> E["Return RMSE to SciPy"]
    E --> F{"Converged?"}
    F -->|No| A
    F -->|Yes| G["Save fitted tau and score holdout"]
~~~

SciPy is the optimizer, not the building simulator. The Python function rc_solution is the simulator. The objective function converts log_tau to tau, calls rc_solution, computes calibration RMSE, records the trial in optimization_history.csv, and returns a single number. The bounded scalar optimizer chooses its next trial based on objective evaluations. It does not need a gradient or recompile OpenModelica.

Why log space? The search spans 600 to 2,592,000 seconds, a factor of 4320. Equal changes in log(tau) represent equal multiplicative changes in tau. The 100-point plot sweep is separate from the optimizer's 11 evaluations in the reference run.

For a tiny illustrative residual vector [1,-2,2]°C, RMSE = sqrt((1+4+4)/3) = 1.732°C, while mean bias = 0.333°C. RMSE cannot cancel positive and negative errors; bias can. This explains why both metrics matter.

### Interpret the actual calibration

The reference run changed tau from the physics value of 36.60 h to 32.91 h, reducing calibration RMSE from 1.470°C to 1.437°C and holdout RMSE from 2.816°C to 2.787°C. The fitted house responds slightly faster than the envelope arithmetic predicts. The validation bias stayed near −3.4 to −3.6°F with either tau. A single effective time constant cannot remove a systematic error caused by omitted physics; the useful finding is that the hand-derived UA and C were already close to the best one-state fit.

EnergyPlus supplies simulated reference data, Python supplies a fast exact interval solver, SciPy selects a parameter, and OpenModelica independently integrates the same reduced equation. Numerical parity tests implementation; reference error tests model adequacy.

### The plant Lesson 04 actually controls

Write the one-state balance with every term visible, then drop the ones that are zero in the experiment you are looking at:

$$C\frac{dT}{dt}=UA(T_{out}-T)+Q_{solar}+Q_{heat}.$$

Before any number, state the sign and the unit. \(UA(T_{out}-T)\) is in watts. It is negative when the room is warmer than outdoors, so the room loses heat. \(Q_{heat}\) is watts delivered to the room air. \(C\) is joules per kelvin, so the left side is watts as well.

This lesson is the free-floating case: \(Q_{heat}=0\), and the solar term is the window transmission carried in from EnergyPlus. SciPy fits \(\tau=C/UA\) offline on that record. It does not turn a heater on.

The optional Lesson 04 appendix puts a known heater back into the same equation. At 21 °C indoors, 0 °C outdoors, and zero gains, \(116\,\mathrm{W/K}\times 21\,\mathrm{K}\) is about 2.44 kW of loss (the envelope UA is 116.03 W/K; 116 W/K is the rounded factor). With 5 kW delivered and \(C=15.29\,\mathrm{MJ/K}\),

$$\frac{dT}{dt}=\frac{5000-116\times 21}{15.29\times 10^6}\times 3600\approx 0.60\,\mathrm{K/h}$$

(0.60 °C/h) at that first instant. The rise slows as the loss grows. That trajectory belongs to the appendix. Lesson 04's main EnergyPlus run does not receive the fitted \(\tau\), and it does not receive this 5 kW heater.

The EnergyPlus zone-air control volume is a different storage term. Its air balance exchanges heat by convection with the inside faces of the surfaces, adds convective internal gains, adds infiltration (outdoor air exchanged with zone air), and adds the sensible rate the HVAC system delivers to the air. Transmitted solar is absorbed by the surfaces it strikes, including the slab; the slab's storage sits in the construction, and only the convective fraction of that surface heat reaches the zone air. The attic can lose or gain heat through the ceiling construction without any interzone airflow. The Lesson 01 house also has internal gains and a cooling setpoint that is independent of the heating setpoint. The Lesson 02 \(C\) lumps slab and air into one node tied directly to the thermostat temperature. EnergyPlus's zone capacitance is the air (plus a small multiplier), so the same 5 kW would move the air temperature much faster than 0.60 K/h, while the surfaces lag behind. The hand curve and the EnergyPlus curve are different experiments.

The zone-air integration and the ideal-loads equipment are described in the EnergyPlus 25.2 Engineering Reference: [Basis for the Zone and Air System Integration](https://bigladdersoftware.com/epx/docs/25-2/engineering-reference/basis-for-the-zone-and-air-system-integration.html) and [Ideal Loads Air System](https://bigladdersoftware.com/epx/docs/25-2/engineering-reference/ideal-loads-air-system.html). The 1R1C appendix stays optional.

A known thermal input can separate \(C\) and \(UA\) in the one-state model, because \(T'=aQ+b(T_{out}-T)\) with \(a=1/C\) and \(b=UA/C\). In a real building, a commanded heater percentage is a different quantity from delivered thermal power. Measurement uncertainty, solar gains, airflow, safety limits and model structure all sit between those two. That is a reason to test sequences in simulation before anyone touches live equipment.

## Next lesson

[Lesson 04](../tutorial04/README.md) introduces ASHRAE CDL thermostat logic and elementary control blocks. It first tests the controller on its own at the house setpoint, then exports it as an FMI co-simulation FMU and runs it on the EnergyPlus house (ideal loads, its own constructions, gains and cooling setpoint). The 1R1C closed loop, including the 5 kW heater above, stays an optional appendix. The physics model does not need to be CDL compliant; the portable control sequence does.

References: [SciPy minimize_scalar](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.minimize_scalar.html), [OpenModelica user guide](https://openmodelica.org/doc/OpenModelicaUsersGuide/latest/), [EnergyPlus documentation](https://bigladdersoftware.com/epx/docs/).
