// Demystifying Modelica, BOPTEST, and CDL for HVAC Controls - course paper.
// Build: python scripts/build_paper.py

#let navy = rgb("#1e3a5f")
#let accent = rgb("#2563eb")

#set document(title: "Demystifying Modelica, BOPTEST, and CDL for HVAC Controls", author: "Ben Bartling")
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
  #text(9.5pt, fill: rgb("#475569"))[YouTube series: Talk Shop With Ben \u{00b7} Course repository: github.com/bbartling/demystifying-modelica-boptest-cdl]
  #v(0.2cm)
  #text(9.5pt, fill: rgb("#475569"))[December 2026]
]

#v(0.4cm)
#block(inset: (x: 1.2cm))[
  #align(center, text(weight: "bold")[Abstract])
  #set text(size: 10pt)
  #par(justify: true)[
  Building automation technicians are often asked to trust a control sequence without seeing what the equipment
  actually delivered. This paper compiles a twelve-lesson course that answers that question with open tools.
  EnergyPlus solves the building heat balance of one small all-electric house with a packaged terminal heat pump.
  The thermostat is written in the ASHRAE Standard 231 Control Description Language (CDL), exported as a
  Functional Mock-up Unit (FMU) with OpenModelica and the Modelica Buildings library, and translated into a
  Niagara (pybog) example and a Normal Framework JavaScript hook. A Unity WebGL viewer turns simulation results
  into a digital twin. The capstone moves the same CDL thermostat logic onto the IBPSA BOPTEST benchmark
  service: first behind a small Flask bridge, then as a Normal Framework IoT application that serves the Unity
  twin itself, runs a functional performance test (FPT), and connects a Windows BOPTEST host to a Raspberry Pi
  Normal Framework node and a BACnet field controller. All numbers quoted come from recorded runs.
  ]
  #v(0.2cm)
  *Keywords:* CDL, ASHRAE 231P, Modelica, FMU, EnergyPlus, BOPTEST, Spawn of EnergyPlus, Normal Framework, digital twin, functional performance testing.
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
  ),
  caption: [Course map. Lessons 9 and 10 are the BOPTEST capstone.],
)

#figure(
  image("../labs/tutorial05/images/unity_dashboard.png", width: 85%),
  caption: [Lesson 5 Unity viewer dashboard for the little house.],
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

= Lesson 3: CDL FMU drives EnergyPlus

Python connects the controller and the building. After warmup, an EnergyPlus callback gives Python the current
`ZONE ONE` air temperature; Python sends it and both setpoints to the FMU in kelvin, and applies the FMU calls to
the packaged terminal heat pump. The lesson checks calls, supply measurements, interval energy and feedback.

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
Flask server at `/api/live`, which relays the newest timestep. Lessons 9 and 10 reuse this viewer and its JSON
contract unchanged.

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

#figure(
  image("../labs/tutorial08/images/blast.png", width: 85%),
  caption: [Lesson 8: zone temperature follows the heat-pump actuator overrides, then the native thermostat.],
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
dip further than the modulating PI baseline. Both kept the zone between about 20.3 and 21.6 °C.

= Lesson 10: Normal Framework IoT application and the split-host bench

== From Flask to Normal Framework

Lesson 10 removes Flask. Normal Framework serves the Unity WebGL twin from the app's static folder at
`/api/v1/apps/static/boptest-twin/`. An NF Node.js hook owns the BOPTEST session, applies the CDL supervisor and
writes NF virtual points (`bop_zone_temp_c`, `bop_hp_power_w`, `bop_cdl_heating`, ...). A service worker in the page
answers Unity's `api/live` request from those points, so the browser talks only to the NF API.

== Audit of normalframework/boptest-sdk

The SDK repository is not an installable package; it pins BOPTEST v0.9.0, provides a local bench, a BACnet/IP bridge
and a documented client contract. Its architecture keeps upstream BOPTEST REST as the session owner. It supports
linux/amd64 only, which is why a 1 GB Raspberry Pi should not run BOPTEST. Its bench publishes the API on localhost
only, and one worker runs one test at a time. The Lesson 10 hook follows the contract: asynchronous selection,
bounded waits, one advance at a time, model-time checks, and explicit release with `_activate = 0`.

== Split-host bench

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

`fpt.py` calls only the NF API. It checks session start, the CDL heating call below the setpoint band, a setpoint
step response against a setback run, override and release back to the baseline controller, agreement between NF
points and hook results, and finite KPIs with a clean stop. Through a local NF API test double driving the real Docker
BOPTEST service, all six checks passed; for example, after 6 h the CDL run reached 21.11 °C while the setback run
reached 19.05 °C. Acceptance on BOSSPI hardware with a real Normal Framework console remains to be done.

= Conclusions

The course shows one thermostat expressed in CDL, tested as an FMU, deployed as Niagara and Normal Framework
logic, visualized in Unity, commissioned with a functional performance test, and finally benchmarked on BOPTEST.
Keeping physics, control logic and platform separate lets the same sequence move between EnergyPlus, BOPTEST and
a Normal Framework IoT application without rewriting the control intent.

= References

+ ASHRAE Standard 231P, _Control Description Language (CDL)_. https://data.ashrae.org/standard231/
+ ASHRAE Guideline 14, _Measurement of Energy, Demand, and Water Savings_.
+ IBPSA Project 1 BOPTEST. https://github.com/ibpsa/project1-boptest
+ Wetter, M. et al. Spawn of EnergyPlus (SOEP). Lawrence Berkeley National Laboratory.
+ Normal Framework boptest-sdk. https://github.com/normalframework/boptest-sdk
+ pybog, Niagara `.bog` generation. https://github.com/bbartling/pybog
+ Modelica Buildings Library, CDL package. Lawrence Berkeley National Laboratory.
+ Modelica Association, Functional Mock-up Interface (FMI).

= Appendix A: Lesson 11, EnergyPlus BAS points list

Lesson 11 asks which EnergyPlus points exist, which are read-only and which can be written. `inventory.py` runs six
stock EnergyPlus example buildings, lists every point exposed by the Python API, sorts writable points into BAS-style
buckets, and probes one actuator per system by writing, reading back and releasing it. Readback shows that the API
accepted the override; an independent sensor shows whether the equipment responded.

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
the HVAC points in every model. A written value is a request; the condenser pump accepted 5 kg/s but delivered
about 1.4 kg/s. The full generated list is `labs/tutorial11/POINTS_LIST.md`.
