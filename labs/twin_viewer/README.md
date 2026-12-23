# BOPTEST twin viewer (React Three Fiber)

Minimal **offline-capable** 3D building twin for Lessons 9 and 10. The course started with the Unity WebGL viewer in `labs/tutorial05/UnityViewer/`; this app is the maintained web twin (Unity remains available at `/unity/` in Flask and `static/unity/` in the Normal Framework package).

## Build

```bash
cd labs/twin_viewer
npm ci
npm run build   # copies Lesson 5 StreamingAssets into public/streaming, then Vite build → dist/
```

`labs/tutorial10/deploy_nf.py --package-only` runs this build automatically when `dist/` is missing.

## Runtime

- **No CDN**: fonts, scripts, and geometry are same-origin static files only.
- **Live BOPTEST**: zone / outdoor / power from Flask or NF `bop_*` points. Wall, ground, and outside-face bubbles use EnergyPlus hourly exports when live surface data is absent (see `ATTRIBUTION.md`).
- **Bench comparison** (NF only): optional `?bench=<point>` plus `GET /api/v1/point/data` history for the chart.

Attribution: [ATTRIBUTION.md](./ATTRIBUTION.md).