import { useEffect, useRef, useState } from 'react';
import { HouseScene } from '../components/HouseScene';
import { loadGeometry, type GeometryJson } from '../lib/geometry';
import type { TwinSignals } from '../lib/liveTypes';
import { applyTheme, type ThemeMode } from '../lib/theme';
import type { UnitMode } from '../lib/units';
import { emptySignals } from '../lib/liveTypes';
import { loadLatest, shownOf, type Readings } from './shown';

type Props = {
  geometryUrl?: string;
  readings: Readings<TwinSignals>;
  unit: UnitMode;
  theme: ThemeMode;
  onGeometry: (g: GeometryJson) => void;
  onReady?: () => void;
};

export function HouseViewerRoot({ geometryUrl, readings, unit, theme, onGeometry, onReady }: Props) {
  const url = geometryUrl ?? 'streaming/';
  const [loaded, setLoaded] = useState<{ url: string; geo?: GeometryJson; failed?: string } | null>(null);
  // In a ref, so that new callbacks of the host do not load the drawing again.
  const host = useRef({ onGeometry, onReady });
  useEffect(() => {
    host.current = { onGeometry, onReady };
  });
  useEffect(() => {
    applyTheme(theme);
  }, [theme]);
  useEffect(() => loadLatest(
    async () => {
      const geo = await loadGeometry(url);
      if (!Array.isArray(geo?.zones)) throw new Error('geometry.json has no zones');
      return geo;
    },
    (geo) => {
      setLoaded({ url, geo });
      host.current.onGeometry(geo);
      host.current.onReady?.();
    },
    (failed) => setLoaded({ url, failed }),
  ), [url]);
  if (!loaded || loaded.url !== url) return null;
  if (!loaded.geo) return <p role="alert" style={{ margin: 0, padding: 8, fontSize: 13, background: 'var(--error-bg)', color: 'var(--text)' }}>The drawing could not be loaded from {url}geometry.json: {loaded.failed}</p>;
  const { signals, note } = shownOf(readings, Boolean(geometryUrl));
  return (
    <>
    {note && <p role="status" style={{ position: 'absolute', zIndex: 5, left: 8, bottom: 8, margin: 0, padding: '4px 8px', fontSize: 12, background: 'var(--float-bg)', color: 'var(--text)', borderRadius: 6 }}>{note}</p>}
    <HouseScene
      key={readings.picture}
      geometry={loaded.geo}
      ep={null}
      signals={signals ?? emptySignals('idle')}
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