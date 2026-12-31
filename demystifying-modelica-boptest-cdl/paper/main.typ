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
#show figure.where(kind: table): set block(breakable: true)
#show table.cell: set block(breakable: false)
#show figure.caption: it => text(size: 9pt, it)
#set table(stroke: 0.4pt + rgb("#94a3b8"), inset: 5pt)
#show table: set text(size: 9pt)
#show table: set par(justify: false)

#let codefile(path, lang: "python") = raw(read("../" + path), lang: lang, block: true)

// ---------- Title block ----------
#align(center)[
  #v(0.3cm)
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
  A building digital twin is a physics simulation dialed in to a real building: its fuel use, its meters and its building
  automation system (BAS) sensors. This paper follows an open course that builds the parts with mostly open tools. EnergyPlus and
  IBPSA BOPTEST supply the physics. A thermostat written in the ASHRAE Standard 231 Control Description Language (CDL) runs as
  a Functional Mock-up Unit (FMU) and is translated for Niagara and Normal Framework. The paper lists the points that EnergyPlus
  lets a script write and read, states what BOPTEST and Alfalfa cannot do, and drives one VAV reheat box from its boundaries in
  both simulators. On a test bench, a setpoint changed in the browser twin makes the CDL thermostat call for heat, and
  a relay on a real BACnet controller closes within about 6 s. The aim is automated functional performance testing (AFPT) and
  model-based commissioning; this is a preliminary proof of concept. No real building has been calibrated, the field log
  is synthetic, and no building equipment was commanded.
  ]
  #v(0.2cm)
  *Keywords:* digital twin, calibration, EnergyPlus, BOPTEST, Modelica, Spawn of EnergyPlus, CDL, ASHRAE 231P, FMU, Alfalfa, BACnet, BAS points, VAV reheat, automated functional performance testing, commissioning.
]

#v(0.4cm)
#block[#set text(size: 9.5pt); #set par(leading: 0.5em); #outline(title: [Contents], depth: 1, indent: 1em)]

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
    [Live Normal Framework], [Lesson 10 on a real Normal Framework server on a Raspberry Pi, with Docker BOPTEST as the plant (December 23, 2026)], [Field equipment. The plant is still a simulation. The only physical outputs commanded were two relays on a test bench],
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
  image("../labs/tutorial02/images/thermostat_open_loop.png", width: 66%),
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
Flask server at `/api/live`, which relays the newest timestep. Lessons 9 and 10 now use a lighter web viewer and keep this one as an alternative (#link(<viewers>)[Lesson 9]).

#figure(
  grid(columns: (1fr, 1fr), gutter: 8pt,
    image("../labs/tutorial05/images/unity_dashboard.png"),
    image("../labs/tutorial05/images/cold_january_inside_surfaces.png")),
  caption: [Lesson 5: the Unity dashboard and cold-January interior surface temperatures.],
)

= Lessons 6 and 7: Read the generated code, then scale it

Lesson 6 lines up the CDL source with the Lesson 4 output, port by port. Lesson 7 gives each room its own FMU instance:
two rooms at the same 21 °C can need different actions if one just warmed up and the other just cooled down. The
instances keep separate histories.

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

#figure(
  grid(columns: (38%, 38%), gutter: 8pt,
    image("../labs/tutorial08/images/blast.png"),
    image("../labs/tutorial08/images/blast_july.png")),
  caption: [Lesson 8. Left, January: the overrides, then the native thermostat; all heat comes from the backup coil. Right, July: the cooling call against the same day with the call withheld.],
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

*Changing between shipped cases is easy; changing the building inside a case is not.* The geometry, equipment sizes and weather
file are compiled into the FMU, and the published inputs are control points. Such a case is fine for testing a
controller or a method, but it cannot be calibrated to a real building. That takes your own model, and @swap-table lists the
routes. If you have an IDF, the direct EnergyPlus route is the shortest.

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

== Limits of BOPTEST and Alfalfa <limits>

Alfalfa is the usual answer to "but I want my own building": it serves an uploaded model through a REST interface much like
BOPTEST's. Lesson 13 reviewed its source and ran it locally on December 23, 2026. @limits-table sets the limits of the two
side by side. The BOPTEST column comes from running version 0.9.0 in Lessons 9 to 12.

#figure(
  table(
    columns: (0.62fr, 1.5fr, 1.5fr),
    align: left,
    table.header([], [*BOPTEST 0.9.0*], [*Alfalfa* (`develop` at `6c76e0b`)]),
    [*Your own building*], [Not through the service. Twelve compiled cases with fixed geometry, sizes and weather; an IDF cannot be loaded], [Yes, as an OpenStudio workflow or an FMU. A bare IDF is not accepted],
    [*FMU*], [The parser takes JModelica, OCT and Dymola, not OpenModelica. Spawn FMUs run, but you compile them yourself], [The bundled FMU ran, but *every output read back as `null`*: `step_run.py` line 103 stores the whole output dictionary. Spawn (\#323) and OpenModelica FMUs (\#648) are open issues],
    [*Points*], [Only the published overwrites. In the VAV cases airflow is set through the damper; hot water is fixed at 45 °C in `multizone_office_simple_air`; the heat-pump case only heats], [Only what an OpenStudio measure exposes],
    [*Time*], [If an advance gets no answer, the model may or may not have moved, so repeating it is not safe], [Every step is one model minute],
    [*Hosting*], [Docker, linux/amd64 only on the bench. One worker runs one test at a time], [Self-hosted only; five or six services, worker image 2.17 GB],
    [*Data and protocol*], [REST only. BACnet needs the separate `boptest-sdk` bridge], [MongoDB, Redis and MinIO, no Postgres. Models cannot be deleted through the API; clients upload straight to the storage address],
    [*Setup traps*], [A custom case also needs weather, price, occupancy and KPI data], [Release `v1.0.0` points to MinIO images that are no longer served. Bucket setup failed once and still printed success],
    [*Good at*], [Comparing controllers on the same plant with common KPIs], [Stepping your own OpenStudio building from an external clock; an override released with `null` went back to its schedule],
  ),
  caption: [What the two services cannot do, from course runs and the Lesson 13 source review.],
) <limits-table>

Neither one calibrates a model. For a custom FMU, the case this course cares about most, neither gave a ready path: BOPTEST needs a
commercial or retired compiler, and Alfalfa returned no readable outputs.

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

#figure(
  image("../labs/tutorial09/images/boptest_cdl_vs_baseline.png", width: 70%),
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

== The browser twin: Unity and React Three Fiber <viewers>

The course began its 3D viewers in Unity. Since December 23, 2026 the default for Lessons 9 and 10 is a React Three Fiber viewer in
`energyplus-twin/viewer/`. Unity stays available: Flask serves it at `/unity/` on the local computer, and Normal Framework at `static/unity/`.

#figure(
  table(
    columns: (0.8fr, 1.5fr, 1.5fr),
    align: left,
    table.header([], [*Unity WebGL (Lesson 5)*], [*React Three Fiber*]),
    [Browser files], [16.5 MB compressed, 58.6 MB unpacked], [1.2 MB, about 0.33 MB gzipped],
    [Build], [Licensed Unity `6000.4.6f1` editor], [`npm ci` and `npm run build`; the Vite step takes under a second on the bench computer],
    [Labels], [Compiled in, so its panels still say EnergyPlus], [Ordinary TypeScript and React],
    [Automatic test], [Headless Chrome timed out on the screenshot], [Unit tests, and a headless run that clicks through the page and takes four screenshots],
    [Better for], [Rich rendering, very large scenes, VR], [One building with labels, charts and controls],
  ),
  caption: [The two viewers. Sizes were measured at `ed4946b`; the web viewer has since gained the setpoint and relay controls.],
)

The first web version had visual faults, and these are fixed. The thermostat hangs on an inside wall, and its focus view
frames a readable face with working − and + buttons. The temperature labels keep one size at any distance, the walls no longer
flicker where two surfaces meet, and the overview works in °C and °F.

#figure(
  grid(columns: (1fr, 1fr), gutter: 8pt,
    image("../energyplus-twin/viewer/images/twin_thermostat.png"),
    image("../energyplus-twin/viewer/images/twin_overview_f.png")),
  caption: [The web viewer in its automatic test: the thermostat face with adjustable setpoints, and the overview in °F.],
)

*Design credit.* The clean page, live-only labels and click-to-focus navigation follow ideas from Justin Scott's `kelva-bms`
(https://github.com/jscott3201/kelva-bms). No source or assets were copied.

= Lesson 10: Normal Framework IoT application and the split-host bench

== From Flask to Normal Framework

Lesson 10 removes Flask. Normal Framework serves the viewer from the app's static folder at
`/api/v1/apps/static/energyplus-twin/`. A Node.js hook owns the BOPTEST session, applies the CDL supervisor and writes virtual points
(`bop_zone_temp_c`, `bop_hp_power_w`, `bop_cdl_heating`, ...). The browser talks only to the Normal Framework API, over plain
HTTP on the local network. Missing data is shown as missing, never as 0 °C, and a stopped or paused session is labeled as such.
The house on screen is the Lesson 1 model and is there for display; the numbers come from BOPTEST.

The page can also read one bench zone temperature point, named in the page address. On December 23, 2026 the sensor
`STAT ZN-T` read 20.67 °C while the twin was at 21.35 °C, a difference of -0.68 K.

== Setpoints you can change, and a relay that answers <relay>

The heating and cooling setpoints have − and + buttons in the page and on the thermostat. A change goes to the running session by itself, and the
CDL thermostat decides again at once. If the page address names bench outputs, a second panel lets that decision command two
relays on a JCI FEC2611, a field controller on the test bench.

#figure(
  table(
    columns: (auto, auto, auto, 1fr, auto),
    align: left,
    table.header([*Object*], [*Name*], [*Description*], [*Found before the test*], [*Follows*]),
    [`bo.10005`], [`RIBRELAY1- C`], [RIB relay 1 command], [Off, all 16 priority slots empty], [CDL heating call],
    [`bo.10008`], [`RIBRELAY#2-C`], [RIB relay 2 command], [Off, all 16 priority slots empty], [CDL cooling call],
  ),
  caption: [The two relay outputs. Two analog outputs of the same controller were already held at priority 8 and were left alone.],
) <relay-table>

Because a relay is real, the rules are strict:

- Nothing is written until someone presses *Arm*, and an output that is already held is refused.
- A command is a lease of 120 s at priority 12. It is renewed while the page is open and the call lasts, and ends by itself otherwise.
- The lamp shows what the controller reports, not what was sent.
- Off means the command is deleted and the slot is empty. A zero is never written.
- Stop, an error or closing the page releases both relays. So does a simulation with no new step for 2 minutes.

#figure(
  #link("https://github.com/normalframework/nf-hvac-functional-test/blob/main/app/images/boptest_twin_relay.png")[Open the original figure],
  caption: [The page served by the Raspberry Pi during the live test on December 23, 2026. Heat SP is 26 °C, the twin zone 21.3 °C, and relay 1 is on.],
) <relay-live>

#figure(
  table(
    columns: (1.5fr, 1.5fr, auto),
    align: (left, left, right),
    table.header([*Step*], [*Read from the controller*], [*After the change*]),
    [Heat SP to 26 °C, zone at 21.3 °C], [Relay 1 on, slot 12 = 1; relay 2 off], [6.3 s],
    [Play for 34 steps, past the first lease], [Relay 1 still on, slot 12 = 1], [held 2.5 min],
    [Heat SP to 18 °C, zone at 23.0 °C], [Relay 1 off, slot empty], [2.7 s],
    [Cool SP to 21 °C, zone at 23.0 °C], [Relay 2 on, slot 12 = 1; relay 1 off], [4.4 s],
    [Stop], [Both off, both arrays empty, no command left], [under 4 s],
  ),
  caption: [Live relay test, read back through BACnet separately from the page. The priority 8 holds were the same before and after. Over five runs relay 1 took 4.4 to 6.3 s to close.],
) <relay-results>

The live test found four faults that the simulated tests had missed: a browser function that does not exist on plain HTTP, a
readback made before the controller had taken the write (about 1.5 s), a relay dropped because of one lost read, and a pause
that released the relay without saying so. All four are fixed and covered by tests.

Two limits remain. The plant only heats, so the cooling call is a real CDL decision that changes nothing in the simulation. And the
test stops at the relay output of a bench controller: it proves the path from setpoint to field output, not the control of a unit.

== One session, one owner

The hook runs one action at a time and has one owner per session. If a write to Normal Framework fails after an advance, the next action
repeats the write and not the advance. If BOPTEST does not answer an advance, the hook refuses to step until the session
is stopped and started again. Every interval records its inputs, the applied call, the payload and the result.

== A versioned case profile

Point names, units, limits, step length and setpoints are in one versioned file. Before the first advance the hook compares
it with what BOPTEST offers and stops if a point is missing or a unit does not fit. A second profile with other names
and a 600 s step runs against a test double.

== The client contract

The hook follows the contract documented in `normalframework/boptest-sdk`: asynchronous selection, bounded waits, one advance at a time,
model-time checks, and explicit release with `_activate = 0`. The SDK pins BOPTEST 0.9.0 and adds a BACnet/IP bridge.

== Split-host bench

BOPTEST needs an x86 computer and more memory than the Raspberry Pi has, so the two are on different machines. The
Windows computer runs the BOPTEST containers. The edge gateway runs Normal Framework, the hook and the viewer, and reaches BOPTEST
over one firewall rule for the local subnet. The hook writes only virtual points; the relays are commanded by the page.

Memory on the 1 GB Pi is tight. Around the relay test about 120 to 180 MB were available, and once 93 MB; new files are only
installed above 120 MB. That is enough for one viewer on a test bench and not for much more.

#figure(
  #link("https://github.com/normalframework/nf-hvac-functional-test/blob/main/app/images/bench_architecture.svg")[Open the original figure],
  caption: [Lesson 10 bench topology: Windows BOPTEST host, LAN firewall, an edge gateway running Normal Framework, BACnet JCI FEC and the engineer's browser.],
)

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

On December 23, 2026 the test ran against the real Normal Framework on the edge gateway, with the real Docker BOPTEST service as the
plant. It took 58 s and 10 of 10 checks passed. After 6 h the CDL zone
was at 21.11 °C and the setback zone at 19.05 °C. After the release, the overwrite block output was 20.50 °C in both runs.
The gap to the native run went from 2.14 K below to 0.50 K above in 6 h, and mean floor heat rose from 0 W to 8.6 kW.
The 1 K limit belongs to this scenario and is not a general acceptance value.

The runner stores the evidence with the result: `skipped`, `mocked`, `docker` or `live_nf`. Only a missing `NF_URL`
counts as skipped; a refused login or an unreachable server is a failure. The edge gateway run is stored as
`live_nf` in `https://github.com/normalframework/nf-hvac-functional-test/blob/main/app/evidence/fpt_live_nf_2026-12-23.json`. The plant was a simulation.

= Lesson 11: The points a twin can read and write

== Finding points without writing equations <points>

A controls technician meets a new site by asking for the points list. EnergyPlus can answer the same question: its Python API
lists everything the loaded model exposes, so no heat balance has to be written.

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

Most handles are not HVAC controls. Node setpoints outnumber HVAC points in every model, and a node setpoint drives equipment only
when a controller uses that node. A written value is also only a request: the chilled-water pump in the tower example
reads back 5 kg/s, but its maximum is 1.38 kg/s and that is what flows. The script therefore tests one actuator per system
against a run without the write and answers six separate questions: discovered, handle found, command echoed, response
seen, target reached and recovery seen. All six probes are valid. The two fan pressure probes have no reported tracking, and
the large-office heating pump had not recovered four hours after release.

== Points to write and read from Python <api-points>

A handle is an integer that EnergyPlus gives for a name. Ask for it once in each run, after `api_data_fully_ready` is true; -1 means
that the point does not exist.

#figure(
  table(
    columns: (1.35fr, auto, 1.75fr),
    align: left,
    table.header([*Call*], [*Direction*], [*What it does*]),
    [`get_actuator_handle(state, component type, control type, key)`], [lookup], [Returns the handle of a writable point],
    [`set_actuator_value(state, handle, value)`], [write], [Overrides the point at every time step until it is reset],
    [`get_actuator_value(state, handle)`], [read], [Returns the last command. It is an echo and *not* equipment feedback],
    [`reset_actuator(state, handle)`], [release], [Gives the point back to the EnergyPlus schedule or controller],
    [`get_variable_value(state, handle)`], [read], [Returns what happened. Call `request_variable` before the run, or the handle is -1],
  ),
  caption: [The calls. Units are SI: °C, kg/s, W.],
) <api-calls>

#[
#show raw: set text(size: 6.9pt)
#show table: set text(size: 8pt)
#show figure: set block(breakable: true)
#figure(
  table(
    columns: (1fr, 116pt, 1.1fr, 1.25fr, auto, auto, 1.1fr),
    align: left, inset: 4pt,
    table.header([*Point*], [*Component type*], [*Control type*], [*Key*], [*Units*], [*Dir.*], [*Notes*]),
    table.cell(colspan: 7, fill: rgb("#f1f5f9"))[*Course heat-pump house, zone `ZONE ONE` (Lessons 3 and 8)*],
    [Zone heating setpoint], [`Zone Temperature Control`], [`Heating Setpoint`], [`ZONE ONE`], [°C], [W, R echo], [Overrides the thermostat schedule],
    [Zone cooling setpoint], [`Zone Temperature Control`], [`Cooling Setpoint`], [`ZONE ONE`], [°C], [W, R echo], [Overrides the thermostat schedule],
    [Heat pump availability], [`Schedule:Constant`], [`Schedule Value`], [`CDLHeatPumpAvail`], [0 / 1], [W, R echo], [0 keeps the unit off],
    table.cell(colspan: 7, fill: rgb("#f1f5f9"))[*VAV box with hot-water reheat, `5ZoneAirCooled` (Lesson 11)*],
    [Zone heating setpoint], [`Zone Temperature Control`], [`Heating Setpoint`], [`SPACE1-1`], [°C], [W, R echo], [The key is the zone, not the box],
    [Zone cooling setpoint], [`Zone Temperature Control`], [`Cooling Setpoint`], [`SPACE1-1`], [°C], [W, R echo], [The key is the zone],
    [Airflow, upper limit], [`System Node Setpoint`], [`Mass Flow Rate Maximum Available Setpoint`], [`SPACE1-1 ATU IN NODE`], [kg/s], [W, R echo], [Stands in for the damper],
    [Airflow, lower limit], [`System Node Setpoint`], [`Mass Flow Rate Minimum Available Setpoint`], [`SPACE1-1 ATU IN NODE`], [kg/s], [W, R echo], [Equal limits pin the airflow],
    [Reheat water flow, upper limit], [`System Node Setpoint`], [`Mass Flow Rate Maximum Available Setpoint`], [`SPACE1-1 ZONE COIL WATER IN NODE`], [kg/s], [W, R echo], [Stands in for the valve],
    [Reheat coil on/off], [`Plant Component Coil:Heating:Water`], [`On/Off Supervisory`], [`SPACE1-1 ZONE COIL`], [fraction], [W, R echo], [Supervisory only],
    table.cell(colspan: 7, fill: rgb("#f1f5f9"))[*Air handler, `5ZoneAirCooled`*],
    [Supply air temperature], [`Schedule:Compact`], [`Schedule Value`], [`SEASONAL RESET SUPPLY AIR TEMP SCH`], [°C], [W, R echo], [Preferred: feeds the setpoint manager],
    [Supply fan airflow], [`Fan`], [`Fan Air Mass Flow Rate`], [`SUPPLY FAN 1`], [kg/s], [W, R echo], [Fan limits still apply],
    [Supply fan pressure rise], [`Fan`], [`Fan Pressure Rise`], [`SUPPLY FAN 1`], [Pa], [W, R echo], [Used by the live probe],
    [Outdoor airflow], [`Outdoor Air Controller`], [`Air Mass Flow Rate`], [`OA CONTROLLER 1`], [kg/s], [W, R echo], [Overrides the economizer],
    [Air loop on/off], [`AirLoopHVAC`], [`Availability Status`], [`VAV SYS 1`], [status], [W, R echo], [Whole air loop],
    table.cell(colspan: 7, fill: rgb("#f1f5f9"))[*Central plant, `5ZoneAirCooled`; tower, `CoolingTower_VariableSpeed`*],
    [Hot-water temperature], [`Schedule:Compact`], [`Schedule Value`], [`HW LOOP TEMP SCHEDULE`], [°C], [W, R echo], [Moves every coil on the loop],
    [Chilled-water temperature], [`Schedule:Compact`], [`Schedule Value`], [`CW LOOP TEMP SCHEDULE`], [°C], [W, R echo], [Moves every coil on the loop],
    [Hot-water pump flow], [`Pump`], [`Pump Mass Flow Rate`], [`HW CIRC PUMP`], [kg/s], [W, R echo], [],
    [Chilled-water pump flow], [`Pump`], [`Pump Mass Flow Rate`], [`CW CIRC PUMP`], [kg/s], [W, R echo], [Clipped at the pump maximum],
    [Boiler on/off], [`Plant Component Boiler:HotWater`], [`On/Off Supervisory`], [`CENTRAL BOILER`], [fraction], [W, R echo], [No firing rate],
    [Chiller on/off], [`Plant Component Chiller:Electric`], [`On/Off Supervisory`], [`CENTRAL CHILLER`], [fraction], [W, R echo], [Not a capacity command],
    [Tower on/off], [`Plant Component CoolingTower:VariableSpeed`], [`On/Off Supervisory`], [`CENTRAL TOWER`], [fraction], [W, R echo], [No fan speed],
    table.cell(colspan: 7, fill: rgb("#f1f5f9"))[*Heat pumps, `HeatPump` and `MultiSpeedHeatPump`*],
    [Sensible load request], [`Unitary HVAC`], [`Sensible Load Request`], [`DXAC HEAT PUMP 1`], [W], [W, R echo], [Single speed only],
    [Compressor speed], [`Coil Speed Control`], [`Unitary System DX Coil Speed Value`], [`DXAC HEAT PUMP 1`], [level], [W, R echo], [Multispeed only],
  ),
  caption: [Points for `set_actuator_value` (write), with `get_actuator_value` as the command echo (read). After `state`, the handle call takes the component type, control type and key as written here. W: write, R: read.],
) <write-points>

#figure(
  table(
    columns: (1.1fr, 1.5fr, auto, auto, auto, 1.2fr),
    align: left, inset: 4pt,
    table.header([*Feedback point*], [*Output variable*], [*Key*], [*Units*], [*Dir.*], [*Notes*]),
    table.cell(colspan: 6, fill: rgb("#f1f5f9"))[*Course heat-pump house (Lessons 3 and 8)*],
    [Zone air temperature], [`Zone Mean Air Temperature`], [`ZONE ONE`], [°C], [R], [Input of the CDL FMU],
    [Outdoor air temperature], [`Site Outdoor Air Drybulb Temperature`], [`Environment`], [°C], [R], [The key is a fixed word],
    [Supply air temperature], [`System Node Temperature`], [`LittleHousePTHPSupplyOutletNode`], [°C], [R], [Outlet of the unit],
    [Supply airflow], [`System Node Mass Flow Rate`], [`LittleHousePTHPSupplyOutletNode`], [kg/s], [R], [],
    [Heat delivered to the room], [`Zone Air System Sensible Heating Rate`], [`ZONE ONE`], [W], [R], [Evidence for a heating call],
    [Unit power], [`Zone Packaged Terminal Heat Pump Electricity Rate`], [`Little House PTHP`], [W], [R], [],
    [Backup heat power], [`Heating Coil Electricity Rate`], [`LittleHousePTHPSuppHeatCoil`], [W], [R], [Tells it from the compressor],
    table.cell(colspan: 6, fill: rgb("#f1f5f9"))[*VAV box, `5ZoneAirCooled`*],
    [Zone air temperature], [`Zone Mean Air Temperature`], [`SPACE1-1`], [°C], [R], [],
    [Leaving air temperature], [`System Node Temperature`], [`SPACE1-1 IN NODE`], [°C], [R], [After the reheat coil],
    [Airflow], [`System Node Mass Flow Rate`], [`SPACE1-1 IN NODE`], [kg/s], [R], [],
    [Damper position], [`Zone Air Terminal VAV Damper Position`], [`SPACE1-1 VAV REHEAT`], [0 to 1], [R], [Read only],
    [Reheat water flow], [`System Node Mass Flow Rate`], [`SPACE1-1 ZONE COIL WATER IN NODE`], [kg/s], [R], [There is no valve position output],
    [Reheat coil heat], [`Heating Coil Heating Rate`], [`SPACE1-1 ZONE COIL`], [W], [R], [],
    table.cell(colspan: 6, fill: rgb("#f1f5f9"))[*Air handler and plant, `5ZoneAirCooled`; heat pump, `HeatPump`*],
    [Supply air temperature], [`System Node Temperature`], [`VAV SYS 1 OUTLET NODE`], [°C], [R], [],
    [Outdoor airflow], [`Air System Outdoor Air Mass Flow Rate`], [`VAV SYS 1`], [kg/s], [R], [],
    [Supply fan power], [`Fan Electricity Rate`], [`SUPPLY FAN 1`], [W], [R], [],
    [Hot-water supply temperature], [`Plant Supply Side Outlet Temperature`], [`HOT WATER LOOP`], [°C], [R], [],
    [Boiler heat], [`Boiler Heating Rate`], [`CENTRAL BOILER`], [W], [R], [],
    [Chilled-water supply temperature], [`Chiller Evaporator Outlet Temperature`], [`CENTRAL CHILLER`], [°C], [R], [At the chiller],
    [Chiller power], [`Chiller Electricity Rate`], [`CENTRAL CHILLER`], [W], [R], [],
    [Compressor part load], [`Unitary System Compressor Part Load Ratio`], [`DXAC HEAT PUMP 1`], [0 to 1], [R], [],
  ),
  caption: [Points to read with `get_variable_value` after a write. These are the evidence that equipment responded.],
) <read-points>
]

Three familiar BAS points have no direct actuator. VAV damper position and reheat valve position are driven through the flow limits
at the inlet nodes, and a cooling tower fan offers only on/off supervision. The names belong to the example files; another
model has other keys, and `get_api_data` lists them.

== One matrix per system <matrices>

The tables above are a selection. Six pages in the repository, one per system type, hold every row, each checked against
real EnergyPlus 26.1.0 output.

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

Every available command moved the leaving air in the direction that physics expects. That does not show that any of these boxes
resembles a real one.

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
  image("../labs/tutorial12/images/field_replay.png", width: 68%),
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
electricity against 73.1 kWh. A room temperature offset and a heat gain fitted on hours 12 to 48 came out at -0.15 K and 0.974; the
errors put into the log were -0.15 K and 0.96. On hours 48 to 96 the room temperature error falls from 0.159 K to 0.028 K and the heat
error from 272 W to 178 W. The result does not say whether a sensor, the meter or the equipment is the cause.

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

The folder holds the Postgres schema, an OpenAPI description and a runnable adapter contract with a small example. No API server
or worker is shipped, and no benchmark numbers are claimed.

The schema was applied to PostgreSQL 17 and exercised there: a second open job for the same run is rejected, a worker
claims a job with `FOR UPDATE SKIP LOCKED`, a heartbeat from the wrong worker is refused, and a job whose lease expired
is queued again.

= Conclusions and outlook

*The choice of simulator depends on the job.* BOPTEST is good for testing controls and methods on twelve fixed plants. A twin of a
particular building needs its own model, and running an existing IDF through the EnergyPlus Python API is the most direct way today.
Alfalfa has the right idea for custom buildings, but its FMU outputs were not readable.

*The chain from decision to field output works.* The same CDL thermostat runs as an FMU, in Python and in JavaScript, and its call
closed a real relay with a verified release.

*Toward automated functional performance testing.* Point discovery, a twin driven from measured boundaries and an automated test
form one loop: find the points, step the equipment, run the same step in the twin, and sort the
residual into pass, fail or inconclusive with a suggested check. This is a preliminary proof of concept for AFPT and for
model-based commissioning and retro-commissioning. It still needs a person to approve commands and to confirm the cause. Three results would
make it more than a concept:

+ one real VAV box, stepped with approval and compared with the twin on steps that were not used for fitting;
+ known faults, such as a leaking valve or an offset sensor, found at a measured rate with false alarms counted;
+ a building model that matches bills, meters and sensors at the same time.

Also open is an authorized log with a calibrated heat meter. The habit behind all of it stays the same. A readback is not a response, a yearly match is not a monthly match, and a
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
