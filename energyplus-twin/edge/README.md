# Edge service: control without a browser

This service is the thermostat. It runs once a minute on the edge device itself, and no page has to be open. It is simulator-first: **real outputs are switched off in the code**, and only a package built with `--outputs` has them (`FIELD_OUTPUTS` in [`edge_twin.js`](https://github.com/normalframework/nf-hvac-functional-test/blob/main/app/nf_app/hooks/edge_twin.js)), and no setting can change that. Everything below was tested against doubles. On 2027-01-01 a bench controller with two relays (fan and heat, no equipment behind them) followed the setpoint in 2 to 6 seconds and let both relays go 1 second after `disable`.

| File | What it does |
| --- | --- |
| [`sequence_core.js`](sequence_core.js) | One decision from one set of values: setpoints by schedule, sensor checks, thermostat, minimum times, never both outputs. No clock, network or platform in it. |
| [`service.js`](service.js) | One minute of work: claims the minute, decides, switches, reads back, stores its status, then tells the twin server. |
| [`ownership.js`](ownership.js) | Takes the outputs with a lease, renews it, and frees them with proof. |
| [`operator_orders.js`](operator_orders.js) | What a person may ask for: enable, disable, reset, hold, resume, configure. |
| [`records.js`](records.js) | What is remembered over a restart. |
| [`nf_ports.js`](https://github.com/normalframework/nf-hvac-functional-test/blob/main/platform/energyplus-twin/edge/nf_ports.js) | Normal Framework: points, BACnet reads, commands, stored keys. The only file that knows its addresses. |
| [`web_weather.js`](https://github.com/normalframework/nf-hvac-functional-test/blob/main/platform/energyplus-twin/edge/web_weather.js) | The outdoor weather from Open-Meteo: temperature, humidity, sun and wind, each only where no sensor is linked. It is asked after the decision, has a few seconds for all of it, and keeps the time of the service. |
| [`units.js`](units.js) | The unit of a temperature. The decision and the readings for the twin server both use it. Names that do not agree are refused. |
| [`fake_outputs.js`](fake_outputs.js) | Simulated relays with 16 priorities and a lease. |
| [`health.js`](health.js) | Free memory, load and temperature of the device, read once a minute from Linux files. What can not be read is reported as not known. |

## One setpoint

A person sets one number, 72 °F at first. The service heats and cools 1 °F to each side of it (`DEADBAND_C` in `thermostat_core.js`), and the [translated CDL](../controller/CDL.md) works around those two. An order from the page (`hold` with `setpoint_c`) stays until the next one, and is done at once: after its minute the run stays and looks for a new order every second until second 53. An order in the last seconds of a minute is done by the next one.

## Fan, heating, cooling

A linked fan relay goes on before heating or cooling and off after it, and nothing heats without it. Without a cooling relay the equipment only heats: a call for cooling moves nothing, not even the fan. For a test bench, `pretend_cooling` lets the thermostat cool on paper instead: the fan runs, EnergyPlus cools, nothing is written for cooling, and its reading says `pretend`.

## What the page reads

The page asks nobody but the store of the platform: `status` (what the thermostat does), `values` (the last reading of every point, and the last answer of EnergyPlus with the time that it is for) and `hold` (the newest order). If the twin server is gone, the real values stay and the predictions disappear.

## Modes

| Mode | Temperature | Outputs |
| --- | --- | --- |
| `shadow` (default) | the real sensor | none. It reads the relays and shows what it would do |
| `bench` | the simulated house of the twin server | simulated relays |
| `field` | the real sensor | BACnet outputs, in a package built with `--outputs`, after somebody switched it on |

A failed real sensor is never replaced by the simulated temperature. Weather, a forecast, the twin server and the browser are not needed for a decision.

## What it guarantees, and how

- **One owner.** The outputs are held with one named command (`eplus-twin-output`) with a lease of 150 s. The platform gives a name to one program only. An instance uses only a command that it started, so one that was replaced can not write any more.
- **A stop is final.** `disable`, `reset` and `configure` first store that the outputs are off, then end the command at the platform. A minute stores the id of its command before it looks at that order for the last time. So it either sees the order, or its write names a command that has ended and is refused, however late it comes and from whichever instance. This rests on the platform refusing a write for an ended command, as its interface describes. It was tested with the double and not on a device.
- **Nothing switches on again behind a stop.** Every order has a record of its own, so a hold, a resume or a reset can not write back an old permission. Each stop has an id. `enable` needs that id (`stop`, from `status`) and counts only while it is the newest stop and the configuration is the same. An enable that somebody asked for before a stop has no effect, however late it arrives. A lost record reads as off.
- **Off and released are two answers.** `enable.on: false` is the wish and holds at once. `release.state` is what is known: `confirmed` (the command is gone and slot 12 of both outputs was read as empty, also when somebody else commands an output at another priority), `pending` (it is gone, and a slot is still in use), `unknown` (it could not be ended, asked or read; a slot with an unreadable value is not empty), `other_holder` (another program holds the slot). `ok` is true only for `confirmed`. A new configuration is refused until the old outputs are let go.
- **When each output was last switched** is in `changed_at`. The page counts a read or a separate measurement as proof only when it is from after that moment.
- **It stops, the outputs are released.** Nothing renews the lease, and the platform takes the command back. This is the watchdog. The safeties of the equipment and of its own controller stay in charge.
- **Bad input releases at once.** No, old, future or impossible readings, a point on another device, a missing priority array, or another program in any priority slot. A slot of somebody else is never cleared.
- **Equipment protection.** At least 3 min on, 5 min off, 10 min between heating and cooling. These are defaults to check against the unit, not values of a maker. A bench with bare relays can set them to 0 (`limits`), a compressor never. After a lost memory or a new configuration the longest wait applies.
- **Read-back.** An output counts as on only when its present value says so. Three failures in a row lock the service until a person resets it. A BACnet value is **not** proof that a relay contact closed: only a separate physical measurement is.
- **Late and missed minutes** are counted and never made up for. After 30 s a minute may only switch off.

Every change by a person names who asked, and the last 200 events are kept. The status is stored under `energyplus-twin/edge/status`; a page reads it without calling the service.

## Events it goes through without help

[`edge_unattended.test.js`](https://github.com/normalframework/nf-hvac-functional-test/blob/main/tests/js/edge_unattended.test.js) runs the real service and the real platform adapter on doubles with a made clock.

| Event | What happens |
| --- | --- |
| No browser for 8 hours | It heats, stops and starts again. No minute is missed. |
| The simulation host is gone for 40 minutes | Control goes on. Up to an hour of readings wait in memory and arrive later, each once and with its own time. In `bench` mode the simulator **is** the sensor, so there the simulated relays are released. |
| The simulator restarts empty | Control does not notice. In `shadow` and `field` mode the service only sends to it and takes nothing back. |
| The platform network is cut for 20 minutes | The outputs are released at the end of the lease. Missed minutes are counted. Afterwards it goes on. |
| The sensor stops | Off after its allowed age, no start while it is silent, on again with fresh readings. |
| A person switches it off | Both outputs are read as released. Nothing comes back by itself. |

## Size

Before the last redesign the packaged hook used about 37 MB more memory than Node alone on a PC, and about 10 ms of processor time a minute. Watch the free memory of a small device yourself; `status` has it.

## Not known about Normal Framework

Its documentation does not say what happens with overlapping scheduled runs, minutes missed during a restart, or the smallest interval. The service does not rely on any of it, but someone has to observe these on a spare device: two runs in one minute, a restart of the app and of the device, a command that ends while nothing runs, and that one process stays alive between two minutes. **If every minute starts a new process, the service stays on standby** and holds nothing.

## Before a real output

Have a person at the equipment and the unit isolated. Record each point with its UUID, object and device, note who reviewed it and until when (`approval`), and watch shadow mode for some days. Without a complete review the service names the missing part and writes nothing.

## Back to the earlier setup

1. `{"action": "disable", "by": "<you>"}` releases the outputs and stays switched off after a restart. Go on only when the answer says `release.state: confirmed`; otherwise ask again or wait for the end of the lease.
2. Check that the command `eplus-twin-output` is gone and that slot 12 of both outputs is empty.
3. Only then put the earlier package back. The deployer removes the scheduled hook on a rollback.
