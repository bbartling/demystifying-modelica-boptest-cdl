import type { GeometryJson } from '../lib/geometry';
import type { TwinSignals } from '../lib/liveTypes';
import type { ThemeMode } from '../lib/theme';
import type { UnitMode } from '../lib/units';

/** Options for a minimal 3D house view without the full twin chrome. */
export type HouseViewerOptions = {
  /** DOM node that receives the canvas (sized by your layout). */
  container: HTMLElement;
  /** Passed to `loadGeometry` (default `streaming/` → `streaming/geometry.json`). */
  geometryUrl?: string;
  theme?: ThemeMode;
  unit?: UnitMode;
  /** Called after geometry is loaded and the first frame is ready. */
  onReady?: () => void;
};

export type HouseViewer = {
  /** Live EnergyPlus sample values for wall heat colouring. Pass idle signals when stopped. */
  setSignals(signals: TwinSignals): void;
  setTheme(theme: ThemeMode): void;
  setUnit(unit: UnitMode): void;
  /** Preloaded geometry document. */
  geometry: GeometryJson | null;
  destroy(): void;
};