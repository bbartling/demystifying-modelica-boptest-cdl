import { useEffect, useState } from 'react';
import { HouseScene } from '../components/HouseScene';
import { loadGeometry, type GeometryJson } from '../lib/geometry';
import type { TwinSignals } from '../lib/liveTypes';
import { applyTheme, type ThemeMode } from '../lib/theme';
import type { UnitMode } from '../lib/units';
import { emptySignals } from '../lib/liveTypes';
import type { ModelOfSignals } from './types';

type Props = {
  model?: ModelOfSignals | null;
  geometryUrl?: string;
  signals: TwinSignals;
  unit: UnitMode;
  theme: ThemeMode;
  onGeometry: (g: GeometryJson) => void;
  onReady?: () => void;
};

export function HouseViewerRoot({ model, geometryUrl, signals, unit, theme, onGeometry, onReady }: Props) {
  const [geo, setGeo] = useState<GeometryJson | null>(null);
  useEffect(() => {
    applyTheme(theme);
  }, [theme]);
  useEffect(() => {
    void loadGeometry(geometryUrl ?? 'streaming/').then((g) => {
      setGeo(g);
      onGeometry(g);
      onReady?.();
    });
  }, [geometryUrl, onGeometry, onReady]);
  if (!geo) return null;
  const own = Boolean(geometryUrl); // the host page brought its own drawing and answers for it
  const foreign = !own && !!model && model.drawing.kind !== 'bundled_house';
  const note = own ? '' : foreign ? `Example drawing. The model ${model.version_id} is another building, so its values are not shown here.` : model ? '' : 'Drawing: Lesson 1 house. This page did not say which model the values belong to.';
  return (
    <>
    {note && <p role="status" style={{ position: 'absolute', zIndex: 5, left: 8, bottom: 8, margin: 0, padding: '4px 8px', fontSize: 12, background: 'var(--float-bg)', color: 'var(--text)', borderRadius: 6 }}>{note}</p>}
    <HouseScene
      geometry={geo}
      ep={null}
      signals={foreign ? emptySignals('idle') : signals}
      unit={unit}
      focus="overview"
      resets={0}
      epOverlay={false}
      pins={[]}
      spin={false}
      onBackgroundClick={() => undefined}
      onThermostatClick={() => undefined}
      controls={{
        heatSp: 21,
        coolSp: 24,
        single: true,
        started: false,
        applied: false,
        call: null,
        relay: null,
        hideTag: true,
        onSetpoint: () => undefined,
        onZoneSetpoint: () => undefined,
      }}
    />
    </>
  );
}