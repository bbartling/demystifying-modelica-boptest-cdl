import '../theme.css';
import { createRoot, type Root } from 'react-dom/client';
import { StrictMode, useState } from 'react';
import type { GeometryJson } from '../lib/geometry';
import type { TwinSignals } from '../lib/liveTypes';
import { applyTheme, loadTheme, saveTheme } from '../lib/theme';
import type { UnitMode } from '../lib/units';
import { HouseViewerRoot } from './HouseViewerRoot';
import { noReadings, withModel, withSignals } from './shown';
import type { HouseViewer, HouseViewerOptions } from './types';

/**
 * Mount the Lesson 1 house mesh in a container. For agents and host pages that need only the 3D view.
 */
export async function createHouseViewer(options: HouseViewerOptions): Promise<HouseViewer> {
  const container = options.container;
  const host = document.createElement('div');
  host.style.width = '100%';
  host.style.height = '100%';
  host.style.minHeight = '240px';
  host.style.position = 'relative';
  container.appendChild(host);
  const root: Root = createRoot(host);
  let bump = () => {};
  const bag = {
    readings: withModel(noReadings<TwinSignals>(), options.model ?? null),
    theme: options.theme ?? loadTheme(),
    unit: (options.unit ?? 'C') as UnitMode,
    geometry: null as GeometryJson | null,
  };
  applyTheme(bag.theme, host);

  function Shell() {
    const [, setTick] = useState(0);
    bump = () => { setTick((n) => n + 1); };
    return (
      <HouseViewerRoot
        geometryUrl={options.geometryUrl}
        readings={bag.readings}
        unit={bag.unit}
        theme={bag.theme}
        onGeometry={(g) => {
          bag.geometry = g;
        }}
        onReady={options.onReady}
      />
    );
  }

  let destroyed = false;
  const render = () => {
    if (!destroyed) root.render(<StrictMode><Shell /></StrictMode>);
  };
  render();

  return {
    get geometry() {
      return bag.geometry;
    },
    setSignals(next, of) {
      bag.readings = withSignals(bag.readings, next, of);
      bump();
    },
    setModel(next) {
      const before = bag.readings.picture;
      bag.readings = withModel(bag.readings, next);
      // The page may be painted before React replaces the drawing.
      if (bag.readings.picture !== before) host.querySelectorAll('canvas').forEach((c) => { c.style.visibility = 'hidden'; });
      bump();
    },
    setTheme(mode) {
      bag.theme = mode;
      saveTheme(mode);
      applyTheme(mode, host);
      bump();
    },
    setUnit(next) {
      bag.unit = next;
      bump();
    },
    destroy() {
      destroyed = true;
      root.unmount();
      host.remove();
    },
  };
}

export type { HouseViewer, HouseViewerOptions, ModelName, ModelOfSignals } from './types';
export { emptySignals } from '../lib/liveTypes';