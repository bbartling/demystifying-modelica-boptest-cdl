# Third-party design and libraries

## kelva-bms (Justin Scott)

The BOPTEST twin viewer borrows **design principles** from [kelva-bms](https://github.com/jscott3201/kelva-bms) by Justin Scott:

- Equipment and zone views driven only by **real readings** (nothing fabricated when data is missing).
- Click-to-focus navigation that fades the building shell to inspect interior controls (see `docs/design/equipment-views.md` on that repository).
- A calm **dark slate** workspace palette for HUD and labels.

`kelva-bms` is licensed under **MIT OR Apache-2.0** (recipient's choice). This course repository is MIT-licensed; if you redistribute portions derived from `kelva-bms`, comply with the license you choose from that project.

### Adapted drawing

The **Heating unit** panel (`src/components/UnitWidget.tsx`) and the **HVAC schematic** (`src/components/schematic/`), which reuses its fan and coils, adapt flat SVG symbols from kelva-bms, commit [`6b964c7`](https://github.com/jscott3201/kelva-bms/tree/6b964c74da3cd611cde66a46a4959e43a37660fd/web/part-kit/air/symbols):

| Source file | Used for |
| --- | --- |
| `web/part-kit/air/symbols/fan.svg` | fan wheel |
| `web/part-kit/air/symbols/heating_coil.svg` | heating coil and its plus sign |
| `web/part-kit/air/symbols/cooling_coil.svg` | minus sign of the cooling coil |

Changes: recoloured for a dark page, simplified, put in one casing and animated from simulator values. Copyright (c) 2026 Aionforge Labs Inc. This repository uses them under the **MIT** license; the full text is in [`public/licenses/kelva-bms-MIT.txt`](public/licenses/kelva-bms-MIT.txt), is deployed with the page and is linked from its footer. No GLB or STEP asset is included.

## Fonts

- [Outfit](https://github.com/Outfitio/Outfit-Fonts), SIL Open Font License 1.1: [text](public/licenses/Outfit-OFL.txt)
- [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono), SIL Open Font License 1.1: [text](public/licenses/JetBrainsMono-OFL.txt)

Both come from the Fontsource packages and are served with the page.

## React Three Fiber stack

- [React](https://react.dev/) (MIT)
- [Three.js](https://threejs.org/) (MIT)
- [@react-three/fiber](https://github.com/pmndrs/react-three-fiber) (MIT)
- [@react-three/drei](https://github.com/pmndrs/drei) (MIT)
- [Vite](https://vitejs.dev/) (MIT)

## Lesson 1 house geometry

The 3D mesh is built from `labs/tutorial05/webgl/StreamingAssets/geometry.json` (EnergyPlus / Lesson 1 house). Hourly surface temperatures, when shown, come from `results_*.bin` exported by `labs/tutorial05/export_results.py` — not from live BOPTEST unless explicitly mapped.