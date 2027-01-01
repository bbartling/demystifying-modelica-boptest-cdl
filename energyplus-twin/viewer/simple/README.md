# Office and site

Two small apps for a twin server. Everything else stays in the full viewer, behind **Advanced**.

| | Office, port 5200 | Site, port 5300 |
| --- | --- | --- |
| Question | What is the building made of, and does the model match the bills? | How is it running? |
| Shows | Four lights: Model, Calibrate, Link, Live. Every room can be taken apart: layers, windows, glass share, heat transfer methods | The building in 3D and its system in one drawing. Drag any box |
| Data | The twin server | A building package, and readings once it is linked |

1. **Model.** The light is amber when a simulated day misses the setpoints of its own rooms. Below are the weather file, the heat balance settings and the whole IDF with a search. Click a room. A method marked *This room* is set in its `Zone` object, all others hold for the whole building. R-values are those of the layers, without air films.
2. **Calibrate.** Twelve months of electricity against the bills, with the NMBE and CV(RMSE) limits of ASHRAE Guideline 14 (p = 1). Gas is not compared here.
3. **Link.** Download the building package and load it in the site app. `"practice": true` offers a practice link with made readings, and it is called practice wherever it shows. It has a session of its own on the twin server: it never starts over a linked building, and it ends when one takes its place.
4. **Live.** Sensor against EnergyPlus alone, for the room that is furthest off, with its name. The verdict is about all rooms: *In tune* needs a reading within five minutes and 30 compared minutes in the last three hours from at least 80 % of the rooms with a sensor, each of these within 1.1 °C (2 °F) on average, and every room that reports within it now. While the model warms up there is no verdict. While the outdoor temperature is too old there is no verdict and no difference, and the page says why. When EnergyPlus only assumes sun, humidity or wind, the page names them and the best answer is *Close, with assumed weather*. That limit is ours and not part of Guideline 14. When it is exceeded, look at sensor, schedule and equipment before the model.

On the site page every room shows its temperature. Click one: the view goes to its thermostat. On a simulated day the arrows simulate it once more with that setpoint held; nothing is sent to a building. With a link, the page lists sensor, model and difference of every room, once a minute. Values that only EnergyPlus knows, like the inside of a wall, stand in the building as open purple diamonds. A sensor is a filled tag with a green dot. A reading older than five minutes is history: it leaves the building and the list says when it was.

**System** has one drawing for each kind of system: air handler, VAV box, VAV box with reheat, chilled water, hot water, room unit. A list chooses which one of them it shows, so fifty boxes need one drawing. A room of the air handler leads to its box. With a link it draws the real building and nothing else: relays, valves and dampers as they were read back, and measured temperatures. The table beside it has every value with what EnergyPlus says for the same thing. *write* is what the thermostat commands, *output* is what the building commands by itself, *web* is outdoor air from a weather service. What nobody measures stays empty.

**The arrows with a link** turn the thermostat that controls: they ask the CDL thermostat for other setpoints (`hold`, two hours), and it decides at its next minute what the relays do. The page never writes a relay. There are no arrows beside readings that did not come from this thermostat: not with practice readings, and not with those of another sender. An order that waits while another link begins goes nowhere. *Back to schedule* ends it. When no answer comes, the page reads the stored order back. It says *Nothing was changed* only when it knows that, else *Change not confirmed*. On a device that only watches, the page shows what the thermostat wants. The practice link has a made thermostat with the same rule. The loop is closed on the building side:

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
| Wait for a building | `POST /data/house/link` with `true`, then readings to `POST /api/live/readings` of the twin server. The IoT side always brings the weather. An outdoor sensor counts for 15 minutes, a value of a weather service (`"source": "web"`) for an hour |
| Hand over | `GET /data/house/package` (office), then `POST /data/package` (site) |
| Try a setpoint | `POST /data/house/try/winter` (site) with `{"<room>": [20, 25]}` in °C; send it again until it says 200 |
| Turn the thermostat | `POST /data/house/hold` (site) with `[21, 24]` in °C, or `null` for its own setpoints: practice link only. On the device: action `hold` or `resume` of the hook `eplus-twin`, which hands it to the edge service |
| Compare live | `GET /data/house/live` and `/now`: sensor and model of every room, and the newest value of every other point. A point `physics:<name>` comes from EnergyPlus alone; nobody sends it |

### Which page and which API

| For | Page | API that decides |
| --- | --- | --- |
| Operators | site, on the device its `site/` | Thermostat: hook `eplus-twin` with `hold` or `resume`. Values: `GET /api/live/zones` and `/latest` of the twin server |
| Model, bills, package | office | `/data/<building>/…` of this folder. It only calls the twin server |
| Engineering, experiments | full viewer, **Advanced** | the twin server, listed in `GET /api/agent` |

## Packed into another app

With `<meta name="site-source" content="packed">` the site page needs no server of its own: it reads `building.json` and `site.json` (`{"twin": "http://<host>:5010"}`) beside it and asks that twin server directly. Set `TWIN_CORS` there to the address of the page. On the platform it reads the stored status of the edge service for the thermostat, and its arrows start the hook with `hold`. [Normal Framework functional testing](https://github.com/normalframework/nf-hvac-functional-test) packs it this way.

A package belongs to one model and one weather file. If either changes while it is made, there is none. It says what the calibration stands on: practice bills, or monthly electricity only. The site page shows that beside the state of the link. A package contains the shape and names of all rooms. Treat it like the model file.

~~~powershell
npm run build:simple
docker build -t simple-ui -f simple/Dockerfile .
~~~

[`serve.py`](serve.py) says how to name the twin servers. It has no sign-in: publish its ports on `127.0.0.1` only.
