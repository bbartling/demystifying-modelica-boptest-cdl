# Bindings: which points mean the same

[Lesson 14](../README.md)

A twin of another building needs data, not new page code.

| File | Says | Made by |
| --- | --- | --- |
| `.idf` (with `.epw`) | Physics: zones, equipment, weather | EnergyPlus tools |
| `.mo` | Control sequence in CDL | You; every platform runs it through its own CDL translator |
| `bindings.json` | Which simulator point and which device point mean the same | You or an adapter; [schema](schema.json), [example](house_bindings.json) |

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

## Steps for an AI agent

1. List the simulator points: `GET /api/model/graph`. Use no other names.
2. Write one binding per sensor and command. Leave `real_point` `null` where you do not know the device point; never guess one.
3. Check: `python energyplus-twin/bindings/check.py bindings.json --points points.json`.
4. Name the devices for the menu of the page: `"devices": {"5007": "FEC"}` beside `bindings` in the file for the packager.

The drawing needs no file. Both pages work it out from the equipment and nodes of the IDF, for any system.
