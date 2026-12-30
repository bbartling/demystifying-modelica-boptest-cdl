import { lazy, Suspense, useState } from 'react';
import type { Identity } from '../lib/identity';
import type { Run, Sample, TwinServer } from '../lib/twinServer';

const ModelGeometry = lazy(() => import('./geometry/ModelGeometry').then((m) => ({ default: m.ModelGeometry })));
const short = (sha: string | null) => (sha ? sha.slice(0, 12) : 'of the bundled house');

/** Model, weather file and score, on every page that shows values. */
export function ModelLine({ identity, failed, children }: { identity: Identity | null; failed: boolean; children?: React.ReactNode }) {
  return (
    <div className="model-line" data-testid="model-line" role="status">
      {identity ? <>
        <span>{identity.kind === 'run' ? 'Model of this run' : 'Active model'} <code>{identity.version_id}</code></span>
        <span>Weather <code>{short(identity.weather_sha256)}</code></span>
        {children}
      </> : <span>{failed ? 'The server does not say which model it has' : 'Asking which model this is…'}</span>}
    </div>
  );
}

/** For any building but the bundled house: its shape from the text, and the simulated values by name. */
export function BuildingView({ server, identity, run, sample, onEquipment }: { server: TwinServer; identity: Identity; run: Run | null; sample: Sample | null; onEquipment: () => void }) {
  const [zone, setZone] = useState<string | null>(null);
  const start = zone && `${zone.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '')}.`;
  const all = Object.entries(sample ?? {});
  const rows = start && all.some(([k]) => k.startsWith(start)) ? all.filter(([k]) => k.startsWith(start)) : all;
  return (
    <main className="building-view" data-testid="building-view">
      <h1>{identity.drawing.zones.length} {identity.drawing.zones.length === 1 ? 'zone' : 'zones'}</h1>
      <Suspense fallback={<p role="status">Loading the drawing…</p>}>
        <ModelGeometry server={server} version={identity.kind === 'run' && run ? `run:${run.run_id}` : 'active'} sha256={identity.sha256 ?? undefined} selected={zone} onSelect={setZone} />
      </Suspense>
      <button type="button" onClick={onEquipment}>Show zones, equipment and points</button>
      {rows.length > 0 ? (
        <table>
          <caption>Simulated by EnergyPlus in run {run?.run_id.slice(0, 8)}. No value here was measured.{rows.length < all.length ? ` Only ${zone}; choose it again to see all.` : ' Choose a zone to see only its values.'}</caption>
          <thead><tr><th>Point</th><th>Simulated</th></tr></thead>
          <tbody>{rows.map(([k, v]) => <tr key={k}><th><code>{k}</code></th><td>{v === null ? 'missing' : Number(v.toFixed(3))}</td></tr>)}</tbody>
        </table>
      ) : <p>No values yet. Press Start.</p>}
    </main>
  );
}
