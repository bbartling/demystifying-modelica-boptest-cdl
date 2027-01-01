# Open Building Twin

An EnergyPlus model of a building, its drawing, and its bills in one small web app. When the model fits the bills, the building is packed into one file and carried to the edge, where the same drawing shows real BACnet values beside what EnergyPlus predicts.

> **Status: concept.** Tested with simulated buildings and made-up data. It still needs validation in a real building before anyone relies on its predictions or fault findings.

![Every room of a made-up office in 3D, colored by temperature](energyplus-twin/viewer/images/3d.jpg)

| HVAC schematic | Guideline 14 |
| --- | --- |
| ![The air handler of a made-up office with its rooms](energyplus-twin/viewer/images/hvac.jpg) | ![Modeled months against made bills](energyplus-twin/viewer/images/guideline14.jpg) |

## Four steps

![One CDL file becomes an FMU for the EnergyPlus server and JavaScript for the edge. The server sends one building file and then predictions; the edge sends readings](energyplus-twin/images/steps.svg)

1. **Write the control once**, in CDL, the control language of ASHRAE Standard 231. Here it is [`HeatingThermostat.mo`](demystifying-modelica-boptest-cdl/labs/tutorial02/models/HeatingThermostat.mo).
2. **Translate it twice.** OpenModelica compiles it to an FMU for the simulation. modelica-json and [obc](https://github.com/normalframework/obc) translate it to JavaScript for the edge. Nobody writes either by hand, and tests hold them to the same answers. [How](energyplus-twin/controller/CDL.md).
3. **Fit the model on the server.** EnergyPlus runs in Docker with a page of four tabs: **3D**, **HVAC**, **Model** and **Guideline 14**. When the model fits the bills, simulate a year with the CDL thermostat in control. The page shows; an AI agent, or you, changes the model [through the API](energyplus-twin/AGENTS.md), where every change can be undone.
4. **Carry it to the edge.** **Download for the edge** gives one building file. On the edge the same control runs the building, and the same page shows real values. It goes on when the server is switched off; only the predictions are missing then.

## Which IoT framework?

Any. The server speaks HTTP and JSON, and the control is plain JavaScript without packages, so an edge device needs a timer, its points and [one small client](energyplus-twin/examples/edge_client.py). Nothing in this repository depends on a platform.

If you do not have one yet, **[NF functional testing](https://github.com/normalframework/nf-hvac-functional-test)** is the ready app for [Normal Framework](https://www.normal.dev/): BACnet points, relays, weather and the page, packed and installed with one command.

The drawing is worked out from the equipment in the IDF. Nobody draws it, and it works for a heat pump as for VAV boxes with reheat, chillers and boilers.

## Start

~~~bash
docker compose -f energyplus-twin/docker-compose.yml up --build
~~~

Open <http://127.0.0.1:5010/>. The image has EnergyPlus 26.1, a small house and Chicago weather. Agents start at `GET /api/agent`; every route is under `/docs`. Set tokens before other computers can reach the port, see [operations](energyplus-twin/OPERATIONS.md).

## Read more

| | |
| --- | --- |
| [Service guide](energyplus-twin/README.md) | Runs, inputs, model history, backup |
| [Agent guide](energyplus-twin/AGENTS.md) | Import a building, fit it, publish it, carry it to the edge |
| [Calibration](energyplus-twin/CALIBRATION.md) · [Physics](energyplus-twin/PHYSICS.md) | Bills, Guideline 14, heat balance settings |
| [Live predictions](energyplus-twin/LIVE.md) · [Edge service](energyplus-twin/edge/README.md) | What is sent, what is compared, what the thermostat guarantees |
| [Viewer](energyplus-twin/viewer/README.md) | The two pages |
| [Course](demystifying-modelica-boptest-cdl/README.md) | Lessons on Modelica, CDL, BOPTEST and BACnet |

The simulation API is not a safety controller. Keep field writes behind their own authorization, limits and local interlocks.

## Test

~~~bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
cd energyplus-twin/viewer
npm ci
npm test
npm run build
~~~

[License](LICENSE)
