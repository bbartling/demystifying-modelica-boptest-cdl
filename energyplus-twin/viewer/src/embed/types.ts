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
  /** Answer of GET /api/model/identity for the model whose values you will send. See `setModel`. */
  model?: ModelOfSignals | null;
};

/** Which publication of which model. The fields are those of /api/model/identity. */
export type ModelName = { version_id: string; revision?: number | null };

/** The part of /api/model/identity that decides whether the drawing shows this model. */
export type ModelOfSignals = ModelName & { drawing: { kind: 'bundled_house' | null; reason?: string } };

export type HouseViewer = {
  /**
   * Live EnergyPlus sample values for wall heat colouring. Pass idle signals when stopped.
   * `of` names the model they belong to: they are shown only while that model is set, or held until it is set.
   * Readings that name a model which was set before, and is not now, came too late and are dropped.
   * Without `of` they belong to the model that is set now.
   */
  setSignals(signals: TwinSignals, of?: ModelName | null): void;
  /**
   * Call it at the start and when the model changes; another model drops the readings.
   * With the default drawing, values show only for the bundled house: not while the model is unknown (null) or another building.
   */
  setModel(model: ModelOfSignals | null): void;
  setTheme(theme: ThemeMode): void;
  setUnit(unit: UnitMode): void;
  /** Preloaded geometry document. */
  geometry: GeometryJson | null;
  destroy(): void;
};