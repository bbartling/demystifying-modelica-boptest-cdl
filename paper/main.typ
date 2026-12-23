// Demystifying Modelica, BOPTEST, and CDL for HVAC Controls - course paper.
// Build: python scripts/build_paper.py

#let navy = rgb("#1e3a5f")
#let accent = rgb("#2563eb")

#set document(title: "Demystifying Modelica, BOPTEST, and CDL for HVAC Controls", author: "Ben Bartling", date: datetime(year: 2026, month: 12, day: 23))
#set page(
  paper: "us-letter",
  margin: (x: 2.2cm, top: 2.2cm, bottom: 2.2cm),
  header: context {
    if counter(page).get().first() > 1 [
      #set text(8.5pt, fill: rgb("#475569"))
      #grid(columns: (1fr, auto), [Demystifying Modelica, BOPTEST, and CDL for HVAC Controls], [Bens Software Solutions LLC])
      #line(length: 100%, stroke: 0.4pt + rgb("#94a3b8"))
    ]
  },
  footer: context align(center, text(9pt, fill: rgb("#475569"), counter(page).display("1"))),
)
#set text(font: ("Libertinus Serif", "DejaVu Serif"), size: 10.5pt, lang: "en")
#set par(justify: true, leading: 0.62em)
#set heading(numbering: none)
#show heading.where(level: 1): it => { v(0.6em); text(fill: navy, size: 15pt, it); v(0.2em) }
#show heading.where(level: 2): it => { v(0.3em); text(fill: navy, size: 12pt, it); v(0.1em) }
#show raw.where(block: true): it => block(fill: rgb("#f1f5f9"), inset: 8pt, radius: 4pt, width: 100%, text(size: 8.6pt, it))
#show figure.caption: it => text(size: 9pt, it)
#set table(stroke: 0.4pt + rgb("#94a3b8"), inset: 5pt)
#show table: set text(size: 9pt)
#show table: set par(justify: false)

#let codefile(path, lang: "python") = raw(read("../" + path), lang: lang, block: true)

// ---------- Title block ----------
#align(center)[
  #v(1.2cm)
  #text(22pt, weight: "bold", fill: navy)[Demystifying Modelica, BOPTEST, and CDL for HVAC Controls]
  #v(0.2cm)
  #text(13pt, fill: rgb("#334155"))[Toward building digital twins: physics simulation, control sequences and BAS points that can be compared with a real building]
  #v(0.6cm)
  #text(12pt, weight: "semibold")[Ben Bartling]
  #linebreak()
  #text(10.5pt)[Bens Software Solutions LLC]
  #linebreak()
  #text(9.5pt, fill: rgb("#475569"))[YouTube series: Talk Shop With Ben \u{00b7} Course repository: github.com/bbartling/demystifying-modelica-boptest-cdl]
  #v(0.2cm)
  #text(9.5pt, fill: rgb("#475569"))[December 2026]
]

#v(0.4cm)
#block(inset: (x: 1.2cm))[
  #align(center, text(weight: "bold")[Abstract])
  #set text(size: 10pt)
  #par(justify: true)[
  A building digital twin is a physics simulation that has been dialed in to a real building: its fuel use, its meters
  and its building automation system (BAS) sensors. This paper compiles Lessons 0 to 12 of an open course that builds the parts
  such a twin needs, with mostly open tools. EnergyPlus and IBPSA BOPTEST supply the physics. A thermostat written in the
  ASHRAE Standard 231 Control Description Language (CDL) runs as a Functional Mock-up Unit (FMU) and is translated for
  Niagara and Normal Framework. The paper lists the points that EnergyPlus exposes for six common HVAC systems, catalogs the
  twelve test cases in BOPTEST 0.9.0, and explains what it takes to use your own building instead. It then drives one
  VAV box with a hot-water reheat coil from its boundaries in both simulators: air temperature, airflow, valve and
  hot-water temperature go in; leaving air and zone temperature come out. On a real box, the difference between those outputs and the
  sensors can point to balancing problems, leaking valves, unmodeled losses or a bad sensor. The workflow is
  a preliminary proof of concept for automated functional performance testing (AFPT) and model-based commissioning. All numbers come from recorded simulation runs. No real
  building has been calibrated yet, the field log is synthetic, and no equipment in a building was commanded.
  ]
  #v(0.2cm)
  *Keywords:* digital twin, calibration, EnergyPlus, BOPTEST, Modelica, Spawn of EnergyPlus, CDL, ASHRAE 231P, FMU, BAS points, VAV reheat, automated functional performance testing, commissioning.
]

#v(0.4cm)
#outline(title: [Contents], depth: 2, indent: 1em)

= Introduction: from simulation to digital twin

A simulation describes _a_ building. A digital twin has to describe _this_ building. The difference is calibration: the model is
adjusted until it agrees with the fuel bills, then with the interval meters, then with the BAS sensors, and it is checked on
data that was not used for the adjustment. Each level is harder than the one before. A model can match a yearly bill for
the wrong reasons, and a sensor-level match is where wrong reasons start to show.

#figure(
  table(
    columns: (auto, 1.1fr, 1.2fr, auto),
    align: left,
    table.header([*Level*], [*Compare with*], [*What it can reveal*], [*In this paper*]),
    [1. Fuel use], [Monthly gas and electricity bills], [Envelope, air leakage, internal loads, schedules], [Lesson 0],
    [2. Meters], [Interval electricity, heat and flow meters], [Operating hours, part-load behavior, meter errors], [Lesson 12],
    [3. BAS sensors], [Zone, supply air, leaving air and water temperatures], [Single coils, valves, dampers and sensors], [Lessons 11, 12],
    [4. Response], [What happens after a command], [Whether equipment does what it is told], [Lessons 8, 10, 11],
  ),
  caption: [Four levels of dialing in a twin. The course practices them on simulated or synthetic data.],
)

Checking an actuator, a heat delivery or a control sequence is therefore a step and not the goal. The twin needs a list of
points it can read and write, control logic that matches the building, physics that accepts the
measured conditions, and tests that say how far the result can be trusted.

The work is divided on purpose. EnergyPlus (with OpenStudio as its model builder) and the BOPTEST models own the physics.
Modelica carries the CDL sequence and the BOPTEST plants. Python connects the pieces. Normal Framework is
the IoT platform that hosts hooks, points and the viewer.

#figure(
  table(
    columns: (auto, 1fr, auto),
    align: (center, left, left),
    table.header([*Lesson*], [*Topic*], [*Main tools*]),
    [0], [Fit synthetic bills with Guideline 14 metrics], [EnergyPlus, SciPy],
    [1], [Build the house with OpenStudio], [OpenStudio SDK],
    [2], [CDL basics and the FMU], [OpenModelica, Buildings, FMPy],
    [3], [CDL FMU drives EnergyPlus], [FMPy, EnergyPlus API],
    [4], [CDL to pybog / Niagara and Normal Framework], [modelica-json, pybog, Node.js],
    [5], [Unity / WebGL viewer], [Unity 6, Flask],
    [6], [Walk the generated deployment code], [graph JSONL, .bog],
    [7], [Scale the same CDL to independent instances], [FMPy],
    [8], [Functional performance testing with EnergyPlus actuators], [EnergyPlus API, NF hook],
    [9], [BOPTEST Docker + Flask + Unity digital twin], [BOPTEST 0.9, Flask],
    [10], [Normal Framework IoT app, FPT, split-host bench], [NF, boptest-sdk patterns],
    [11], [EnergyPlus BAS points list and VAV reheat bench], [EnergyPlus API, BOPTEST 0.9],
    [12], [Offline field-comparison pilot], [NumPy, saved BOPTEST runs],
  ),
  caption: [Course map. Lessons 9 to 11 connect the controls to benchmark physics and BAS-style points.],
)

#figure(
  image("../labs/tutorial05/images/unity_dashboard.png", width: 85%),
  caption: [Lesson 5 Unity viewer dashboard for the little house.],
)

== What was tested, and on what <evidence>

A passing test is worth only as much as the thing it ran on. This paper uses five names for that.

#figure(
  table(
    columns: (auto, 1fr, 1.1fr),
    align: left,
    table.header([*Evidence*], [*What ran*], [*What it cannot show*]),
    [EnergyPlus run], [Lessons 0, 1, 3, 8 and 11; compiled CDL FMUs drive Lessons 3 and 8], [How a real house or unit behaves. The bills in Lesson 0 are synthetic],
    [Test double], [Small stand-ins for BOPTEST and Normal Framework; this is what continuous integration runs], [Plant behavior. It checks messages, errors and bookkeeping],
    [Docker BOPTEST], [The real BOPTEST 0.9.0 service: Lesson 9, the VAV bench in Lesson 11, and the plant behind Lesson 10], [A real building. The plants are benchmark models],
    [Offline replay], [Saved files only: Lesson 12], [A field result. The log is synthetic],
    [Live Normal Framework], [Lesson 10 on a real Normal Framework server on a Raspberry Pi, with Docker BOPTEST as the plant (December 23, 2026)], [Field equipment. The plant is still a simulation, and nothing physical was commanded],
  ),
  caption: [Evidence used in the course.],
)

= Lesson 0: EnergyPlus does the heat balance

Calibration starts with fuel use. Lesson 0 calibrates a one-zone EnergyPlus box to synthetic monthly bills. It varies air leakage and lighting, then
tests pairs of constant heating and cooling setpoints. EnergyPlus calculates temperatures and meter readings.
The fit is judged with ASHRAE Guideline 14 monthly metrics: the normalized mean bias error (NMBE) and the
coefficient of variation of the root mean square error (CV(RMSE)),

$ "NMBE" = (sum_i (m_i - s_i)) / ((n - p) thin overline(m)) times 100%, quad
  "CV(RMSE)" = 1/overline(m) sqrt((sum_i (m_i - s_i)^2)/(n - p)) times 100% $

where $m_i$ are the bill values, $s_i$ the simulated values, $n$ the number of months and $p$ the number of fitted
parameters (the course uses $p = 1$). Passing these checks on synthetic bills shows how to compare simulated and target data; it does not
validate a real building. The setpoint search is a separate exercise with a limited budget.

#figure(
  grid(columns: (1fr, 1fr), gutter: 8pt,
    image("../labs/tutorial00/images/modeled_vs_bills.png"),
    image("../labs/tutorial00/images/grid_vs_scipy.png")),
  caption: [Lesson 0: modeled monthly energy against the synthetic bills, and grid search against SciPy optimization.],
)

#figure(
  table(
    columns: (1.5fr, auto, auto, auto, auto, auto, auto),
    align: (left, right, right, right, right, right, left),
    table.header([*Model*], [*Runs*], [*Air changes per hour*], [*Lighting W/m²*], [*NMBE %*], [*CV(RMSE) %*], [*Monthly limits*]),
    [Before calibration], [1], [1.20], [14.0], [-57.99], [60.52], [not met],
    [Best of the grid], [6], [0.40], [8.00], [-0.20], [2.79], [met],
    [SciPy Nelder-Mead], [30], [0.389], [8.05], [+0.07], [2.76], [met],
  ),
  caption: [Lesson 0 on Windows with EnergyPlus 26.1.0, December 23, 2026. The limits are 5% for NMBE and 15% for CV(RMSE).],
) <lesson0-results>

SciPy wins by 0.03 points (@lesson0-results), which is too little to matter. It used 30 runs and 156 s, against 6 runs and 35 s
for the grid. The grid contains the values that created the bills, so a real building would not be this easy.

= Lesson 1: Build the house with OpenStudio

OpenStudio is the middle layer: the model is edited in the SDK or Application, OpenStudio writes an IDF, and
EnergyPlus runs the heat balance. The lesson builds the flat-roof box and the full house with a gable roof, attic,
south window and north door, all from the shared `labs/house.json`. It checks that the OpenStudio box matches a
plain EnergyPlus IDF at the same inputs (annual electricity within 2%). Both models use 21/24 °C schedules and an
all-electric packaged terminal heat pump.

An annual match can hide errors that cancel. The lesson therefore also lists the model minus the synthetic bill for
each month. With the Lesson 0 fit the box is within 0.1% for the year, but its months run from 5.5% low in November to
6.1% high in April. The detailed house is 1.6% high for the year, with months from 4.4% low to 8.9% high.

#figure(
  grid(columns: (1fr, 1fr), gutter: 8pt,
    image("../labs/tutorial01/images/openstudio_app_house.png"),
    image("../labs/tutorial01/images/monthly_comparison.png")),
  caption: [Lesson 1: the OpenStudio house and the monthly comparison.],
)

= Lesson 2: CDL basics and the FMU

ASHRAE Standard 231 defines the Control Description Language. CDL describes a sequence as blocks and wires;
the Modelica Buildings library supplies the blocks. The course thermostat takes heating and cooling setpoints and
the room temperature and returns a heating call and a cooling call. Each call uses a hysteresis block with a
$plus.minus 0.5$ K band, so the decision depends on the previous call:

$ e_h = T_"set,heat" - T_"room", quad
  u_h = cases(1 & "if" e_h > 0.5 "K", 0 & "if" e_h < -0.5 "K", u_h^"prev" & "otherwise") $

$ e_c = T_"room" - T_"set,cool", quad
  u_c = cases(1 & "if" e_c > 0.5 "K", 0 & "if" e_c < -0.5 "K", u_c^"prev" & "otherwise") $

#codefile("labs/tutorial02/models/HeatingThermostat.mo", lang: "modelica")

OpenModelica compiles the block to an FMU, which FMPy runs on the bench with scripted room temperatures.

#figure(
  image("../labs/tutorial02/images/thermostat_open_loop.png", width: 80%),
  caption: [Lesson 2: scripted room temperatures through the exported FMU; bands come from the hysteresis parameters.],
)

The same thermostat exists in several copies, because Normal Framework and BOPTEST cannot all load an FMU. A recorded
run of the compiled FMU is the reference for all of them. It covers both band edges from both sides, reversals, setpoint
changes and two zones side by side, and it is tied to the hash of the CDL source.

#table(
  columns: (auto, auto, 1fr),
  table.header([*Route*], [*Used by*], [*Check*]),
  [Compiled CDL FMU], [Lessons 2, 3, 7], [is the reference],
  [Python port], [Lesson 9, the Lesson 10 test], [gives the same calls at every step of the FMU trace],
  [Generated JavaScript], [Lesson 4], [the same trace],
  [Hand-ported JavaScript], [Lesson 10 hook], [the same trace],
)

= Lesson 3: CDL FMU drives EnergyPlus

Python connects the controller and the building. After warmup, an EnergyPlus callback gives Python the current
`ZONE ONE` air temperature; Python sends it and both setpoints to the FMU in kelvin, and applies the FMU calls to
the packaged terminal heat pump. The lesson checks calls, supply measurements, interval energy and feedback.

A call, delivered heat, electricity and compressor runtime are different numbers. For four January days and three July
days at 21/24 °C the run gave:

#table(
  columns: (1fr, auto, auto, auto, auto),
  table.header([], [*Delivered to the room*], [*Compressor electricity*], [*Compressor runtime*], [*Calls*]),
  [Heating], [108.5 kWh], [0.3 kWh], [0.2 h], [32.3 h],
  [Cooling], [58.7 kWh], [19.1 kWh], [14.7 h], [15.2 h],
)

The unit used 139.4 kWh, and 113.1 kWh of that was backup electric heat. This model locks the compressor out below 2 °C
outdoors, so the room got its heat while the compressor hardly ran. The call and the room temperature do not show that.

#figure(
  grid(columns: (1fr, 1fr), gutter: 8pt,
    image("../labs/tutorial03/images/cosim_january.png"),
    image("../labs/tutorial03/images/cosim_heating.png")),
  caption: [Lesson 3: closed-loop co-simulation of the CDL FMU with the EnergyPlus heat-pump house.],
)

= Lesson 4: CDL to pybog (Niagara) and Normal Framework

Lesson 4 follows one wire from the thermostat to a Niagara example and a Normal Framework JavaScript template.
The CDL model is exported to JSON, turned into a graph (JSONL), and translated with pybog into a Niagara `.bog`
wire sheet; the same logic is written as a Normal Framework hook that Node.js can test without a building
automation system. The real CXF export is optional.

= Lesson 5: Unity / WebGL viewer

Unity displays the EnergyPlus results as a 3D digital twin of the house. The dashboard distinguishes saved hourly
results, hourly replay and a live EnergyPlus stream. A browser cannot open UDP sockets, so the WebGL player polls a
Flask server at `/api/live`, which relays the newest timestep. Lessons 9 and 10 first reused this viewer. They now open the React Three Fiber twin by default and keep Unity on legacy routes (see _Unity WebGL and React Three Fiber for the browser twin_ in Lesson 9).

#figure(
  grid(columns: (1fr, 1fr), gutter: 8pt,
    image("../labs/tutorial05/images/unity_trend.png"),
    image("../labs/tutorial05/images/cold_january_inside_surfaces.png")),
  caption: [Lesson 5: comfort trend popup and cold-January interior surface temperatures.],
)

= Lesson 6: Walk the generated deployment code

Lesson 6 lines up the CDL source with what Lesson 4 produced: graph JSONL, the Niagara wire sheet and the Normal
Framework hook, port by port.

= Lesson 7: Scale the same CDL

Two rooms can read the same 21 °C and still need different actions if one just warmed up and the other just cooled
down. Lesson 7 gives each room its own FMU instance with scripted sensors and checks that the instances keep
separate histories. It also sketches the point mapping toward Brick and ASHRAE 223P for larger systems.

= Lesson 8: Functional performance testing with EnergyPlus actuators

Lesson 8 runs a timed blast test. A CDL schedule (`BlastTest.mo`) commands off, forced heating, off, cooling request
and off over five hours through EnergyPlus `set_actuator` calls on the zone heating and cooling setpoints and the heat
pump availability schedule, then releases control with `reset_actuator` so the native 21/24 °C thermostat resumes.
The same sequence is boiled down into a deployable Normal Framework hook (`cdl-fpt-demo`) that writes only virtual
points, and the Lesson 5 viewer can follow those points through the Flask NF bridge.

The test gives a verdict for each request and does not accept a setpoint readback or a running fan as proof.

#table(
  columns: (auto, 1fr, auto),
  table.header([*Request*], [*Evidence*], [*Verdict*]),
  [January heating], [3,452 W reached the room; compressor 0 W, backup coil 3,500 W, at -11.9 °C outdoors], [proven for heat delivery, not for the compressor],
  [January cooling], [room at most 15.4 °C, below the 20 °C cooling setpoint; the fan ran, the compressor did not], [inconclusive: no load],
  [July cooling], [compressor 1,599 W against 0 W and room cooling 3,610 W against 0 W in a matched run without the call], [proven],
)

These are verdicts on one simulated unit. They do not cover rated capacity or efficiency.

#figure(
  image("../labs/tutorial08/images/blast.png", width: 78%),
  caption: [Lesson 8 in January: the actuator overrides, then the native thermostat. All heat comes from the backup coil.],
)

#figure(
  image("../labs/tutorial08/images/blast_july.png", width: 78%),
  caption: [Lesson 8 in July: the cooling call against the same day with the call withheld.],
)

= Lesson 9: BOPTEST Docker, Flask and the Unity digital twin

== What BOPTEST is

IBPSA Project 1 BOPTEST provides benchmark buildings as compiled FMUs behind a Docker REST service. Each test case
offers named overwrite inputs (`<name>_u` with `<name>_activate`) and measurements, and scores controllers with
common KPIs. It was made to compare controllers on the same building. A digital twin asks for something
else, the same controller on _your_ building, so it matters what is in the box.

== What BOPTEST 0.9.0 ships <catalog>

Version 0.9.0 (November 2025) contains twelve test cases: nine buildings and three small development prototypes. All
twelve run as FMI 2.0 FMUs. @boptest-cases lists them.

Only `multizone_office_complex_air` contains an EnergyPlus model. It uses Spawn: EnergyPlus 9.6, the version built into this test case, computes the
envelope from an IDF inside the FMU, and Modelica computes the air handlers, boxes, plant and controls. The other
eleven are pure Modelica. Lessons 9, 10 and 12 use the heat-pump case.

#figure(
  table(
    columns: (auto, 1.55fr, 0.8fr, auto, auto),
    align: (left, left, left, right, left),
    table.header([*Test case*], [*Building and HVAC*], [*Climate*], [*In / out*], [*Library*]),
    text(7.6pt)[`bestest_air`], [One room (BESTEST 900), idealized four-pipe fan coil], [Denver], [4 / 31], [B],
    text(7.6pt)[`bestest_hydronic`], [One room, gas boiler and radiator], [Brussels], [4 / 27], [I],
    text(7.6pt)[`bestest_hydronic_heat_pump`], [One zone, air-source heat pump, floor heating], [Brussels], [4 / 36], [I],
    text(7.6pt)[`twozone_apartment_hydronic`], [Two-zone apartment, heat pump, floor heating; heating only], [Milan], [6 / 47], [B, I],
    text(7.6pt)[`multizone_residential_hydronic`], [Eight-zone house, gas boiler, radiators, ideal cooling], [Bordeaux], [27 / 56], [B],
    text(7.6pt)[`singlezone_commercial_hydronic`], [University building as one zone, district heat, radiator, AHU with heat recovery], [Copenhagen], [9 / 38], [B],
    text(7.6pt)[`multizone_office_simple_hydronic`], [Two-zone office, fan coils, ventilation AHUs, air-to-water heat pump, air-cooled chiller], [Brussels], [40 / 79], [B, I],
    table.cell(fill: rgb("#dbeafe"), text(7.6pt)[`multizone_office_simple_air`]), table.cell(fill: rgb("#dbeafe"))[*Five-zone office floor, one VAV AHU with hot-water reheat*, air-to-water heat pump, air-cooled chiller], table.cell(fill: rgb("#dbeafe"))[Chicago], table.cell(fill: rgb("#dbeafe"))[29 / 66], table.cell(fill: rgb("#dbeafe"))[B],
    table.cell(fill: rgb("#dbeafe"), text(7.6pt)[`multizone_office_complex_air`]), table.cell(fill: rgb("#dbeafe"))[*15-zone large office, three VAV AHUs with hot-water reheat*, gas boilers, water-cooled chillers; Spawn], table.cell(fill: rgb("#dbeafe"))[Chicago], table.cell(fill: rgb("#dbeafe"))[91 / 204], table.cell(fill: rgb("#dbeafe"))[B],
    text(7.6pt)[`testcase1`], [Prototype: one simplified zone and a heater], [sine wave], [1 / 3], [B],
    text(7.6pt)[`testcase2`], [Prototype: single-zone AHU], [cold, dry file], [2 / 6], [B],
    text(7.6pt)[`testcase3`], [Prototype: two simplified zones with heaters], [sine wave], [2 / 6], [B],
  ),
  caption: [All BOPTEST 0.9.0 test cases. In / out: overwrite inputs and measurements. B: Modelica Buildings library, I: IDEAS. Shaded: AHU, VAV and hot-water reheat.],
) <boptest-cases>

== Can you use your own building? <swap>

*Changing between shipped cases is easy; changing the building inside a case is not.* Another case is another name in the
select request, plus a new point map. The geometry, equipment sizes and weather file are compiled into the FMU, and the
published inputs are control points. There is no input for the weather of last Tuesday, the insulation or the
coil size. "Pick the closest case" is fine for testing a controller or a method, but such a case cannot be calibrated
to a real building through the REST service. That takes your own model, and @swap-table lists the routes.

If you have or can build an IDF, the direct EnergyPlus route is the shortest: the tools are free, and measured weather
can go into the weather file. BOPTEST remains the better place to test controls and
test methods on a plant that others can run too. This course uses both.

#figure(
  table(
    columns: (1fr, 1.5fr, 1.5fr),
    align: left,
    table.header([*Route*], [*What you do*], [*The catch*]),
    [Custom Modelica model in BOPTEST], [Add `Overwrite` and `Read` blocks, export with BOPTEST's `parser.py`, add weather, price, occupancy and KPI data, place `wrapped.fmu` in `testcases/<name>/models/` and provision it], [The 0.9.0 parser accepts JModelica, OCT (Optimica) and Dymola, *not OpenModelica*. OCT and Dymola are commercial. JModelica's developer ended its open-source distribution in December 2019],
    [Your EnergyPlus IDF in BOPTEST], [Not possible directly. BOPTEST loads FMUs and not IDF files], [Use Spawn or one of the last two rows],
    [Spawn of EnergyPlus], [Keep the IDF for the envelope; build the HVAC in Modelica; then follow row one], [Spawn removes the EnergyPlus HVAC objects from the IDF, so an existing VAV system must be rebuilt. BOPTEST runs Spawn FMUs but leaves compiling them to you],
    [Own BOPTEST service], [Run the Docker service yourself and upload a private case], [Solves hosting, not modeling: the FMU is still needed],
    [EnergyPlus Python API], [Run your IDF and weather file as they are; read and write points at each time step (Lessons 3, 8, 11)], [Free and open source. No REST service, sessions or KPIs: you write the loop],
    [Alfalfa], [Serve an OpenStudio model, or an FMU, through REST], [OpenStudio models need a workflow file and a measure that exposes the points],
  ),
  caption: [Ways to replace the building model.],
) <swap-table>

== The heat-pump test case

The closest published match to the course heat-pump house is
`bestest_hydronic_heat_pump`: a single-zone BESTEST 900 dwelling with an air-source heat pump and radiant floor
heating, in Brussels weather, with a PI baseline controller on the zone operative temperature setpoint. The
comparison is therefore the same controller logic on a different building and interface.

#table(
  columns: (auto, 1fr, 1fr),
  table.header([], [*Course little house*], [*BOPTEST heat-pump case*]),
  [Physics], [EnergyPlus, air-to-air PTHP], [IDEAS Modelica FMU, heat pump + floor heating],
  [Interface], [`set_actuator` / `get_actuator`], [`POST /advance/{testid}` with overwrite inputs],
  [Writable], [setpoints, availability], [`oveTSet_u`, `oveHeaPumY_u`, `ovePum_u`, `oveFan_u` + `_activate`],
  [Scoring], [lesson checks], [`GET /kpi/{testid}`],
)

== Controller and bridge

The Lesson 2 CDL thermostat is ported line for line to Python (`cdl_thermostat.py`). It supervises BOPTEST through
`oveTSet_u`: heating ON writes 21 °C, heating OFF writes a 16 °C setback, and baseline mode releases the overwrite
with `oveTSet_activate = 0`. Flask advances the BOPTEST session and maps each
sample into the `/api/live` JSON that the viewer polls. Flask serves the React Three Fiber twin at `/`
and keeps the Lesson 5 Unity build at `/unity/`.

```bash
cd labs/tutorial09
git clone --depth 1 --branch v0.9.0 https://github.com/ibpsa/project1-boptest.git boptest
docker compose up -d --build
docker compose --profile provision run --rm provision
python simulate.py --plot
python flask_app.py        # http://127.0.0.1:5009/
```

#figure(
  image("../labs/tutorial09/images/boptest_cdl_vs_baseline.png", width: 88%),
  caption: [Lesson 9: BOPTEST `bestest_hydronic_heat_pump`, peak heating day, baseline controller versus the Lesson 2 CDL supervisor.],
)

#table(
  columns: (1fr, auto, auto, auto, auto),
  table.header([*Mode*], [*Zone min °C*], [*Zone max °C*], [*`ener_tot` kWh/m²*], [*`tdis_tot` Kh/zone*]),
  [BOPTEST baseline], [20.34], [21.42], [0.322], [0.770],
  [Lesson 2 CDL supervisor], [20.41], [21.59], [0.285], [1.457],
)

The CDL supervisor uses less energy but allows more discomfort because its on/off setpoint switching lets the zone
dip further than the modulating PI baseline. Both kept the zone between about 20.3 and 21.6 °C. This is one simulated day
in one benchmark case, not a savings estimate. The plant only heats, so the CDL cooling call is advisory here.

== One viewer for Lessons 9 and 10

Lessons 9 and 10 share one page overlay, `labs/tutorial09/twin_ui.js`: the same header, status chip, controls and five
telemetry cards. The cards show the live bench sensor zone temperature, the BOPTEST digital twin zone temperature,
their difference (bench minus twin, in kelvin), the heating setpoint, and the outdoor temperature with heat-pump power.
Lesson 9 has no Normal Framework and no bench controller, so its bench card says that no live bench sensor is configured.
The shared overlay runs in the Lesson 9 Flask app on the development computer. The panels drawn inside the Unity canvas
are compiled into the WebGL build and still say EnergyPlus. Editing those labels could not be checked safely without
Unity 6, so the build itself was left unchanged.

== Unity WebGL and React Three Fiber for the browser twin <viewers>

The course started its 3D viewers in Unity. Lesson 5 built a Unity WebGL viewer (`labs/tutorial05/UnityViewer/`, Unity `6000.4.6f1`), and Lessons 9 and 10 first served that build. On December 23, 2026, pull request \#55 (merged at `ed4946b`) made a React Three Fiber viewer the default browser twin for Lessons 9 and 10. Unity is kept as part of the learning trail: the Unity project and its prebuilt WebGL files stay in `labs/tutorial05/`, Flask still serves Unity with the shared overlay at `/unity/`, and the Normal Framework package keeps it at `static/unity/`. Active browser twin development moves to `labs/twin_viewer/`: React 19, Vite, React Three Fiber (`@react-three/fiber` and `@react-three/drei`) and Three.js.

#table(
  columns: (1.05fr, 1.6fr, 1.6fr),
  table.header([], [*Unity WebGL (Lesson 5 build)*], [*React Three Fiber (`labs/twin_viewer/`)*]),
  [Built files for the browser],
  [`Build/`: 16,549,229 bytes as committed (gzip). Unpacked: `webgl.wasm` 45,409,249 bytes, `webgl.data` 12,676,665 bytes, framework 441,458 bytes, loader 26,982 bytes; 58,554,354 bytes in all. Whole `webgl/` folder with `StreamingAssets` and template: 17,350,905 bytes],
  [JavaScript and CSS: 1,219,970 bytes raw, 331,353 bytes gzipped. Whole `dist/`: 1,235,133 bytes without the copied `StreamingAssets`, 2,017,303 bytes with them (782,170 bytes, the same files Unity loads)],
  [Build toolchain],
  [Proprietary Unity `6000.4.6f1` editor with WebGL Build Support and license activation; the scene, prefabs and in-canvas UI are compiled into the WebGL binary],
  [Plain `npm ci` and `npm run build` (TypeScript check, then Vite); on this check the build took about 1 s on Linux, so any Linux CI runner can rebuild it],
  [Load on the browser and the Raspberry Pi (about 905 MiB RAM)],
  [The browser must download and unpack the 45 MB WebAssembly module. On the Pi, available memory fell to 105 MB just after a browser loaded the Unity files],
  [About 1.2 MB of JavaScript and CSS, about 0.33 MB over the wire when gzipped. Memory use of the new viewer on the Pi has not been measured yet],
  [Headless verification],
  [Headless Chromium timed out while capturing a screenshot of the Unity WebGL page on the bench check, so no live Pi Unity screenshot was saved],
  [`scripts/headless-screenshots.mjs` renders the viewer in headless Chromium with SwiftShader WebGL and checks four distinct screenshots],
  [Iteration by people and AI agents],
  [Labels and panels drawn inside the canvas need a new Unity build, so they still say EnergyPlus; scene files are editor YAML and changes are hard to review as diffs],
  [Small, readable TypeScript, React and CSS diffs; unit tests (Vitest) and a headless screenshot script; REST calls, point history and the comparison chart are ordinary web code],
  [Where it is stronger],
  [Richer shaders and lighting, very large scenes, VR and game-style walkthroughs, and asset-store tooling],
  [A single-building twin with shaded surfaces, floating labels, focus views and charts],
)
#align(center, text(9pt)[Unity WebGL and React Three Fiber for the Lessons 9 and 10 browser twin. Sizes were measured from the repository at `ed4946b`: the committed `labs/tutorial05/webgl/` files, and a fresh `npm ci && npm run build` of `labs/twin_viewer/` (its `dist/` is not committed). Gzipped sizes use `gzip -9`.])

#v(0.3em)
The React Three Fiber build is much lighter to download and unpack: its JavaScript and CSS are about 1.2 MB raw, against 16.5 MB of committed Unity build files and 58.6 MB once unpacked, and the WebAssembly module alone is 45.4 MB. It is also easier to rebuild and check without a licensed editor, which matters when coding agents make and verify changes. Unity is still the better tool for rich rendering, very large scenes or VR walkthroughs; for one house with temperature labels and a comparison chart, the web stack is enough.

*Open visual follow-ups.* The merged viewer still needs polish: the thermostat focus view needs better camera framing and a readable display on the thermostat face, the Imperial (°F) view should be captured from the overview, and the floating temperature labels should have a uniform size, because perspective makes the far labels much smaller than the zone label.

*Design credit.* The viewer borrows design ideas from Justin Scott's `kelva-bms` (https://github.com/jscott3201/kelva-bms, licensed MIT OR Apache-2.0): clean, minimal page chrome, labels that show only real live readings, and click-to-focus navigation that fades the building shell. Its workspace plans React Three Fiber 9 for 3D equipment views. The project was inspected on December 23, 2026 at `development` commit `47dff62`. It is early alpha and pre-release: there is no release yet, it reads one simulated BACnet/IP device, runs one fault rule, accepts commands only from its own machine, has no sign-in and no history reads yet, and its first real-building run is planned for `v0.12`. No `kelva-bms` source or assets are copied into this course.

*Outlook: one functional-testing app on two backends.* A planned Lesson 15 notebook will sketch one functional-testing runner with a thin adapter for each backend. Normal Framework, as used by `normalframework/nf-hvac-functional-test`, hosts an installed app with scheduled and on-request hooks, a hosted static page and a historian. `kelva-bms` is built for outside apps that call its `/api/v0` API as clients, so the same test would run there as an external client. The notebook would compare the two honestly, including today's gaps on the `kelva-bms` side.

= Lesson 10: Normal Framework IoT application and the split-host bench

== From Flask to Normal Framework

Lesson 10 removes Flask. Normal Framework serves the default React Three Fiber twin from the app's static folder at
`/api/v1/apps/static/boptest-twin/` (`static/index.html`) and keeps the Unity WebGL twin at `static/unity/`. An NF Node.js hook owns the BOPTEST session, applies the CDL supervisor and
writes NF virtual points (`bop_zone_temp_c`, `bop_hp_power_w`, `bop_cdl_heating`, ...). An in-page bridge script
answers Unity's `api/live` request from those points, so the browser talks only to the NF API. The bridge needs no
service worker, so the viewer works over plain HTTP on the Pi's LAN address, with no reverse proxy, HTTPS front end
or SSH tunnel. Unity loads its framework file with a `<script>` tag, which does not pass through `fetch`, so the
package ships that file uncompressed (`Build/webgl.framework.js`). The larger `webgl.wasm.gz` and `webgl.data.gz`
files stay compressed, and the bridge decompresses them in the page. Missing data is shown as
missing, with the age of the last good sample, and never as 0 °C or 0 W. A stopped, paused or stale session is labeled as such.

Two details came out only on the real server. First, the Normal Framework runs API does not return a hook's return value, so
the hook writes its answer to the run log and the page reads it from there. Second, this Unity build refuses plain HTTP
addresses other than localhost. The package therefore gives Unity an HTTPS name for its own files, and the bridge turns each request
back into plain HTTP. This adds no encryption, so it belongs on a trusted local network. The house on screen is the Lesson 1
model and is there for display only; the numbers come from BOPTEST.

The Lesson 10 page uses the same overlay as Lesson 9. When the page is opened with the name of a bench zone
temperature point, it reads that point from Normal Framework every 10 s and shows the live bench sensor next to the
BOPTEST twin, with the bench minus twin difference in kelvin. The point name is chosen in the page address and is not
stored in the repository; a point with no new timestamp for 5 minutes is marked stale.

On December 23, 2026 this bench readout ran on the live Normal Framework on BOSSPI, with the `boptest-twin` app built
from `main` at `794b253`, in CDL mode with a 21 °C heating setpoint. The bench point `STAT ZN-T` is read from its
`default` layer in °F and converted to °C. The cycle started at 2:32:37 PM CT (`bop_seq = 1`): twin 21.345 °C,
`STAT ZN-T` 69.206 °F (20.670 °C), bench minus twin -0.675 K. By `bop_seq = 4` at 2:36:06 PM CT the twin was at
21.191 °C and `STAT ZN-T` at 69.081 °F (20.601 °C), a difference of -0.590 K. The cycle was stopped cleanly at
2:37:44 PM CT (`bop_running = 0`), and at 2:40 PM CT `STAT ZN-T` read 69.090 °F (20.606 °C). At 2:40:55 PM CT the Pi
had 148 MB of memory available, above the 120 MB safety threshold and up from 110 MB before `nf-nf-1` was restarted;
swap was 314 of 904 MB, `vcgencmd get_throttled` returned `0x80000`, and the containers used 468.9 of 576 MiB
(`nf-nf-1`) and 17.27 of 128 MiB (`nf-redis-1`). One gap remains: no live screenshot of the Unity page on the Pi was
saved, because headless Chrome timed out on the Unity WebGL page.

== One session, one owner

The hook runs one action at a time and has one owner per session. A status request only reads. If NF points cannot be
written after an advance, the next action repeats the write and not the advance. If BOPTEST does not answer an advance,
nobody knows whether the model moved, so the hook refuses to step until the session is stopped and started again. The
session id is kept until BOPTEST confirms the stop. Every interval records the input temperature, the earlier memory,
the applied call, the payload that was sent, the result and the next decision.

== A versioned case profile

Point names, units, limits, step length, scenarios and setpoints are in one versioned file, not in the control code.
Before the first advance the hook compares the profile with the inputs and measurements that BOPTEST offers, and stops
if a point is missing or a unit or limit does not fit. NF points are bound by site, equipment and UUID, because a
display name can exist twice. A second profile with other names and a 600 s step runs in the tests, against a test
double. That shows the code is not tied to one case; it is not a second building result.

== Audit of normalframework/boptest-sdk

The SDK repository is not an installable package; it pins BOPTEST v0.9.0, provides a local bench, a BACnet/IP bridge
and a documented client contract. Its architecture keeps upstream BOPTEST REST as the session owner. It supports
linux/amd64 only, which is why a 1 GB Raspberry Pi should not run BOPTEST. Its bench publishes the API on localhost
only, and one worker runs one test at a time. The Lesson 10 hook follows the contract: asynchronous selection,
bounded waits, one advance at a time, model-time checks, and explicit release with `_activate = 0`.

== Split-host bench

BOPTEST needs an x86 computer and more memory than the Raspberry Pi has, so the two are on different machines. The
Windows computer runs the BOPTEST containers. BOSSPI runs Normal Framework, the hook and the viewer, and reaches BOPTEST
over one firewall rule for the local subnet. Lesson 10 does not write to the BACnet field controller.

#table(
  columns: (1fr, 1.4fr, 1.2fr),
  [*Browser* $arrow.l.r$ *Normal Framework on BOSSPI*], [*Normal Framework hook* $arrow.l.r$ *BOPTEST*], [*Where the physics runs*],
  [Browser twin (React Three Fiber by default, Unity legacy) and control bar, over plain HTTP `:8090`: no reverse proxy, no service worker, no SSH tunnel],
  [`boptest-twin` hook calls the BOPTEST REST API on `:5000`],
  [BOPTEST 0.9.0 Docker stack (web API, FMU worker, Redis, MinIO) on the desktop or WSL2, never on the Pi],
)

The `boptest-twin` app runs on the real Normal Framework of the 1 GB BOSSPI, next to the existing `cdl-fpt-demo` app and without a
reverse proxy. On December 23, 2026 a headless Chrome browser on the Windows computer opened the page from the Pi. Unity
loaded the house geometry and showed live BOPTEST samples that had passed through Normal Framework, and starting, playing and stopping the session
worked. Memory is tight: mostly 120 to 180 MB were available, and 105 MB at the lowest, just after a browser loaded the
viewer. That is enough for one viewer on a test bench and not for much more.

#figure(
  image("../labs/tutorial10/images/boptest_twin_live.jpg", width: 92%),
  caption: [The Lesson 10 page served by BOSSPI over plain HTTP, with live samples from BOPTEST. The panel inside the viewer still says EnergyPlus, a label left from Lesson 5; the line under the control bar gives the true source.],
)

#figure(
  image("../labs/tutorial10/images/bench_architecture.svg", width: 100%),
  caption: [Lesson 10 bench topology: Windows BOPTEST host, LAN firewall, BOSSPI Normal Framework, BACnet JCI FEC and the engineer's browser.],
)

```powershell
# Windows PC: publish BOPTEST on the LAN, allow only the local subnet
$env:BOPTEST_BIND = "0.0.0.0"
docker compose up -d --build
New-NetFirewallRule -DisplayName "BOPTEST REST 5000 from LAN" `
  -Direction Inbound -Protocol TCP -LocalPort 5000 `
  -RemoteAddress LocalSubnet -Profile Private -Action Allow

# WSL2 without mirrored networking (use the WSL IP from: wsl hostname -I):
# netsh interface portproxy add v4tov4 listenport=5000 `
#   listenaddress=0.0.0.0 connectaddress=<WSL_IP> connectport=5000

# Deploy the NF app to BOSSPI and run the FPT
$env:NF_URL = "http://<bosspi>:8090"
python labs/tutorial10/deploy_nf.py
python labs/tutorial10/fpt.py --boptest http://<WINDOWS_LAN_IP>:5000
```

== Functional performance test

`fpt.py` calls only the NF API. It runs three sessions from the same start: CDL for 6 h, a 16 °C setback for 6 h followed by
a release for 6 h, and the native controller for 12 h. A check can pass, fail or be inconclusive, and one inconclusive
check keeps the whole test from passing.

#table(
  columns: (auto, 1fr, 1.2fr),
  table.header([*Check*], [*Question*], [*Evidence*]),
  [1, 1b], [Did all runs start from the same state?], [scenario, model time, step and every first measurement],
  [2], [Was every call and payload right?], [replay of each 15 min interval through the Python port],
  [3], [Does the setpoint matter?], [CDL run more than 1 K warmer than the setback run],
  [4a, 4b], [Was the override released?], [activation 0 sent and returned; overwrite block output equals the native run],
  [4c], [Did the plant recover?], [floor heat returns and the gap to the native run at least halves],
  [5], [Do NF points match the sample?], [separate read of UUID, value, quality and sample time],
  [6, 7], [Are the KPIs finite and all sessions stopped?], [NaN, infinity and true/false values fail; stop is confirmed],
)

On December 23, 2026 the test ran against the real Normal Framework on BOSSPI, with the real Docker BOPTEST service as the
plant. It took 58 s and 10 of 10 checks passed. After 6 h the CDL zone
was at 21.11 °C and the setback zone at 19.05 °C. After the release, the overwrite block output was 20.50 °C in both runs.
The gap to the native run went from 2.14 K below to 0.50 K above in 6 h, and mean floor heat rose from 0 W to 8.6 kW.
The 1 K limit belongs to this scenario and is not a general acceptance value.

The runner stores the evidence with the result: `skipped`, `mocked`, `docker` or `live_nf`. Only a missing `NF_URL`
counts as skipped; a refused login or an unreachable server is a failure. The BOSSPI run is stored as
`live_nf` in `labs/tutorial10/evidence/fpt_live_nf_2026-12-23.json`. The plant was a simulation and no equipment was commanded.

= Lesson 11: The points a twin can read and write

== Finding points without writing equations <points>

A controls technician meets a new site by asking for the points list. EnergyPlus can answer the same question. You do
not write a heat balance: EnergyPlus already solves it. The Python API returns the list of everything the
loaded model exposes, `get_actuator_handle` finds a point by component, control type and name, `set_actuator_value`
writes it, and `get_variable_value` reads a sensor.

`labs/tutorial11/inventory.py` does this for six example buildings that come with EnergyPlus 26.1.0 and writes the
result to *`labs/tutorial11/POINTS_LIST.md`*.

#figure(
  table(
    columns: (1.5fr, 1.75fr, auto, auto, auto, auto, auto),
    align: (left, left, right, right, right, right, right),
    table.header([*System*], [*Example file*], [*HVAC writable*], [*Schedules*], [*Node setpoints*], [*Output variables*], [*Meters*]),
    [Heat pump, single speed], text(7.6pt)[`HeatPump`], [14], [14], [198], [139], [81],
    [Heat pump, multispeed], text(7.6pt)[`MultiSpeedHeatPump`], [13], [14], [207], [144], [76],
    [Packaged rooftop units (5)], text(7.6pt)[`RefBldgSmallOffice`#linebreak()`New2004_Chicago`], [61], [22], [774], [464], [179],
    [VAV AHU with reheat, boiler, air-cooled chiller], text(7.6pt)[`5ZoneAirCooled`], [71], [22], [765], [391], [118],
    [Large office: 4 air loops, boiler, 2 chillers, tower], text(7.6pt)[`RefBldgLargeOffice`#linebreak()`New2004_Chicago`], [186], [26], [2151], [1117], [316],
    [Cooling tower and condenser pump], text(7.6pt)[`CoolingTower_`#linebreak()`VariableSpeed`], [90], [22], [873], [444], [138],
  ),
  caption: [What the API reports for six stock systems. Building, weather and surface actuators (195 to 1008 per model) are not shown.],
) <inventory>

#figure(
  table(
    columns: (auto, 1.45fr, 1.35fr, 1.2fr),
    align: left,
    table.header([*Equipment*], [*Write (count in the example)*], [*Read*], [*Notes*]),
    [Zone], [Heating and cooling setpoint (5 + 5 in `5ZoneAirCooled`)], [Zone mean air temperature], [In every example],
    [VAV box with reheat], [Coil on/off supervision (7 heating coils, 5 of them in boxes); node flow limits and schedules, see the next section], [Leaving air temperature and flow at the zone inlet node; coil heating rate; damper position], [No damper or valve position actuator in the list],
    [Air handler], [Fan mass flow, pressure rise and efficiency; outdoor air mass flow; availability (1 each)], [Supply air temperature and flow; fan power; outdoor air flow; coil rates], [Supply air setpoint is a schedule here],
    [Boiler plant], [Boiler on/off supervision (1); pump flow and pressure rise; loop on/off; hot-water temperature schedule], [Boiler heating rate; pump power; loop node temperatures], [No firing-rate actuator in the list],
    [Chiller plant], [Chiller on/off supervision (1, or 2 in the large office); pump flow; chilled-water temperature schedule], [Chiller power; evaporator leaving temperature], [],
    [Cooling tower], [Tower on/off supervision (2); condenser pump flow and pressure rise], [Tower fan power; pump flow and power], [Tower example],
    [Heat pump], [Compressor speed (multispeed only); sensible and moisture load request (single speed only); terminal air mass flow (3)], [Heating and cooling coil rates; fan power], [Frost multipliers are also writable],
    [Rooftop unit], [Fan mass flow and pressure rise (5 each); outdoor air (5); terminal air mass flow (5)], [Heating and cooling coil rates; fan power], [Small office: DX cooling, gas heat],
  ),
  caption: [Representative points by equipment. The generated file has every row with its exact name.],
) <equipment-points>

Most handles are not HVAC controls. Node setpoints outnumber HVAC points in every model, and a node setpoint drives equipment only
when a controller uses that node. A written value is also only a request: the chilled-water pump in the tower example
reads back 5 kg/s, but its maximum is 1.38 kg/s and that is what flows. The script therefore tests one actuator per system
against a run without the write and answers six separate questions: discovered, handle found, command echoed, response
seen, target reached and recovery seen. All six probes are valid. The two fan pressure probes have no reported tracking, and
the large-office heating pump had not recovered four hours after release.

== One matrix per system <matrices>

The points list is also split into six pages, one per system type. Each page is a readable versus writable matrix: the
BAS point, the Python API call, the EnergyPlus variable, meter, component type and control type, the key, the units and
a note on safe writes. Every row was checked against real EnergyPlus 26.1.0 output from the example files named on the
page.

#figure(
  table(
    columns: (1.6fr, 1.1fr, auto, auto, 2.2fr),
    align: (left, left, right, right, left),
    table.header([*System*], [*Page*], [*Readable*], [*Writable*], [*Example files*]),
    [VAV box with hot-water reheat], text(7.6pt)[`vav_box.md`], [24], [12], [`5ZoneAirCooled`, `RefBldgLargeOfficeNew2004_Chicago`],
    [Air handling unit], text(7.6pt)[`ahu.md`], [32], [16], [`5ZoneAirCooled`, `5ZoneReturnFan`, `RefBldgLargeOfficeNew2004_Chicago`],
    [Central plant: loops, pumps, boiler], text(7.6pt)[`central_plant.md`], [32], [15], [`5ZoneAirCooled`, `RefBldgLargeOfficeNew2004_Chicago`, `5ZoneVAV-Pri-SecLoop`],
    [Chiller, air- and water-cooled], text(7.6pt)[`chiller.md`], [25], [12], [`5ZoneAirCooled`, `AirCooledElectricChiller`, `RefBldgLargeOfficeNew2004_Chicago`, `5ZoneVAV-Pri-SecLoop`],
    [Cooling tower], text(7.6pt)[`cooling_tower.md`], [25], [11], [`RefBldgLargeOfficeNew2004_Chicago`, `CoolingTower_VariableSpeed`, `CoolingTower_TwoSpeed`, `CoolingTower_FluidBypass`],
    [Heat pumps and rooftop units], text(7.6pt)[`heat_pump.md`], [17], [12], [`HeatPump`, `MultiSpeedHeatPump`, `RefBldgSmallOfficeNew2004_Chicago`],
    [*All six pages*], [], [*155*], [*78*], [],
  ),
  caption: [Rows on the six per-system pages in `labs/tutorial11/`. The counts are matrix rows, not every point in a model.],
) <system-matrices>

Checking the rows against the live API turned up three details that a script has to respect:

- The EnergyPlus 26.1 Python API has no `get_sensor_value`. A "sensor" is an output variable (`get_variable_value`), an
  internal variable or a meter.
- `get_variable_handle` returns -1 unless the output variable was requested with `request_variable` before
  `run_energyplus`.
- Some familiar BAS points have no direct actuator. The VAV damper and reheat valve are driven through inlet flow
  limits instead, and a cooling tower fan offers only on/off supervision.

== One VAV reheat box, driven from its boundaries <vav>

Now the twin question on one piece of equipment. A VAV box receives air from the air handler and hot water from the
plant. Take these four conditions from the real BAS, put them into the simulated box, and compare the
temperatures that come out.

#figure(
  {
    set text(size: 9pt)
    set par(justify: false)
    let cell(title, body, fill) = block(width: 100%, height: 3.5cm, fill: fill, inset: 8pt, radius: 4pt, stroke: 0.6pt + rgb("#94a3b8"), align(left)[*#title* \ #v(1pt) #body])
    grid(
      columns: (1.25fr, auto, 1fr, auto, 1.05fr, auto, 1.15fr), align: horizon, gutter: 5pt,
      cell("Real BMS values in", [Supply air temperature \ Airflow \ Reheat valve position \ Hot-water temperature], rgb("#eff6ff")),
      text(14pt, sym.arrow.r),
      cell("Simulated box", [EnergyPlus or BOPTEST solves coil and zone], rgb("#f1f5f9")),
      text(14pt, sym.arrow.r),
      cell("Simulated values out", [Leaving air temperature \ Zone temperature], rgb("#eff6ff")),
      text(14pt, sym.minus),
      cell("Real sensors", [Same two points \ #v(2pt) *Difference = residual*], rgb("#fef3c7")),
    )
  },
  caption: [The boundary-driven twin of one VAV reheat box.],
)

*Can it be done? Yes, in both simulators, with limits.* @vav-feasible gives the answer point by point.

#figure(
  {
  show raw: set text(size: 7.6pt)
  table(
    columns: (0.95fr, 1.15fr, 1.5fr, 1.5fr),
    align: left,
    table.header([*Point*], [*EnergyPlus* \ `5ZoneAirCooled`], [*BOPTEST* \ `multizone_office_simple_air`], [*BOPTEST* \ `multizone_office_complex_air`]),
    [Set supply air temperature], [Yes, by schedule, for the whole air handler], [Yes: \ `hvac_oveAhu_TSupSet_u`], [Yes, per floor: \ `floor1_TSupAirSet_u`],
    [Set airflow into the box], [Yes: minimum and maximum available flow at the box inlet node], [Indirectly, through the damper: \ `hvac_oveZonActSou_yDam_u`], [Indirectly, through the damper: \ `..._yDam_u`],
    [Set the reheat valve], [As a water flow in kg/s and not as a position], [Yes: \ `hvac_oveZonActSou_yReaHea_u`], [Yes: \ `..._yReaHea_u`],
    [Set hot-water temperature], [Yes, by schedule, for the whole plant], [*No.* Fixed at 45 °C in the model], [Yes, for the whole plant: \ `oveHotWatSys_TWSet_u`],
    [Read leaving air], [Yes: node `SPACE1-1 IN NODE`], [Yes: \ `hvac_reaZonSou_TSup_y`], [Yes: \ `floor1_reaZonSou_TSup_y`],
    [Read zone temperature], [Yes: zone mean air temperature], [Yes: \ `hvac_reaZonSou_TZon_y`], [Yes: \ `floor1_reaZonSou_TZon_y`],
    [Not available], [Damper and valve actuators], [Water flow and temperature at the box], [Water flow and temperature at the box],
  )
  },
  caption: [Feasibility for a south or perimeter zone. In the last column, `...` stands for `floor1_fivZonVAV_vAV2_oveZonLoc`.],
) <vav-feasible>

EnergyPlus needs one detail that is easy to miss. The two flows must be written at the calling point
`callback_inside_system_iteration_loop`. Written earlier in the time step, they are overwritten by the box model and nothing
happens.

`labs/tutorial11/vav_reheat.py` runs the experiment. Every case starts from the same state, holds its commands for one hour
and changes one command against the base case.

#figure(
  table(
    columns: (1.4fr, auto, auto, auto, auto, auto, auto),
    align: (left, right, right, right, right, right, right),
    table.header([*Case*], [*Supply air °C*], [*Airflow*], [*Valve or water flow*], [*Hot water °C*], [*Leaving air °C*], [*Zone °C*]),
    table.cell(colspan: 7, fill: rgb("#f1f5f9"))[*EnergyPlus `5ZoneAirCooled`, SPACE1-1* (air and water flow in kg/s)],
    [Base], [18.0], [0.150], [0.020], [60.0], [*28.1*], [18.7],
    [Warmer supply air], [21.5], [0.150], [0.020], [60.0], [*30.8*], [19.1],
    [More airflow], [18.0], [0.250], [0.020], [60.0], [*24.7*], [18.7],
    [More water flow], [18.0], [0.150], [0.040], [60.0], [*33.2*], [19.5],
    [Hotter water], [18.0], [0.150], [0.020], [80.0], [*33.9*], [19.7],
    table.cell(colspan: 7, fill: rgb("#f1f5f9"))[*BOPTEST `multizone_office_simple_air`, south zone* (airflow in m³/s, valve 0 to 1)],
    [Base], [13.8], [0.476], [0.50], [45.0], [*24.5*], [20.0],
    [Warmer supply air], [18.1], [0.476], [0.50], [45.0], [*27.4*], [20.5],
    [More airflow], [14.3], [0.764], [0.50], [45.0], [*21.7*], [19.6],
    [Valve open], [13.7], [0.476], [1.00], [45.0], [*33.9*], [21.2],
    table.cell(colspan: 7, fill: rgb("#f1f5f9"))[*BOPTEST `multizone_office_complex_air`, floor 1 south zone* (airflow in m³/s, valve 0 to 1)],
    [Base], [14.6], [2.460], [0.50], [60.0], [*24.6*], [22.1],
    [Warmer supply air], [17.4], [2.460], [0.50], [60.0], [*26.7*], [23.2],
    [More airflow], [14.6], [7.883], [0.50], [60.0], [*17.8*], [18.1],
    [Valve open], [14.6], [2.460], [1.00], [60.0], [*50.9*], [34.3],
    [Hotter water], [14.6], [2.460], [0.50], [80.0], [*28.9*], [24.2],
  ),
  caption: [Simulated VAV reheat box after one hour. The three buildings differ in size and are not meant to agree with each other.],
) <vav-results>

The command for warmer supply air was +4 K; the EnergyPlus supply air reached +3.5 K within the hour. The 34.3 °C zone in the last
building occurs because holding the valve open bypasses the zone temperature loop, which would have closed it.

Every available command moved the leaving air in the direction that physics expects. That shows the experiment can be run. It
does not show that any of these boxes resembles a real one.

== The bench: from BMS point to residual <bench>

The next step uses a real box with its trend log. @bench-map is the point map. Zone temperature also depends on sun, people,
neighboring rooms and weather, so the coil is calibrated first, on leaving air alone.

#figure(
  table(
    columns: (1.05fr, 1.35fr, 1.35fr, 1.35fr),
    align: left,
    table.header([*Real BMS point*], [*EnergyPlus*], [*BOPTEST complex case*], [*Use*]),
    [AHU supply air temperature, better at the box inlet], [Supply air temperature schedule], [`floor1_TSupAirSet_u`], [Boundary. Check `floor1_reaAHU_TSup_y`],
    [Box airflow], [Flow limits at `SPACE1-1 ATU IN NODE`, volume converted to mass flow], [Adjust `..._yDam_u` until `floor1_reaZonSou_V_flow_y` matches], [Boundary],
    [Reheat valve position], [Water flow at `SPACE1-1 ZONE COIL WATER IN NODE`, from a valve curve], [`..._yReaHea_u`], [Boundary. Fit the valve curve],
    [Entering hot-water temperature], [`HW LOOP TEMP SCHEDULE`], [`oveHotWatSys_TWSet_u`], [Boundary. Check `reaHotWatSys_THWSup_y`],
    [Leaving air temperature], [`SPACE1-1 IN NODE`], [`floor1_reaZonSou_TSup_y`], [*Residual 1.* Fit coil capacity],
    [Zone temperature], [`SPACE1-1` zone mean air temperature], [`floor1_reaZonSou_TZon_y`], [*Residual 2.* Fit loads and losses after residual 1],
  ),
  caption: [Bench point map. The EnergyPlus column applies to any IDF of this type; coil size can be changed only there or in your own Modelica model.],
) <bench-map>

#block(sticky: true)[The order of work is:]

+ *Zero check.* Close the valve with the fan running and wait. Leaving air should equal entering air, apart from duct and sensor
  effects.
+ *Steps.* Hold valve positions of 0, 25, 50, 75 and 100% at constant airflow until the leaving air is steady, then repeat at a second
  airflow. Record all six points with one clock.
+ *Fit.* Put the four boundaries into the twin. Fit the coil capacity and valve curve on some of the steps.
+ *Judge.* Test on the steps that were not used. Report mean error and RMSE for leaving air first, and then for zone temperature.

The heat added to the air is $dot(Q) = dot(m)_"air" thin c_p thin (T_"leaving" - T_"entering")$. If a portable meter gives the water flow and
return temperature, the water side must give the same heat. That is the best test of whether the airflow reading is right.
Commands on a real box need site approval, limits, an abort and a verified release, as in Lesson 12.

== What the residual can tell you <residuals>

An idealized model has clean valves, perfect sensors and no leaks. That is why the difference is useful: it holds what the
model leaves out. The pattern matters more than the size.

#figure(
  table(
    columns: (1.35fr, 1.3fr, 1.45fr),
    align: left,
    table.header([*Pattern (real minus twin)*], [*Possible causes*], [*Next check*]),
    [Leaving air warm with the valve closed], [Valve leaks; duct heat gain; sensor offset], [Isolate the hot water. If the difference stays, suspect a sensor or the duct and not the valve],
    [Same offset in every step], [Leaving or entering air sensor error], [Compare both with one reference thermometer],
    [Leaving air low, more so with an open valve], [Low water flow, air in the coil, fouling, water balancing], [Measure water flow and return temperature],
    [Leaving air wrong, and the error changes with airflow], [Airflow station error; air balancing], [Measure airflow with a hood; compare air-side and water-side heat],
    [Good at 0% and 100%, wrong between], [Valve curve, authority or linkage; position is a command and not feedback], [Step the valve and watch its real position],
    [Different when opening than when closing], [Sticking valve or slack linkage], [Repeat the steps in both directions],
    [Leaving air good, zone temperature wrong], [Loads, solar gain, infiltration, neighboring rooms, duct leakage after the sensor, sensor location], [Look at nights and empty hours; check the zone sensor],
    [Wrong only while things change], [Clock error; missing thermal mass; actuator travel time], [Align clocks; judge steady periods only],
  ),
  caption: [Reading the residuals of a VAV reheat box. A pattern is a reason to look and not a diagnosis.],
) <residual-table>

The simulated steps give a feeling for the size. In the EnergyPlus box, water that is 20 K hotter raises the leaving air by
5.8 K, so a hot-water temperature that is wrong by 3 K looks like a leaving air error of about 0.9 K. The airflow case lowers it by 3.4 K. Several causes can
give the same single number, which is why the bench uses several steps and measures the boundaries first.

= Lesson 12: Offline field-comparison pilot

== The data

A trend log and a twin differ. The cause can be the controls, a sensor, the clock or the equipment. Lesson 12 shows how
far a log can separate these. *The log is synthetic.* It is a four-day run of the public BOPTEST heat-pump house with a
stand-in BAS thermostat, two operator overrides, sensor noise, a room sensor offset and a heat meter that reads low. It
contains no building or client data. Names are generic and time counts from the start of the log. Log and twin use the same
plant model, so a close match tests the method and says nothing about how well the twin would match a real house.

== Two replays

In the _control replay_ the compiled CDL FMU gets the logged room temperature. The generated JavaScript and the Python port
give the same calls as the FMU in all 384 intervals. The BAS differs in 129 of the 356 intervals without an override, because it
runs a $plus.minus 0.3$ K band instead of $plus.minus 0.5$ K. The logged temperature is itself a result of the BAS calls,
so this shows different decisions and not saved energy.

In the _plant replay_ the BOPTEST twin gets the setpoint that was in effect, overrides included, with the same weather.
If a twin cannot take the logged command, the result is marked supervisory only.

#figure(
  image("../labs/tutorial12/images/field_replay.png", width: 92%),
  caption: [Lesson 12: synthetic log and BOPTEST twin with the same setpoints. The bottom panel shows which 4 h windows can be judged, as logged and with each known fault.],
)

== Judge the data first

Each 4 h window must have all values, matching clocks and weather, and a heat meter that agrees within 10% with
$ dot(Q) = dot(m) thin c_p thin (T_"supply" - T_"return") $
at steady flow. The first 12 h are left out, because the log does not say how much heat the floor held at the start. Of the
24 windows, 18 are valid, 3 have too little steady flow to check and 3 are invalid.

#table(
  columns: (auto, auto, auto, auto, 1fr),
  align: (left, right, right, right, left),
  table.header([*Case*], [*Valid*], [*No load*], [*Invalid*], [*Result*]),
  [As logged], [18], [3], [3], [usable],
  [Clock 30 min late], [0], [0], [24], [not usable: measurements and commands do not line up],
  [Flow missing for 6 h], [16], [3], [5], [usable without the two windows that have the gap],
  [Supply sensor +1 K after hour 48], [7], [3], [14], [not usable: meter and flow balance disagree],
)

In the held-out period the log shows 205.2 kWh of heat against 213.5 kWh in the twin (-3.9%), and 73.2 kWh of compressor
electricity against 73.1 kWh. A room temperature offset and a heat gain are fitted on hours 12 to 48 and tested on hours
48 to 96. They come out at -0.15 K and 0.974; the errors put into the log were -0.15 K and 0.96. The room temperature error
on the held-out days falls from 0.159 K to 0.028 K, the heat error from 272 W to 178 W. The correction is only proposed for
review, the prior is kept, and it does not say whether a sensor, the meter or the equipment is the cause.

== Capacity: inconclusive

The log has two hours in a row at full compressor speed. It has no calibrated heat meter, no defrost or lockout status and
no rated conditions. The report lists these and gives no capacity verdict.

== Field work is separate

The replay reads files and has no connection to a BAS. A live test needs written site authorization, named equipment,
interlocks, commands that expire, a manual abort and a verified release. Lost communication, restarts and a second
operator have been tested on simulators only. No setpoint is written and no loop is retuned because of a residual.

= Lesson 14: A generic Postgres digital-twin API (design note)

Lesson 14 is a blueprint, not a running service. Earlier lessons drive one simulator at a time. This lesson asks
whether one twin API can be wired to any engine, and answers yes if the API and the database know nothing about the
engine. Postgres is the durable system of record, and each engine or data source sits behind a small worker adapter.
`engine` and `engine_version` are plain labels that route a job to a worker that offers the same pair.

The folder has three parts. `schema.sql` is Postgres DDL for assets, models, point schemas, runs, a job queue with
leases, idempotency keys, overrides, time series and events, plus a `residuals` view that pairs engine values with
measured ones. `openapi.yaml` is an OpenAPI 3.1 description of the HTTP API. `adapter_contract.py` is a runnable
standard-library contract with a small example adapter. Six example adapters show the range: EnergyPlus, BOPTEST,
Modelica/FMU, CDL/pybog, CSV/Parquet replay and a live BAS or Normal Framework connector. No API server or worker is
shipped, and no benchmark numbers are claimed.

The schema was applied to PostgreSQL 17 and exercised there: a second open job for the same run is rejected, a worker
claims a job with `FOR UPDATE SKIP LOCKED`, a heartbeat from the wrong worker is refused, and a job whose lease expired
is queued again.

= Conclusions and outlook

*The goal is a building twin that has earned its trust.* That means a physics model dialed in to fuel use, then to meters,
then to BAS sensors, with the leftover differences explained. The course now has the parts. EnergyPlus and
BOPTEST supply the physics, CDL supplies control logic that stays the same across platforms, the points
list shows what can be read and written, and the replay shows when data is good enough to judge.

*The choice of simulator depends on the job.* BOPTEST 0.9.0 has twelve fixed cases, two of them with an air handler, VAV boxes
and hot-water reheat. They are good for testing controls and methods. A twin of a particular building needs its own
model, and running an existing IDF through the EnergyPlus Python API is the most direct way.

*The VAV experiment is feasible.* Supply air temperature, airflow, reheat and hot-water temperature can be imposed on a
simulated box and the leaving air and zone temperatures respond. The limits are known: airflow through a damper
in BOPTEST, water flow in place of valve position in EnergyPlus, and hot-water temperature set for a whole plant.

*Toward automated functional performance testing.* Point discovery, a twin driven from measured boundaries and an automated test
form one loop: find the points, step the equipment, run the same step in the twin, and sort the
residual into pass, fail or inconclusive with a suggested check. This is a preliminary proof of concept for AFPT and for
model-based commissioning and retro-commissioning. It still needs a person to approve commands and to confirm the cause. Three results would
make it more than a concept:

+ one real VAV box, stepped with approval and compared with the twin on steps that were not used for fitting;
+ known faults, such as a leaking valve or an offset sensor, found at a measured rate with false alarms counted;
+ a building model that matches bills, meters and sensors at the same time.

Also open is an authorized log with a calibrated heat meter. The functional performance test on BOSSPI with a real Normal Framework passed 10 of 10 checks on December 23, 2026.
The habit behind all of it stays the same. A readback is not a response, a yearly match is not a monthly match, and a
twin that disagrees with a log is not proof of bad equipment. When the data cannot decide, the tests say inconclusive.

= References

+ ASHRAE Standard 231P, _Control Description Language (CDL)_. https://data.ashrae.org/standard231/
+ ASHRAE Guideline 14, _Measurement of Energy, Demand, and Water Savings_.
+ IBPSA Project 1 BOPTEST, release v0.9.0: test cases, `parsing/parser.py` and release notes. https://github.com/ibpsa/project1-boptest/tree/v0.9.0
+ Spawn of EnergyPlus and the `EnergyPlus_24_2_0` user guide, Modelica Buildings Library. Lawrence Berkeley National Laboratory. https://simulationresearch.lbl.gov/modelica/
+ EnergyPlus 26.1.0, Python API and example files. https://energyplus.net
+ Alfalfa. https://github.com/NatLabRockies/alfalfa
+ JModelica.org, notice of December 18, 2019 on the end of its open-source distribution. https://jmodelica.org
+ Normal Framework boptest-sdk. https://github.com/normalframework/boptest-sdk
+ pybog, Niagara `.bog` generation. https://github.com/bbartling/pybog
+ Modelica Buildings Library, CDL package. Lawrence Berkeley National Laboratory.
+ Modelica Association, Functional Mock-up Interface (FMI).
