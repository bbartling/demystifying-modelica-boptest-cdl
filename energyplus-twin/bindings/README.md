# Bindings and schematic: two small files for any building

[Lesson 14](../README.md)

A twin of another building needs data, not new page code.

| File | Says | Made by |
| --- | --- | --- |
| `.idf` (with `.epw`) | Physics: zones, equipment, weather | EnergyPlus tools |
| `.mo` | Control sequence in CDL | You; every platform runs it through its own CDL translator |
| `bindings.json` | Which simulator point and which device point mean the same | You or an adapter; [schema](schema.json), [example](house_bindings.json) |
| `schematic.json` | The drawing: equipment, ducts and pipes | You or an AI agent; [schema](schematic.schema.json), [example](../viewer/public/schematic.json) |

Nothing here knows a building platform. An adapter outside this folder reads the `.mo` and the bindings, finds each `real_point` on its platform and installs the result there.

## Bindings

~~~json
{"id": "zone_temp", "role": "zone_temp", "sim_point": "zone_temp_c", "real_point": "ZN-T", "unit": "degC", "zone": "house"}
~~~

- `id` is unique, `role` repeats: `vav_3_zone_temp` has the role `zone_temp`.
- `null` is an honest answer. A device point without a simulator twin, or the other way round, stays `null`.
- `unit` belongs to the simulator. The device unit comes from its platform; set `real_unit` only if the platform has none.
- `pin` names the reviewed point, object and device of an output. Without it the page shows the output and never writes it. The wiring check of the page prints the text; add it only after you saw the terminal switch.
- `heat_feedback` and `cool_feedback` are optional: a measurement at the terminal that does not come from the output itself, with the values 0 and 1 and a `pin` like an output. It counts as proof only when it was made at least 10 seconds after the output was last switched, is at most 150 seconds old and its time is not in the future. Otherwise the page shows it with its age, says why it proves nothing, and calls the terminal unknown.
- `tags` can hold Haystack, Brick or ASHRAE 223P names for automatic matching. Check matched commands by hand before anything is written.

## Schematic

A graph. **Nodes** have `type`, place, size, label and `bind`. **Edges** have `from`, `to` and a `medium`: `air_supply`, `air_return`, `air_outdoor`, `water_supply`, `water_return` or `refrigerant`. Air is drawn as duct, the rest as pipe. Arrows move while the `active` point is above zero.

| `bind` | Meaning |
| --- | --- |
| `sim` | Simulator point, blue |
| `real` | `id` in the bindings, amber. Not wired: left out |
| `active` | Simulator point that means "running" |
| `status` | `call` or `setpoint` from the page |

Types with a drawing: `air_handler`, `fan`, `heating_coil`, `cooling_coil`, `electric_heat`, `zone`, `outdoor`, `duct_sensor`, `relay`. Every other type, such as `pump`, `boiler`, `chiller`, `vav_box` or `ground_loop`, is a labelled box with its values until it gets a drawing in `energyplus-twin/viewer/src/components/schematic/nodes.tsx`.

## Steps for an AI agent

1. List the simulator points: `GET /api/runs/{id}/points` of a running twin. Use no other names.
2. Write one binding per sensor and command. Leave `real_point` `null` where you do not know the device point; never guess one.
3. Place the nodes from left to right along the flow, holders (`air_handler`, `zone`) first, 40 units apart. Join them with edges; add `points` for corners.
4. Check: `python energyplus-twin/bindings/check.py bindings.json schematic.json --points points.json`.
5. Put the drawing at `energyplus-twin/viewer/public/schematic.json` and build the viewer. No component changes.

## Limits and next steps

- The twin server still runs one locked house, so another `.idf` needs its own model and points first.
- The shipped house uses **Chicago O'Hare TMY3** weather inside the EnergyPlus Docker image (see [Lesson 14](../README.md#one-idf-and-only-one)). Real weather from a web service, written to the outdoor-air actuators, is a future step. Until then a gap between real and simulated temperature also reflects weather mismatch, not only the model.
- The example twin simulates the furnace call. It does not drive a real furnace.
- Upload and parse checks for `.idf` and `.mo` files are not built yet.
