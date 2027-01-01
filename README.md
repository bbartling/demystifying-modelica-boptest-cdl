# Open Building Twin

An EnergyPlus model of a building, its drawing, and its bills in one small web app. When the model fits the bills, the building is packed into one file and carried to the edge, where the same drawing shows real BACnet values beside what EnergyPlus predicts.

> **Status: concept.** Tested with simulated buildings and made-up data. It still needs validation in a real building before anyone relies on its predictions or fault findings.

![Every room of a made-up office in 3D, colored by temperature](energyplus-twin/viewer/images/3d.jpg)

| HVAC schematic | Guideline 14 |
| --- | --- |
| ![The air handler of a made-up office with its rooms](energyplus-twin/viewer/images/hvac.jpg) | ![Modeled months against made bills](energyplus-twin/viewer/images/guideline14.jpg) |

## Two steps

1. **The model.** EnergyPlus runs in Docker with a page of four tabs: **3D**, **HVAC**, **Model** and **Guideline 14**. The page only shows. An AI agent, or you, changes the model [through the API](energyplus-twin/AGENTS.md), where every change is a revision that can be undone.
2. **The edge.** **Download for the edge** gives one building file with the rooms, the systems, the points and the result of the bills. [NF functional testing](https://github.com/normalframework/nf-hvac-functional-test) packs it with the thermostat into an app for Normal Framework. That page is the same code with real values in it. It keeps working when the EnergyPlus server is switched off; only the predictions are missing then.

~~~mermaid
flowchart LR
  subgraph server[Windows or Linux server]
    ep[EnergyPlus] --> page[Four tabs]
    page --> file[Building file]
  end
  file --> edge
  subgraph edge[Edge device]
    bac[BACnet controller] <--> cdl[CDL thermostat, once a minute]
    cdl --> view[Same 3D and schematic]
  end
  cdl -- readings --> ep
  ep -- predictions --> cdl
~~~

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
