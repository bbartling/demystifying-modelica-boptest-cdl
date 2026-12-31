# Physics settings, experiments and what data can prove

[Service README](README.md) | [Calibration guide](CALIBRATION.md) | [Operations](OPERATIONS.md) | [Agent guide](AGENTS.md)

The viewer shows all of this under **Heat transfer** and **Models & sources**. Every page has an API behind it, and no answer needs a language model.

## From an idea to an active model, and back

| Step | Call | What it does |
| --- | --- | --- |
| Inspect | `GET /api/model/physics` | Every setting with its declared and effective value, findings, and answers with evidence under `facts` |
| Propose | `POST /api/model/physics/stage`, `POST /api/model/candidates` or `POST /api/model/imports` | Stores a candidate. The active model stays |
| Validate | `POST /api/model/candidates/{id}/check` | Static checks with line numbers, then one winter and one summer hour in EnergyPlus |
| Simulate | `POST /api/experiments` | Variants over the same period, in the background, in their own processes |
| Preview | `POST /api/model/physics/preview` | Text difference, and whether the calibration ends |
| Compare | `GET /api/experiments/{id}` | Differences from the first case |
| Publish | `POST /api/model/candidates/{id}/publish` | Only after the check has passed. A failed check interrupts no run |
| Revert | `POST /api/model/revert` | An earlier version becomes a new revision |

`GET /api/agent` holds the whole way from an import to a revert under `workflow`, each step with its body and the permission that the route itself asks for. A test walks through it with nothing else than that document.

## A model from somewhere else

**Models & sources, Import & check** does these steps in order. Nothing is active before the last one.

1. **Keep.** The original bytes and their hash are stored first and never change. The stated version is read before anything else.
2. **Convert, when the version is older.** `GET /api/model/imports/{id}/conversion` shows the steps and what is missing; `POST` starts them, `DELETE` stops them. Each step is one program of the IDFVersionUpdater folder of the installed EnergyPlus (9.0 to 26.1), run in a private folder. Before the first step the text is compared with the input definition of the version that it states: a model with the wrong version number has believable vertices in the wrong fields, and is refused. After each step the version, the layout and every vertex are checked. The record has the hash of each program, input and result, the warnings, and the differences by object and field. A step takes about 2 to 14 seconds. epJSON of another version is not converted: export IDF.
3. **Look.** `GET /api/model/imports/{id}/geometry` draws the shape without a simulation. `enclosure` of each zone says whether its surfaces close, edge against edge within 12.7 mm: `closed`, `turned` (closed, and some faces look the wrong way), `open` (the open edges and surfaces are listed and drawn in red) or `unknown` (more than 600 corners). Entered and calculated volume and floor area stand side by side with the signed difference. An open zone has no calculated volume. Nothing is repaired.
4. **Stage, check, publish** as above. A calibration that came with the original belongs to the original, its version and its weather. Check it again.

The check does not replace the messages of EnergyPlus. For the made-up buildings in [`examples/buildings`](examples/buildings/make.py) both were compared: 66 zones have the same volume and floor area, and every fault that EnergyPlus reports is found at the surface that has it.

The Docker image has the converters (95 MB of it). An installation without the `PreProcess/IDFVersionUpdater` folder can not convert, and the plan says what is missing.

## Points, systems and questions of a large building

- **Which surfaces have points.** A building with up to 60 surfaces has both faces of all of them. A larger one has none until somebody chooses, and the server says so. Choose by zone, type, orientation, construction, only the outside, or by name in **Equipment & points** (`/api/model/points`). The number of points and the storage of a simulated day are shown before the choice. Inside and outside of a surface are two points. A choice above 2,000 points is refused and never shortened; `TWIN_LAB_SURFACE_POINTS` raises that to at most 4,000 for a test. An active run keeps the points that it started with, and nothing is restarted by itself. The manifest of a run holds its choice.
- **After an edit.** `GET /api/model/graph/changes?before=&after=` lists what kept its id, what is gone, and which new objects share a node or neighbour with it. With two or more it asks and does not choose. No BACnet object is found by a name.
- **Air and water.** `GET /api/model/flow` reads each air loop and each water loop. Every link has its proof: the same node, a splitter or mixer, or the loop object. A node that nothing answers is listed as an open end and never joined. Equal branches are folded in the drawing and the table has all of them. Moved boxes belong to one model text.
- **Is it plausible?** `GET /api/model/plausibility` asks about heat for every room, hours, air for people, heating and cooling at once, limits of terminals, flows, free cooling, capacity, curves and peaks. With `run_id` it adds what that run did, minute by minute at the same time. The two stay separate statements. `unknown` is an answer: a size that EnergyPlus calculates is not in the text. Outdoor air flows of the design are never called a violation of a code. The least flow of a VAV terminal follows its input method: only the field of that method counts, times its turndown schedule, and flows add up only at the same time of the week. A size or a file that the text does not hold leaves `unknown` with the missing fields in `missing`. Nothing is changed or tuned.

## What to change, and what to leave alone

`GET /api/model/engineering-report` puts every step in one form, for a person and for an AI: object ids, reason, evidence with lines, confidence, the engine it applies to, assumptions, units, sources, the change, what is needed first, the way back and what would prove an effect. `decision` is `leave`, `try_in_a_copy` or `ask`. `kind` keeps physics methods, numerical steps, equipment and calibration parameters apart. It covers conduction (transfer functions and finite differences), moisture (EMPD and HAMT), convection, sun, zone air in time, the zone step and the step used for sizing. It never proposes a solver because a bill then fits better, and it changes nothing. In the viewer it is at the end of **Heat transfer**.

`POST /api/experiments/timesteps` compares the time step of a model with 6 and 60 per hour, or others, for a week in winter and in summer or for days you name, up to a year. It does so twice: once with the same equipment sizes in every case, copied from the first and proven to repeat it, and once with equipment sized again. Without that, a change of the design looks like a change of physics. The copied sizes have to repeat the first case in energy, peak and every room, in each period; where they do not, or a case failed, the answer says nothing about the same equipment. Screening limits of this service, from no standard, say what counts as large: 1 % of each fuel, 5 % of a peak over a common window, 0.2 K RMS in the worst room. A fuel that begins or ends at zero counts from 1 kWh or 50 W. A meter or room that is missing in one case is a gap and no zero, and with a gap two cases are never called alike. Hours off the setpoint while somebody is there and trouble to converge are listed beside it. With an `experiment_id` the report shows the result as evidence. A shorter step is also a faster thermostat, and it is not more measured. The accepted calibration belongs to its step and stays as it is.

Two whole years were compared this way on 2026-12-30. For the bundled house 60 instead of 4 steps per hour changes electricity by +0.12 % (heating +0.40 %, cooling +0.27 %), and for the made workshop 60 instead of 6 changes heat by +0.45 % and cold by -0.75 %, all below the limits. The year takes 41 s instead of 4 s. Both have fixed sizes and simple equipment. A whole year of a building with air systems and automatic sizes was not compared; for one such building, two typical weeks were, and there only the small use of gas in summer moved noticeably (5 % with the same sizes, 11 % sized again, both under 2 kWh).

## Questions about a building

`GET /api/model/physics/answers`, or `physics-answers` on the command line, answers for one model:

- **Zones.** Room air model, zone air method, surfaces with their layers, stored heat, conduction and convection, air flows, and sensor positions. Each choice says where it comes from (surface, group, list, construction, zone, building or default), and which choices it beats.
- **Six questions.** Heavy walls, phase change, radiant floors, VAV supply with much glass, moisture in walls, and zones with different air. Each names zone, surface, construction and layer, what is missing, other explanations, what to measure, limits and cost. Without data the answer is a refusal and the list of what to bring.
- **Experiments.** Comparisons that this model can run, as bodies for `POST /api/experiments`. EnergyPlus accepts at most 60 zone steps per hour, so at 60 there is no finer case and the answer says so. These show sensitivity. Never pick a solver because it fits measured data better.

`basis` is `rule` when the answer was predicted from the text, and `engine` when EnergyPlus reported it in a stored check of the same model, weather file and build. Tests compare both for every surface of six small buildings and six example files of EnergyPlus. The limit of 150 kJ/(m² K) for a heavy surface is ours.

`GET /api/model/physics/sensor?zone=&location=` says which output variable stands for a sensor. It stays `unknown` until point name, height or node, response, delay and shielding are given. In a zone with one air temperature, a height difference can not be seen at all. The text does not say where a diffuser hangs, so that stays unknown too.

`variable` and `key` name one EnergyPlus output, or are null. `selection` says the same as data. In a zone with layers, a sensor above the floor layer and away from the thermostat height is in the occupied or the mixed subzone, and the border between them moves. Then `variable` is null and `selection.kind` is `by_transition_height`: log the `candidates` and the signals in `depends_on`, and apply the rule in every time step. While `Room Air Zone Is Mixed Status` is 1, the zone has one temperature. A status between 0 and 1, a height of the border that is missing or negative, a sensor exactly at the border or a missing value give unknown, never another layer. With cross ventilation the two regions are listed, but nothing says which one holds the sensor.

## The catalog

[`data/physics_catalog.json`](data/physics_catalog.json) has 55 settings in ten sections, 8 room air models, 13 weather inputs, 6 clocks and 13 profiles. A test compares names, positions, choices, defaults, units and lower limits with the `Energy+.schema.epJSON` of the installed EnergyPlus, and the list of weather actuators with a running model. Explanations are our own words; each names its section of the Input Output Reference 26.1.

A profile fills a change list. It never replaces the settings of a model by itself. The service refuses one whose objects are missing, for example `natural` without an AirflowNetwork.

| Rule that is checked | Severity |
| --- | --- |
| A surface with CombinedHeatAndMoistureFiniteElement without all six moisture objects, or with other layers than `Material` | error |
| A surface with moisture penetration depth whose inner layer has no data. EnergyPlus 26.1 crashes on it | error |
| Room air model without its settings object; cross ventilation without an airflow network | error |
| Phase-change or variable-conductivity material in a surface without finite differences; fewer than 20 steps per hour with finite differences or heat and moisture transfer | warning |
| Infiltration, ventilation or mixing objects beside an active airflow network, which ignores them. A note only when the network works with the fan alone | warning |
| Several infiltration objects in one zone; outdoor air from three places | warning |
| Zone capacitance multiplier other than 1; attic correlation for a whole building; combined outside coefficient | warning |

These rules read the text. They can not see wrong material data or wrong geometry.

## Results of the yearly sensitivity matrix

`python examples/sensitivity_matrix.py out` repeats it. [Full tables](examples/sensitivity_results.md), EnergyPlus 26.1, both bundled models, 365 days, reference: the same model at one minute.

| Change | House, electricity | House, heating load | Two zones, heating load | Two zones, cooling load |
| --- | --- | --- | --- | --- |
| 15 min instead of 1 min | −0.12 % | −0.3 % | −0.1 % | 0.0 % |
| Finite differences instead of transfer functions | 0.0 % | 0.0 % | 0.0 % | 0.0 % |
| Inside convection: adaptive instead of TARP | −1.3 % | −5.8 % | −21.8 % | +20.5 % |
| Outside convection: MoWiTT instead of DOE-2 | −0.05 % | −3.4 % | −1.2 % | +1.5 % |

- In these two models the convection correlation matters far more than the timestep or the solver. That says where a measurement would help. It does not say which correlation is right.
- The two-zone model sizes its own equipment, so a part of its differences is other equipment.
- 15-minute steps change the yearly energy little and single temperatures by up to 0.38 K. The count of HVAC starts depends on the step (405 at one minute, 162 at 15) and also on the air solver (347), because EnergyPlus averages cycling within a step. Do not read it as compressor starts.
- The house gives two psychrometric warnings in a year at 1 and 2 minutes (March 21, 10:27 and November 24, 15:15 at one minute) and none at 3 minutes or more. Yearly energy does not show them. They stay visible in every result and are not suppressed.
- A yearly one-minute run needs about 0.1 ms for each simulated minute. This is the engine alone. A live step also crosses processes and the database.

## Can this data determine that parameter?

`GET /api/calibration/tiers` lists what six kinds of measurement support, from monthly bills (tier 0) to heat meters (tier 5). `POST /api/calibration/identifiability` moves each parameter up and down, simulates a year each time and answers with

- the response of the data in units of its uncertainty,
- the similarity of any two responses, and the condition number,
- how much of the prior uncertainty would remain,
- which parameters to fit, which to keep fixed, and why.

Twelve bills never allow more than two parameters here. In the house, lighting and plug power have the same response, so only one of them can be fitted. The analysis is local and assumes a correct model structure, so real confidence is lower. Simulated tiers are 0, 1 and 2. Tiers 3 to 5 are guidance: they need point data of the building that this service does not store yet.

[`calibration_fit.py`](examples/calibration/calibration_fit.py) does the fit itself, with bounds, a pull toward the starting values and a separate validation period. `identifiability.multistart` gives repeatable starting points.

## Is this difference a fault?

`POST /api/uncertainty/residuals` compares a measured with a simulated series:

1. It turns the simulated value into what the sensor would report: time constant, delay, known offset, rounding.
2. It adds the standard uncertainties of accuracy, resolution, drift, calibration, location, weather, parameters, equipment, occupancy, schedule and solver as squares, and the effect of a clock error where the value changes quickly.
3. It counts how long the difference stays larger than twice that uncertainty, in the same direction. Every interval needs a good reading: a missing, late or bad one ends the count, and an older value that stands in is no evidence.
4. It lists possible causes, each with a test that would decide. `attribution` is always `null`: the data of one residual can not prove a cause.

The answer is one of these:

| Verdict | Meaning |
| --- | --- |
| `sustained exceedance` | Larger than the uncertainty for the holding time (15 minutes unless you say otherwise) |
| `pending exceedance` | Larger now, and not long enough yet |
| `brief exceedance` | It was larger and went back, or the data ended the count |
| `within uncertainty` | No difference can be seen. A large uncertainty hides small faults |
| `insufficient data` | Too few good readings in a row. This is not agreement |

Send readings with times: `{ts, value, quality, arrival}` with `start` and `count`. A time needs its UTC offset, or send `tz` for the clock of the building; the hour that it shows twice needs `fold`. With `known_at` the answer uses only what had arrived by then, also for the simulated values. Lists of plain numbers are accepted with `"contiguous": true`, which states that no interval was left out; put `null` into every gap. Never close a gap by leaving it out: 8 minutes and 7 minutes with an hour between them are not 15 minutes.

The model of the sensor needs three time constants and its delay before it counts, at the start and after a gap in the simulation. Missing readings do not disturb it.

A simulated zone temperature is the mean of the zone air. A wall sensor feels the wall and has a height. Give that as `location`, or compare with a room air model that has layers.

## Other tools

[EnergyPlus-MCP](https://github.com/LBNL-ETA/EnergyPlus-MCP) (looked at on 2026-12-28: version 0.3.0) lets an assistant read, edit and simulate IDF files. We did not build it in: its default engine is EnergyPlus 26.2 and this service is tied to 26.1, it edits files while this service needs revisions, checks and rollback, and nothing here may depend on an assistant. It can be useful beside the service to draft a model. Set it to 26.1, then bring the file in through `POST /api/model/imports`, where it is checked like any other. See the [tested optional MCP setup](MCP.md) for the startup and sample preflight checks.

## Limits

- Experiments live in memory. A restart forgets them; the manifest hashes in a result are enough to repeat them.
- Specialized physics is checked and explained, and one can only choose what the model has data for. No material data is invented. A `RoomAirModelType`, an AirflowNetwork or moisture data must be written into the model text.
- The rules do not know every defect of EnergyPlus. Version 26.1 crashes on some legal combinations, for example finite differences for a group of all surfaces with one on the ground. The simulation before publication catches that and names the exit code.
- Nothing here has been compared with a real building.
