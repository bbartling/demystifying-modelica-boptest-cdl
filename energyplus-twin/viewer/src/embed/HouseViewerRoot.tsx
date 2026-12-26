import { useEffect, useState } from 'react';
import { HouseScene } from '../components/HouseScene';
import { loadGeometry, type GeometryJson } from '../lib/geometry';
import type { TwinSignals } from '../lib/liveTypes';
import { applyTheme, type ThemeMode } from '../lib/theme';
import type { UnitMode } from '../lib/units';

type Props = {
  geometryUrl?: string;
  signals: TwinSignals;
  unit: UnitMode;
  theme: ThemeMode;
  onGeometry: (g: GeometryJson) => void;
  onReady?: () => void;
};

export function HouseViewerRoot({ geometryUrl, signals, unit, theme, onGeometry, onReady }: Props) {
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
  return (
    <HouseScene
      geometry={geo}
      ep={null}
      signals={signals}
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
  );
}