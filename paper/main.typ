// Demystifying Modelica, BOPTEST, and CDL for HVAC Controls - course paper.
// Build: python scripts/build_paper.py

#let navy = rgb("#1e3a5f")
#let accent = rgb("#2563eb")

#set document(title: "Demystifying Modelica, BOPTEST, and CDL for HVAC Controls", author: "Ben Bartling", date: datetime(year: 2026, month: 12, day: 22))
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

#let codefile(path, lang: "python") = raw(read("../" + path), lang: lang, block: true)

// ---------- Title block ----------
#align(center)[
  #v(1.2cm)
  #text(22pt, weight: "bold", fill: navy)[Demystifying Modelica, BOPTEST, and CDL for HVAC Controls]
  #v(0.2cm)
  #text(13pt, fill: rgb("#334155"))[A controls-first course: EnergyPlus physics, ASHRAE 231 CDL thermostats, Unity digital twins, and an IBPSA BOPTEST capstone]
  #v(0.6cm)
  #text(12pt, weight: "semibold")[Ben Bartling]
  #linebreak()
  #text(10.5pt)[Bens Software Solutions LLC]
  #linebreak()
  #text(9.5pt, fill: rgb("#475569"))[YouTube series: Talk Shop With Ben \u{00b7} Course repository: github.com/[REDACTED]/demystifying-modelica-boptest-cdl]
  #v(0.2cm)
  #text(9.5pt, fill: rgb("#475569"))[December 2026]
]

#v(0.4cm)
#block(inset: (x: 1.2cm))[
  #align(center, text(weight: "bold")[Abstract])
  #set text(size: 10pt)
  #par(justify: true)[
  Building automation technicians are often asked to trust a control sequence without seeing what the equipment
  actually delivered. This paper compiles a thirteen-lesson course that works on that question with mostly open tools.
  EnergyPlus solves the building heat balance of one small all-electric house with a packaged terminal heat pump.
  The thermostat is written in the ASHRAE Standard 231 Control Description Language (CDL), exported as a
  Functional Mock-up Unit (FMU) with OpenModelica and the Modelica Buildings library, and translated into a
  Niagara (pybog) example and a Normal Framework JavaScript hook. A Unity WebGL viewer turns simulation results
  into a digital twin display. The capstone moves the same CDL thermostat logic onto the IBPSA BOPTEST benchmark
  service: first behind a small Flask bridge, then as a Normal Framework IoT application that serves the Unity
  twin itself, runs a functional performance test (FPT), and is designed for a Windows BOPTEST host next to a Raspberry Pi
  Normal Framework node. A last lesson replays a heating log offline against the design sequence and a BOPTEST twin.
  All numbers quoted come from recorded simulation runs. That log is synthetic, the split-host bench has not yet been
  commissioned, and no equipment in a building was commanded.
  ]
  #v(0.2cm)
  *Keywords:* CDL, ASHRAE 231P, Modelica, FMU, EnergyPlus, BOPTEST, Spawn of EnergyPlus, Normal Framework, digital twin, functional performance testing, offline replay.
]

#v(0.4cm)
#outline(title: [Contents], depth: 2, indent: 1em)

= Introduction and course architecture

The course keeps one question in view: _when the thermostat calls for heat, how do you know the room actually received it?_
The division of responsibility is deliberate. EnergyPlus (and OpenStudio as its model builder) owns the building physics.
Modelica is used for the CDL sequence and its bench tests, and as the language of the BOPTEST benchmark models.
Python glues the pieces together, and Normal Framework is the IoT platform that hosts hooks, points and the viewer.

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
    [11], [Appendix: EnergyPlus BAS points list], [EnergyPlus API],
    [12], [Offline field-comparison pilot], [NumPy, saved BOPTEST runs],
  ),
  caption: [Course map. Lessons 9 and 10 are the BOPTEST capstone.],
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
    [Docker BOPTEST], [The real BOPTEST 0.9.0 service: Lesson 9, and Lesson 10 through a stand-in for the Normal Framework API], [Lesson 10 on a real Normal Framework],
    [Offline replay], [Saved files only: Lesson 12], [A field result. The log is synthetic],
    [Live], [Nothing in this paper], [],
  ),
  caption: [Evidence used in the course.],
)

= Lesson 0: EnergyPlus does the heat balance

Lesson 0 calibrates a one-zone EnergyPlus box to synthetic monthly bills. It varies air leakage and lighting, then
tests pairs of constant heating and cooling setpoints. EnergyPlus calculates temperatures and meter readings.
The fit is judged with ASHRAE Guideline 14 monthly metrics: the normalized mean bias error (NMBE) and the
coefficient of variation of the root mean square error (CV(RMSE)),

$ "NMBE" = (sum_i (m_i - s_i)) / ((n - p) thin overline(m)) times 100%, quad
  "CV(RMSE)" = 1/overline(m) sqrt((sum_i (m_i - s_i)^2)/(n - p)) times 100% $

where $m_i$ are the bill values, $s_i$ the simulated values, $n$ the number of months and $p$ the number of fitted
parameters. Passing these checks on synthetic bills shows how to compare simulated and target data; it does not
validate a real building. The setpoint search is a separate exercise with a limited budget.

#figure(
  grid(columns: (1fr, 1fr), gutter: 8pt,
    image("../labs/tutorial00/images/modeled_vs_bills.png"),
    image("../labs/tutorial00/images/grid_vs_scipy.png")),
  caption: [Lesson 0: modeled monthly energy against the synthetic bills, and grid search against SciPy optimization.],
)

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
Flask server at `/api/live`, which relays the newest timestep. Lessons 9 and 10 reuse this viewer.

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

IBPSA Project 1 BOPTEST provides benchmark buildings as compiled FMUs behind a Docker REST service. Small
single-zone cases are Modelica models (IDEAS or Buildings library). Some larger multi-zone cases use Spawn of
EnergyPlus, where EnergyPlus computes the envelope and loads while Modelica handles HVAC and controls. BOPTEST
therefore does not discard EnergyPlus; it packages the model, exposes standardized overwrite inputs and
measurements, and scores controllers with common KPIs.

== The heat-pump test case

BOPTEST ships fixed benchmark buildings. The closest published match to the course heat-pump house is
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
with `oveTSet_activate = 0`. Flask serves the Lesson 5 Unity build, advances the BOPTEST session, and maps each
sample into the `/api/live` JSON that Unity already polls.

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

= Lesson 10: Normal Framework IoT application and the split-host bench

== From Flask to Normal Framework

Lesson 10 removes Flask. Normal Framework serves the Unity WebGL twin from the app's static folder at
`/api/v1/apps/static/boptest-twin/`. An NF Node.js hook owns the BOPTEST session, applies the CDL supervisor and
writes NF virtual points (`bop_zone_temp_c`, `bop_hp_power_w`, `bop_cdl_heating`, ...). A service worker in the page
answers Unity's `api/live` request from those points, so the browser talks only to the NF API. Missing data is shown as
missing, with the age of the last good sample, and never as 0 °C or 0 W.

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
over one firewall rule for the local subnet. Lesson 10 does not write to the BACnet field controller. This is the design
and its commands; the complete bench has not been run yet.

#figure(
  image("../labs/tutorial10/images/bench_architecture.svg", width: 100%),
  caption: [Lesson 10 bench topology: Windows BOPTEST host, LAN firewall, BOSSPI Normal Framework, BACnet JCI FEC and the engineer's browser. Not yet commissioned.],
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

With the real Docker BOPTEST service and a local stand-in for the NF API, 10 of 10 checks passed. After 6 h the CDL zone
was at 21.11 °C and the setback zone at 19.05 °C. After the release, the overwrite block output was 20.50 °C in both runs.
The gap to the native run went from 2.14 K below to 0.50 K above in 6 h, and mean floor heat rose from 0 W to 8.6 kW.
The 1 K limit belongs to this scenario and is not a general acceptance value.

The runner stores the evidence with the result: `skipped`, `mocked`, `docker` or `live_nf`. Only a missing `NF_URL`
counts as skipped; a refused login or an unreachable server is a failure. The next acceptance step is the same test on
BOSSPI with a real Normal Framework.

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

= Conclusions

The course shows one thermostat written in CDL, tested as an FMU, translated to Niagara and Normal Framework examples,
displayed in Unity and run against EnergyPlus and BOPTEST. A recorded FMU run keeps the copies equal. Keeping physics,
control logic and platform separate lets the same control intent move between them.

The more useful result is the habit of asking what a test really showed. A readback is not a response, a call is not
compressor operation, a yearly match is not a monthly match, and a twin that disagrees with a log is not proof of a bad
heat pump. When the data cannot decide, the tests say inconclusive.

Still open: the test on BOSSPI with a real Normal Framework, a second real benchmark case, and an authorized log from a
real site with a calibrated heat meter.

= References

+ ASHRAE Standard 231P, _Control Description Language (CDL)_. https://data.ashrae.org/standard231/
+ ASHRAE Guideline 14, _Measurement of Energy, Demand, and Water Savings_.
+ IBPSA Project 1 BOPTEST. https://github.com/ibpsa/project1-boptest
+ Wetter, M. et al. Spawn of EnergyPlus (SOEP). Lawrence Berkeley National Laboratory.
+ Normal Framework boptest-sdk. https://github.com/normalframework/boptest-sdk
+ pybog, Niagara `.bog` generation. https://github.com/[REDACTED]/pybog
+ Modelica Buildings Library, CDL package. Lawrence Berkeley National Laboratory.
+ Modelica Association, Functional Mock-up Interface (FMI).

= Appendix A: Lesson 11, EnergyPlus BAS points list

Lesson 11 asks which EnergyPlus points exist, which are read-only and which can be written. `inventory.py` runs six
stock EnergyPlus example buildings, lists every point exposed by the Python API, sorts writable points into BAS-style
buckets, and probes one actuator per system on its design day against a matched run without the write. Each probe answers six
separate questions: discovered, handle resolved, command echoed, response observed, target tracked and recovery
observed. A failed run, a missing interval, a value that is not finite or the wrong operating condition makes the probe
invalid, never "unchanged".

#table(
  columns: (auto, 1fr),
  table.header([*Example*], [*System*]),
  [`HeatPump`], [Single-speed air-to-air heat pump],
  [`MultiSpeedHeatPump`], [Multispeed heat pump with compressor speed control],
  [`RefBldgSmallOfficeNew2004_Chicago`], [Small office with packaged single-zone RTUs],
  [`5ZoneAirCooled`], [VAV AHU with reheat, air-cooled chiller and boiler],
  [`RefBldgLargeOfficeNew2004_Chicago`], [Large office with VAV AHUs, chillers, boiler and cooling tower],
  [`CoolingTower_VariableSpeed`], [Variable-speed cooling tower and condenser pump],
)

Most actuator handles are not HVAC controls: node setpoints and building, weather and surface actuators outnumber
the HVAC points in every model. A written value is a request: the chilled-water pump in the tower example
reads back 5 kg/s, but its maximum is 1.38 kg/s and that is what flows. All six current probes are valid. The two fan
pressure probes have no reported tracking, and the large-office heating pump had not recovered four hours after release.
The full generated list is `labs/tutorial11/POINTS_LIST.md`.
