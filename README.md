# Open Building Twin

Open Building Twin is a framework for comparing how a building behaves with what EnergyPlus predicts. The goal is physics-based fault detection. Given the weather, operating schedule and HVAC commands, what temperature should each zone or coil outlet reach? How far does the measured value drift, and under which operating conditions?

The runnable example connects a house model to a React viewer, external controllers and optional IoT adapters over HTTP. Run the simulator on a workstation, a capable edge computer or a private server. A smaller gateway can host the viewer and forward points. The simulation runs without Normal Framework.

> **Status: concept.** Tested with simulated buildings and made-up data. It still needs validation in a real building before anyone relies on its predictions or fault findings.

![The office app: four lights from model to live, and one room of a made-up building taken apart](energyplus-twin/viewer/images/office_room.jpg)

| Model against twelve made bills | The weather file of the model |
| --- | --- |
| ![Monthly bars with the limits of Guideline 14](energyplus-twin/viewer/images/office_bills.jpg) | ![Lowest and highest temperature of each day, and the sun](energyplus-twin/viewer/images/office_weather.jpg) |

The [office app](energyplus-twin/viewer/simple/README.md) takes an EnergyPlus model apart room by room, compares it with the bills, and then links it to a building. It also shows the heat balance settings and the whole IDF with a search. The building and the bills in the pictures are made up.

## Follow a prediction from model to meter

| Stage | Try it locally | Evidence to keep |
| --- | --- | --- |
| Establish a baseline | [Fit bills](http://127.0.0.1:5010/viewer/?lab=calibration) and [review parameters](http://127.0.0.1:5010/viewer/?lab=plan) | Model hash, weather, billing periods, fixed inputs and independent evaluation dates |
| Check the physics | Open Heat transfer in the viewer and [compare algorithms](http://127.0.0.1:5010/viewer/?lab=physics) | Numerical warnings, timestep and temperature sensitivity |
| Follow the air path | [Replay two zones sharing a VAV air handler](http://127.0.0.1:5010/viewer/?lab=vav) | Supply temperature, terminal airflow, reheat and both zone responses |
| Investigate a discrepancy | Compare simulated and bench points on the schematic | Timestamps, quality, units, equipment mode and measured minus predicted temperature |

Treat persistent differences as investigation leads. Check sensor placement, time alignment, weather, airflow and control sequences before attributing a fault or fitting away the discrepancy. The [calibration guide](energyplus-twin/CALIBRATION.md) and [engineering checklist](energyplus-twin/ROADMAP.md) describe the path to field validation.

## Start with the running house

From the repository root, with Docker installed

~~~bash
docker compose -f energyplus-twin/docker-compose.yml up --build
~~~

Open [the viewer](http://127.0.0.1:5010/viewer/), [API docs](http://127.0.0.1:5010/docs) or [agent bootstrap](http://127.0.0.1:5010/api/agent). The image includes EnergyPlus 26.1 and Chicago O'Hare typical-year weather. Keep the service on a trusted network or configure authentication and network controls before exposing it.

~~~bash
python energyplus-twin/examples/smoke.py http://127.0.0.1:5010
cd energyplus-twin
python -m twin_server.cli bootstrap --url http://127.0.0.1:5010
~~~

The [service guide](energyplus-twin/README.md) describes runs, inputs, point values and model history. Set `TWIN_API_KEY` to require a bearer token on mutating routes. The default control interval is 60 seconds.

## Two ways to begin

**Use the calibrated IDF.** Start with [house.idf](energyplus-twin/model/house.idf) and its [calibration record](energyplus-twin/data/guideline14.json). Inspect the active model and I/O map, validate proposed edits, apply them and compare or revert through the [CLI and API](energyplus-twin/AGENTS.md). The [offline billing fit](energyplus-twin/examples/calibration/README.md) demonstrates bounded parameter estimation with synthetic bills. The existing house was calibrated on all twelve bills, so its demonstration split is retrospective.

**Start a new building.** Create an IDF and weather input in EnergyPlus tools, define sensors and actuators, then implement and verify the engine mapping and geometry for that building. Use the [adapter contract](energyplus-twin/adapter_contract.py), [binding schemas and examples](energyplus-twin/bindings/README.md) and [two-zone VAV example](energyplus-twin/examples/two_zone/README.md) as starting points. The current live service has house-specific handles and geometry. Applying an arbitrary building IDF alone does not make it a supported live model.

Prepare an offline review folder with the [intake tool](energyplus-twin/examples/prepare_project.py)

~~~bash
python energyplus-twin/examples/prepare_project.py --idf path/to/building.idf --out path/to/new-review
python energyplus-twin/examples/prepare_project.py --new --out path/to/new-seed
~~~

The first command preserves the provided IDF bytes and records their SHA-256. The second copies the bundled house as an explicitly uncalibrated editable seed. Both create a new folder with `project.json` and `AGENT_NOTES.md` for mapping and evidence review. Existing folders are never overwritten. Intake does not validate, activate or publish the model.

## What runs today

- EnergyPlus runs in a separate process behind the HTTP API. Clients can start, advance, stop and inspect runs, send simulated overrides and use native thermostat schedules after release.
- The React viewer displays the house, equipment schematic, model sources and trends. Model edits have validation, history, comparison and revert tools.
- External Python controllers, optional CDL or FMU sidecars, and the Normal Framework hook can use the same API. Normal Framework is one integration option.
- Offline examples fit monthly bills and replay a synthetic two-zone VAV simulation. These examples do not establish field accuracy.

The live service currently targets one house with fixed sensor and actuator bindings and typical-year weather. General multi-zone binding discovery, historical and live weather, fully pinned run revisions, independent field validation and a distributed job queue remain work in progress. See the [engineering roadmap](energyplus-twin/ROADMAP.md) and [Postgres design](energyplus-twin/schema.sql).

## Integration and maintenance

The simulator uses the [engine adapter contract](energyplus-twin/adapter_contract.py). Point bindings describe simulator names, units and optional device identifiers in [portable JSON](energyplus-twin/bindings/README.md). The [edge client](energyplus-twin/examples/edge_client.py) and [CDL controller](energyplus-twin/examples/cdl_controller.py) show HTTP integration. The [Normal Framework deployment](demystifying-modelica-boptest-cdl/labs/tutorial10/README.md) provides an optional hook and BACnet bench integration.

Keep field writes behind independent authorization, limits and local interlocks. The simulation API is not a field safety controller. Framework-independent ingestion, buffering and parity testing remain on the roadmap.

For AI-assisted changes, start with [AGENTS.md](AGENTS.md), the [service agent guide](energyplus-twin/AGENTS.md) and `GET /api/agent`. Inspect the model and bindings before proposing changes. Use version history and tests to verify edits, and leave unknown device points unbound.

## Develop and test

Python 3.10+, Node.js for the viewer, and Docker for the service are recommended. Local physical simulations require EnergyPlus 26.1 and an appropriate EPW.

~~~bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
cd energyplus-twin/viewer
npm ci
npm test
npm run build
~~~

The [viewer guide](energyplus-twin/viewer/README.md) covers development. The [course](demystifying-modelica-boptest-cdl/README.md) contains optional lessons on Modelica, CDL, BOPTEST and the bench integration. List them from the repository root with `python run_all.py --list`.

[License](LICENSE)
