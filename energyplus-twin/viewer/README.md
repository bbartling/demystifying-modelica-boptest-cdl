# Viewer

React and React Three Fiber. One set of parts, two pages.

| Page | Build | Where it runs | Tabs |
| --- | --- | --- | --- |
| EnergyPlus | `npm run build` | The twin server, at `/viewer/` | 3D, HVAC, Model, Guideline 14 |
| Edge | `npm run build:edge` | Normal Framework, packed by [NF functional testing](https://github.com/normalframework/nf-hvac-functional-test) | 3D, HVAC |

Everything on the pages is read-only but one: the setpoint of the thermostat on the wall. On the EnergyPlus page it simulates the day again, and the Guideline 14 tab has a button that simulates a year. Neither changes the model. On the edge page it is an order to the thermostat service.

Green dots are BACnet values, purple diamonds are EnergyPlus. A value that is missing or old is not shown.

A right-click on a room, or *Details* once it is picked, opens how it is set up: size, loads, neighbours, wall layers and its IDF objects. Only the EnergyPlus page has this, because the edge holds no IDF.

## Files

| File | |
| --- | --- |
| [`layout.ts`](src/layout.ts) | Works out the drawing of any system from the model |
| [`Schematic.tsx`](src/Schematic.tsx), [`symbols.tsx`](src/symbols.tsx) | Draws it |
| [`shape.ts`](src/shape.ts), [`Building.tsx`](src/Building.tsx) | 3D rooms from the surfaces of the IDF, and the thermostat |
| [`ModelTab.tsx`](src/ModelTab.tsx), [`ZoneCard.tsx`](src/ZoneCard.tsx), [`facts.tsx`](src/facts.tsx) | Inputs and IDF, the window of one room, and what both show |
| [`Bills.tsx`](src/Bills.tsx), [`Year.tsx`](src/Year.tsx) | Guideline 14, a simulated year, the building file |
| [`EnergyApp.tsx`](src/EnergyApp.tsx), [`EdgeApp.tsx`](src/EdgeApp.tsx) | The two pages |
| [`edge.ts`](src/edge.ts), [`nf.ts`](src/nf.ts) | The stored values of the edge service, and the only code that knows Normal Framework |
| [`style.css`](src/style.css) | The one look of both |

## A new kind of equipment

Add it to `kindOf` in `layout.ts` and give it a symbol in `symbols.tsx`. Until then it is drawn as a plain unit with its name. `layout.test.ts` checks that a drawing with up to 200 rooms stays on its page.

~~~bash
npm ci
npm test
npm run dev    # with TWIN=http://127.0.0.1:5010
~~~

Third-party parts: [ATTRIBUTION.md](ATTRIBUTION.md).
