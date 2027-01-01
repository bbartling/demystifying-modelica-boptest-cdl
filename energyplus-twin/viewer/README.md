# Viewer

React and React Three Fiber. One set of parts, two pages.

| Page | Build | Where it runs | Tabs |
| --- | --- | --- | --- |
| EnergyPlus | `npm run build` | The twin server, at `/viewer/` | 3D, HVAC, Model, Guideline 14 |
| Edge | `npm run build:edge` | Normal Framework, packed by [NF functional testing](https://github.com/normalframework/nf-hvac-functional-test) | 3D, HVAC |

Everything on the pages is read-only but one: the setpoint of the thermostat on the wall. On the EnergyPlus page it simulates the day again. On the edge page it is an order to the thermostat service.

Green dots are BACnet values, purple diamonds are EnergyPlus. A value that is missing or old is not shown.

## Files

| File | |
| --- | --- |
| [`layout.ts`](src/layout.ts) | Works out the drawing of any system from the model |
| [`Schematic.tsx`](src/Schematic.tsx), [`symbols.tsx`](src/symbols.tsx) | Draws it |
| [`shape.ts`](src/shape.ts), [`Building.tsx`](src/Building.tsx) | 3D rooms from the surfaces of the IDF, and the thermostat |
| [`ModelTab.tsx`](src/ModelTab.tsx), [`Bills.tsx`](src/Bills.tsx) | Inputs and IDF, Guideline 14 |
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
