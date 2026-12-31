# Office and site

Two small apps for a twin server. Everything else stays in the full viewer, behind **Advanced**.

| | Office, port 5200 | Site, port 5300 |
| --- | --- | --- |
| Question | What is the building made of, and does the model match the bills? | How is it running? |
| Shows | Four lights: Model, Calibrate, Link, Live. Every room can be taken apart: layers, windows, glass share, heat transfer methods | The building in 3D and its system in one drawing. Drag any box |
| Data | The twin server | A building package, and readings once it is linked |

1. **Model.** The light is amber when a simulated day misses the setpoints of its own rooms. Below are the weather file, the heat balance settings and the whole IDF with a search. Click a room. A method marked *This room* is set in its `Zone` object, all others hold for the whole building. R-values are those of the layers, without air films.
2. **Calibrate.** Twelve months of electricity against the bills, with the NMBE and CV(RMSE) limits of ASHRAE Guideline 14 (p = 1). Gas is not compared here.
3. **Link.** Download the building package and load it in the site app. `"practice": true` offers a practice link with made readings, and it is called practice wherever it shows.
4. **Live.** Sensor against EnergyPlus alone. More than 1.1 °C (2 °F) apart on average asks for a new calibration. This limit is ours and not part of Guideline 14.

On the site page every room shows its temperature. Click one: the view goes to its thermostat. The arrows simulate the day once more with that setpoint held; nothing is sent to a building. With a link, the page lists sensor, model and difference of every room, once a minute.

With a link, **System** draws the real building and nothing else: relays and valves as they were read back, and measured temperatures, with the model beside them on a click. What nobody measures stays empty. The loop is closed on the building side:

1. The CDL thermostat in the hook on the IoT device reads the room sensor and decides.
2. It writes the relays over BACnet, when a person has allowed that, and reads them back.
3. The sensor, the relays and what they mean for the model go to `POST /api/live/readings`.
4. EnergyPlus sets its actuators to that, simulates the minute and answers with its own room temperature.

## Without the page

Every step is an HTTP call, so an agent or a script can do it. Office at `:5200`, site at `:5300`; `house` is the id from `SIMPLE_BUILDINGS`.

| Step | Call |
| --- | --- |
| Where are we | `GET /data/house/project` (office): calibration, link, and rooms that miss their setpoints |
| Take the model apart | `GET /data/house/anatomy`, `/weather`, `/physics`, `/idf` |
| Change and check a model, calibrate it | the twin server: start with [`GET /api/agent`](../../AGENTS.md) and [CALIBRATION.md](../../CALIBRATION.md) |
| Compare with bills | `POST /data/house/bills` with twelve numbers, then `GET /data/house/project` |
| 3D and system drawing | `GET /data/house/model`, `/day/winter`, `/day/summer` (202 with `progress` while it simulates) |
| Map the sensors | `GET /data/house/points`: the list to fill in with real points |
| Wait for a building | `POST /data/house/link` with `true`, then readings to `POST /api/live/readings` of the twin server |
| Hand over | `GET /data/house/package` (office), then `POST /data/package` (site) |
| Try a setpoint | `POST /data/house/try/winter` (site) with `{"<room>": [20, 25]}` in °C; send it again until it says 200 |
| Compare live | `GET /data/house/live` and `/now`: sensor and model of every room, and the newest value of every other point |

## Packed into another app

With `<meta name="site-source" content="packed">` the site page needs no server of its own: it reads `building.json` and `site.json` (`{"twin": "http://<host>:5010"}`) beside it and asks that twin server directly. Set `TWIN_CORS` there to the address of the page. The thermostat then shows its setpoints without arrows. [Normal Framework functional testing](https://github.com/normalframework/nf-hvac-functional-test) packs it this way.

A package contains the shape and names of all rooms. Treat it like the model file.

~~~powershell
npm run build:simple
docker build -t simple-ui -f simple/Dockerfile .
~~~

[`serve.py`](serve.py) says how to name the twin servers. It has no sign-in: publish its ports on `127.0.0.1` only.
