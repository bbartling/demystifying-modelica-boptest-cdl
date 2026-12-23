# Third-party design and libraries

## kelva-bms (Justin Scott)

The BOPTEST twin viewer borrows **design principles** from [kelva-bms](https://github.com/jscott3201/kelva-bms) by Justin Scott:

- Equipment and zone views driven only by **real readings** (nothing fabricated when data is missing).
- Click-to-focus navigation that fades the building shell to inspect interior controls (see `docs/design/equipment-views.md` on that repository).
- A calm **dark slate** workspace palette for HUD and labels.

`kelva-bms` is licensed under **MIT OR Apache-2.0** (recipient's choice). This course repository is MIT-licensed; if you redistribute portions derived from `kelva-bms`, comply with the license you choose from that project.

No `kelva-bms` source or GLB assets are vendored here unless explicitly added later with the same license notice.

## React Three Fiber stack

- [React](https://react.dev/) (MIT)
- [Three.js](https://threejs.org/) (MIT)
- [@react-three/fiber](https://github.com/pmndrs/react-three-fiber) (MIT)
- [@react-three/drei](https://github.com/pmndrs/drei) (MIT)
- [Vite](https://vitejs.dev/) (MIT)

## Lesson 1 house geometry

The 3D mesh is built from `labs/tutorial05/webgl/StreamingAssets/geometry.json` (EnergyPlus / Lesson 1 house). Hourly surface temperatures, when shown, come from `results_*.bin` exported by `labs/tutorial05/export_results.py` — not from live BOPTEST unless explicitly mapped.